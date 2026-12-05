"""Browser lifecycle management on top of Playwright.

The manager owns a single persistent Chromium context.  Because the profile
directory is stable, cookies and localStorage (i.e. logins) survive between
runs.  Everything else in the browser package talks to the active page through
the manager.
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import Any, Self

from playwright.async_api import (
    BrowserContext,
    Download,
    Page,
    Playwright,
    async_playwright,
)

from .config import BrowserConfig
from .errors import BrowserLaunchError, BrowserNotStartedError
from .security import DomainWhitelist

logger = logging.getLogger(__name__)

_STEALTH_INIT_SCRIPT = """
(() => {
  Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
  if (!navigator.languages || navigator.languages.length === 0) {
    Object.defineProperty(navigator, 'languages', {
      get: () => ['en-IN', 'en-US', 'en'],
    });
  }
})();
"""


class BrowserManager:
    """Launch, own and stop the browser used by the agent.

    Usage::

        async with BrowserManager() as browser:
            page = await browser.current_page()
            await page.goto("https://in.indeed.com/")
    """

    def __init__(self, config: BrowserConfig | None = None) -> None:
        self.config = config or BrowserConfig.from_env()
        self.whitelist = DomainWhitelist.from_file(
            self.config.whitelist_path,
            enforce=self.config.enforce_whitelist,
        )
        self._playwright: Playwright | None = None
        self._context: BrowserContext | None = None
        self._active_page: Page | None = None
        self.last_download: str | None = None

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------
    @property
    def is_running(self) -> bool:
        return self._context is not None

    @property
    def context(self) -> BrowserContext:
        if self._context is None:
            raise BrowserNotStartedError("Browser is not started")
        return self._context

    @property
    def playwright(self) -> Playwright:
        if self._playwright is None:
            raise BrowserNotStartedError("Browser is not started")
        return self._playwright

    async def start(self) -> Self:
        """Launch the persistent browser context (idempotent)."""
        if self._context is not None:
            return self

        self.config.ensure_dirs()
        self._playwright = await async_playwright().start()

        launch_args = list(self.config.args)
        ignore_default_args: bool | list[str] = False
        if self.config.stealth:
            launch_args.append("--disable-blink-features=AutomationControlled")
            ignore_default_args = ["--enable-automation"]

        kwargs: dict[str, Any] = {
            "headless": self.config.headless,
            "viewport": {
                "width": self.config.viewport[0],
                "height": self.config.viewport[1],
            },
            "locale": self.config.locale,
            "timezone_id": self.config.timezone_id,
            "slow_mo": self.config.slow_mo_ms,
            "accept_downloads": self.config.accept_downloads,
            "downloads_path": str(self.config.downloads_dir),
            "ignore_https_errors": self.config.ignore_https_errors,
            "args": launch_args,
        }
        if ignore_default_args:
            kwargs["ignore_default_args"] = ignore_default_args
        if self.config.user_agent:
            kwargs["user_agent"] = self.config.user_agent
        if self.config.channel:
            kwargs["channel"] = self.config.channel
        if self.config.executable_path:
            kwargs["executable_path"] = self.config.executable_path
        if self.config.chromium_sandbox is not None:
            kwargs["chromium_sandbox"] = self.config.chromium_sandbox

        try:
            context = await self._playwright.chromium.launch_persistent_context(
                str(self.config.user_data_dir), **kwargs
            )
        except Exception as exc:
            await self._playwright.stop()
            self._playwright = None
            raise BrowserLaunchError(
                "Could not launch Chromium. Is a browser already using the "
                f"profile {self.config.user_data_dir}? "
                "Run `uv run playwright install chromium` if the binary is "
                f"missing. Original error: {exc}"
            ) from exc

        context.set_default_timeout(self.config.default_timeout_ms)
        context.set_default_navigation_timeout(self.config.navigation_timeout_ms)
        context.on("page", self._on_new_page)

        if self.config.stealth:
            await context.add_init_script(_STEALTH_INIT_SCRIPT)

        self._context = context
        for page in context.pages:
            self._attach_page_handlers(page)
        if context.pages:
            self._active_page = context.pages[-1]

        logger.info(
            "Browser started (headless=%s, profile=%s)",
            self.config.headless,
            self.config.user_data_dir,
        )
        return self

    async def stop(self) -> None:
        """Close the context and stop Playwright."""
        context, playwright = self._context, self._playwright
        self._context = None
        self._playwright = None
        self._active_page = None

        if context is not None:
            try:
                await context.close()
            except Exception as exc:  # noqa: BLE001 - best effort cleanup
                logger.warning("Error while closing browser context: %s", exc)
        if playwright is not None:
            try:
                await playwright.stop()
            except Exception as exc:  # noqa: BLE001
                logger.warning("Error while stopping Playwright: %s", exc)

    async def __aenter__(self) -> Self:
        return await self.start()

    async def __aexit__(self, *exc_info: object) -> None:
        await self.stop()

    async def restart(self) -> None:
        await self.stop()
        await self.start()

    # ------------------------------------------------------------------
    # pages / tabs
    # ------------------------------------------------------------------
    @property
    def pages(self) -> list[Page]:
        if self._context is None:
            return []
        return [page for page in self._context.pages if not page.is_closed()]

    @property
    def active_page(self) -> Page | None:
        page = self._active_page
        if page is not None and not page.is_closed():
            return page
        return None

    async def current_page(self) -> Page:
        """Return the active page, creating one when necessary."""
        if self._context is None:
            await self.start()

        page = self.active_page
        if page is not None:
            return page

        pages = self.pages
        if pages:
            self._active_page = pages[-1]
            return self._active_page

        return await self.new_page()

    async def new_page(self, url: str | None = None, *, activate: bool = True) -> Page:
        """Open a new tab, optionally navigating to *url*."""
        if self._context is None:
            await self.start()
        if url:
            self.whitelist.ensure(url)

        page = await self.context.new_page()
        self._attach_page_handlers(page)
        if activate:
            self._active_page = page
        if url:
            await page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=self.config.navigation_timeout_ms,
            )
        return page

    async def list_tabs(self) -> list[dict[str, Any]]:
        """Describe every open tab (index, url, title, active)."""
        active = self.active_page
        tabs: list[dict[str, Any]] = []
        for index, page in enumerate(self.pages):
            try:
                title = await page.title()
            except Exception:  # noqa: BLE001 - page may be navigating
                title = ""
            tabs.append(
                {
                    "index": index,
                    "url": page.url,
                    "title": title,
                    "active": page is active,
                }
            )
        return tabs

    async def switch_tab(self, index: int) -> Page:
        """Make the tab at *index* active."""
        pages = self.pages
        if index < 0 or index >= len(pages):
            raise IndexError(
                f"Tab index {index} out of range (0..{max(len(pages) - 1, 0)})"
            )
        page = pages[index]
        self._active_page = page
        try:
            await page.bring_to_front()
        except Exception as exc:  # noqa: BLE001 - not fatal
            logger.debug("Could not bring tab to front: %s", exc)
        return page

    async def close_tab(self, index: int | None = None) -> list[dict[str, Any]]:
        """Close a tab (the active one by default) and return remaining tabs."""
        pages = self.pages
        if not pages:
            return []
        if index is None:
            active = self.active_page
            if active is not None and active in pages:
                index = pages.index(active)
            else:
                index = len(pages) - 1
        if index < 0 or index >= len(pages):
            raise IndexError(
                f"Tab index {index} out of range (0..{max(len(pages) - 1, 0)})"
            )
        page = pages[index]
        await page.close()
        if page is self._active_page:
            self._active_page = None
        return await self.list_tabs()

    def set_active_page(self, page: Page) -> None:
        self._active_page = page

    async def status(self) -> dict[str, Any]:
        """Small status payload for tools and diagnostics."""
        page = self.active_page
        title = ""
        url = ""
        if page is not None and not page.is_closed():
            url = page.url
            try:
                title = await page.title()
            except Exception:  # noqa: BLE001
                title = ""
        return {
            "running": self.is_running,
            "headless": self.config.headless,
            "profile": str(self.config.user_data_dir),
            "url": url,
            "title": title,
            "tabs": await self.list_tabs() if self.is_running else [],
            "last_download": self.last_download,
            "whitelist_enforced": self.whitelist.enforce,
            "allowed_domains": sorted(self.whitelist.hosts),
        }

    def allow_domain(self, url_or_host: str) -> None:
        """Add a domain to the in-memory whitelist."""
        self.whitelist.add(url_or_host)

    # ------------------------------------------------------------------
    # event handlers
    # ------------------------------------------------------------------
    def _on_new_page(self, page: Page) -> None:
        self._attach_page_handlers(page)
        if self._active_page is None or self._active_page.is_closed():
            self._active_page = page

    def _attach_page_handlers(self, page: Page) -> None:
        page.on("download", self._on_download)
        page.on("dialog", self._on_dialog)
        page.on("close", self._on_page_close)

    def _on_page_close(self, page: Page) -> None:
        if page is self._active_page:
            self._active_page = None

    def _on_dialog(self, dialog: Any) -> None:
        if not self.config.accept_dialogs:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # pragma: no cover - no loop in this thread
            return
        loop.create_task(self._accept_dialog(dialog))

    @staticmethod
    async def _accept_dialog(dialog: Any) -> None:
        try:
            await dialog.accept()
        except Exception as exc:  # noqa: BLE001 - dialog may already be gone
            logger.debug("Could not accept dialog: %s", exc)

    def _on_download(self, download: Download) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # pragma: no cover
            return
        loop.create_task(self._save_download(download))

    async def _save_download(self, download: Download) -> None:
        try:
            name = download.suggested_filename or f"download_{int(time.time())}"
            target = self.config.downloads_dir / name
            if target.exists():
                stem, suffix = target.stem, target.suffix
                target = target.with_name(f"{stem}_{int(time.time())}{suffix}")
            await download.save_as(target)
            self.last_download = str(target)
            logger.info("Downloaded %s", target)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Download failed: %s", exc)

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def resolve_path(self, path: str | Path, base: Path | None = None) -> Path:
        path = Path(path).expanduser()
        if not path.is_absolute():
            path = (base or self.config.screenshots_dir) / path
        return path.resolve()
