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
from urllib.parse import urldefrag
from weakref import WeakKeyDictionary

from playwright.async_api import (
    BrowserContext,
    Download,
    Error as PlaywrightError,
    Page,
    Playwright,
    Response,
    async_playwright,
)

from .challenges import inspect_page_challenge
from .config import BrowserConfig
from .errors import BrowserLaunchError, BrowserNotStartedError
from .screencast import Screencast
from .security import DomainWhitelist

logger = logging.getLogger(__name__)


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
        self._lifecycle = asyncio.Lock()
        self.screencast = Screencast(lambda: self.active_page)
        self._navigation_status: WeakKeyDictionary[Page, tuple[str, int]] = WeakKeyDictionary()
        self._challenges: WeakKeyDictionary[Page, dict[str, Any]] = WeakKeyDictionary()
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
        """Launch the persistent browser context once for concurrent callers."""
        async with self._lifecycle:
            await self._start_locked()
        return self

    async def _start_locked(self) -> None:
        if self._context is not None:
            return
        if self._playwright is not None:
            # A disconnected context can leave a Playwright driver to reap.
            await self._stop_locked()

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
            "args": list(self.config.args),
        }
        if self.config.headless:
            kwargs["args"].append("--headless=new")
        if self.config.user_agent:
            kwargs["user_agent"] = self.config.user_agent
        if self.config.executable_path:
            kwargs["executable_path"] = self.config.executable_path
        else:
            kwargs["channel"] = self.config.channel or "chromium"
        if self.config.chromium_sandbox is not None:
            kwargs["chromium_sandbox"] = self.config.chromium_sandbox

        try:
            self.config.ensure_dirs()
            self._playwright = await async_playwright().start()
            context = await self._playwright.chromium.launch_persistent_context(
                str(self.config.user_data_dir), **kwargs
            )
            self._context = context
            context.on("close", self._on_context_close)
            context.set_default_timeout(self.config.default_timeout_ms)
            context.set_default_navigation_timeout(self.config.navigation_timeout_ms)
            context.on("page", self._on_new_page)
            for page in context.pages:
                self._attach_page_handlers(page)
            if context.pages:
                self.set_active_page(context.pages[-1])
        except asyncio.CancelledError:
            await self._stop_locked()
            raise
        except Exception as exc:
            await self._stop_locked()
            raise BrowserLaunchError(
                "Could not launch Chromium. Is a browser already using the "
                f"profile {self.config.user_data_dir}? "
                "Run `uv run playwright install chromium` if the binary is "
                f"missing. Original error: {exc}"
            ) from exc

        logger.info(
            "Browser started (headless=%s, profile=%s)",
            self.config.headless,
            self.config.user_data_dir,
        )

    async def stop(self) -> None:
        """Close the context and stop Playwright."""
        async with self._lifecycle:
            await self._stop_locked()

    async def _stop_locked(self) -> None:
        context, playwright = self._context, self._playwright
        self._context = None
        self._playwright = None
        self.set_active_page(None)

        try:
            if context is not None:
                await context.close()
        except Exception as exc:  # noqa: BLE001 - best effort cleanup
            logger.warning("Error while closing browser context: %s", exc)
        finally:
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
        async with self._lifecycle:
            await self._stop_locked()
            await self._start_locked()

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
        async with self._lifecycle:
            await self._start_locked()
            page = self.active_page
            if page is None:
                pages = self.pages
                page = pages[-1] if pages else await self.context.new_page()
                self.set_active_page(page)
            return page

    async def new_page(self, url: str | None = None, *, activate: bool = True) -> Page:
        """Open a new tab, optionally navigating to *url*."""
        if url:
            self.whitelist.ensure(url)

        async with self._lifecycle:
            await self._start_locked()
            page = await self.context.new_page()
            if activate:
                self.set_active_page(page)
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
        self.set_active_page(page)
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
        return await self.list_tabs()

    def set_active_page(self, page: Page | None) -> None:
        if page is not self._active_page:
            self._active_page = page
            self.screencast.page_changed()

    async def page_challenge(self, page: Page) -> dict[str, Any]:
        """Return the current intervention status, retaining it during transitions."""
        status = self._navigation_status.get(page)
        http_status = status[1] if status and status[0] == urldefrag(page.url).url else None
        result = await inspect_page_challenge(page, http_status=http_status)
        if result is not None:
            self._challenges[page] = result
        return self._challenges.get(page, {})

    def intervention_pages(self) -> list[Page]:
        return [page for page in self.pages if self._challenges.get(page)]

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
        intervention = await self.page_challenge(page) if page is not None else {}
        inactive = [
            {"index": index, "url": tab.url, **self._challenges[tab]}
            for index, tab in enumerate(self.pages)
            if tab is not page and self._challenges.get(tab)
        ]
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
            **intervention,
            **({"intervention_tabs": inactive} if inactive else {}),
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
            self.set_active_page(page)

    def _on_context_close(self, context: BrowserContext) -> None:
        if context is self._context:
            self._context = None
            self.set_active_page(None)

    def _attach_page_handlers(self, page: Page) -> None:
        page.on("download", self._on_download)
        page.on("dialog", self._on_dialog)
        page.on("close", self._on_page_close)
        page.on("response", lambda response: self._on_response(page, response))

    def _on_page_close(self, page: Page) -> None:
        if page is self._active_page:
            self.set_active_page(next((tab for tab in reversed(self.pages) if tab is not page), None))

    def _on_response(self, page: Page, response: Response) -> None:
        request = response.request
        if not request.is_navigation_request():
            return
        try:
            if request.frame is page.main_frame:
                self._navigation_status[page] = (urldefrag(response.url).url, response.status)
        except PlaywrightError:
            # Chrome can issue a navigation request before its frame is attached.
            pass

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
