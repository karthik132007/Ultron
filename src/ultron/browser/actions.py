"""High level browser actions built on Playwright.

Every method here works on the active tab and is safe to call from an async
agent loop.  Actions accept an element ``ref`` from
:func:`ultron.browser.perception.build_page_snapshot`, a CSS ``selector``, a
``label`` or visible ``text``.  If a selector/ref is not found in the main
document, all iframes are searched too.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from playwright.async_api import (
    Error as PlaywrightError,
)
from playwright.async_api import (
    Frame,
    Locator,
    Page,
)
from playwright.async_api import (
    TimeoutError as PlaywrightTimeoutError,
)

from .challenges import detect_bot_challenge
from .errors import (
    BrowserActionError,
    ElementNotFoundError,
)
from .manager import BrowserManager
from .perception import (
    PageSnapshot,
    build_page_snapshot,
    search_snapshot,
)

logger = logging.getLogger(__name__)

_WAIT_UNTIL = {"commit", "domcontentloaded", "load", "networkidle"}
_SAFE_REF = re.compile(r"^[A-Za-z0-9_:-]+$")
_INDEXED_REF = re.compile(r"^f(\d+)(e\d+)$")

TargetFactory = Callable[[Page | Frame], Locator]


class BrowserActions:
    """Primitive actions the agent layer can call."""

    def __init__(self, manager: BrowserManager | None = None) -> None:
        self.manager = manager or BrowserManager()
        # ref -> (frame, local ref) filled by snapshot() and used by click/fill.
        self._refs: dict[str, tuple[Frame, str]] = {}

    @property
    def config(self):
        return self.manager.config

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------
    async def _page(self) -> Page:
        return await self.manager.current_page()

    def _timeout(self, timeout: int | None) -> int:
        return self.config.default_timeout_ms if timeout is None else timeout

    @asynccontextmanager
    async def _translate(self, what: str) -> AsyncIterator[None]:
        try:
            yield
        except PlaywrightTimeoutError as exc:
            raise BrowserActionError(
                f"{what} timed out after {self.config.default_timeout_ms}ms"
            ) from exc
        except PlaywrightError as exc:
            raise BrowserActionError(f"{what} failed: {exc}") from exc

    @staticmethod
    def _describe(
        ref: str | None = None,
        selector: str | None = None,
        text: str | None = None,
        role: str | None = None,
        name: str | None = None,
        label: str | None = None,
    ) -> str:
        if ref:
            return f"ref={ref}"
        if selector:
            return f"selector={selector!r}"
        if label:
            return f"label={label!r}"
        if role:
            return f"role={role!r} name={name!r}"
        if text:
            return f"text={text!r}"
        return "current page"

    async def _locator_for_ref(self, ref: str, page: Page) -> Locator:
        if not _SAFE_REF.match(ref):
            raise ElementNotFoundError(f"Invalid element ref: {ref!r}")

        mapped = self._refs.get(ref)
        if mapped is not None:
            frame, local_ref = mapped
            if not frame.is_detached():
                locator = frame.locator(f'[data-ultron-ref="{local_ref}"]')
                if await locator.count() > 0:
                    return locator

        frames = page.frames or [page]
        indexed = _INDEXED_REF.match(ref)
        if indexed:
            frame_index = int(indexed.group(1))
            local_ref = indexed.group(2)
            if frame_index < len(frames):
                locator = frames[frame_index].locator(
                    f'[data-ultron-ref="{local_ref}"]'
                )
                if await locator.count() > 0:
                    return locator

        # Maybe the caller passed a local ref such as "e12".
        for frame in frames:
            locator = frame.locator(f'[data-ultron-ref="{ref}"]')
            if await locator.count() > 0:
                return locator

        raise ElementNotFoundError(
            f"No element with ref {ref!r}. Run browser_snapshot again; the "
            "page may have changed."
        )

    async def _locator_in_frames(self, page: Page, factory: TargetFactory) -> Locator:
        frames = page.frames or [page]
        fallback: Locator | None = None
        for frame in frames:
            try:
                locator = factory(frame)
            except PlaywrightError:
                continue
            if fallback is None:
                fallback = locator
            try:
                if await locator.count() > 0:
                    return locator
            except PlaywrightError:
                continue
        if fallback is None:
            raise ElementNotFoundError("Could not build a locator")
        raise ElementNotFoundError(
            "No element matched the target. Run browser_snapshot to see the "
            "current page."
        )

    async def _resolve(
        self,
        *,
        ref: str | None = None,
        selector: str | None = None,
        text: str | None = None,
        role: str | None = None,
        name: str | None = None,
        label: str | None = None,
        index: int | None = None,
        page: Page | None = None,
    ) -> Locator:
        page = page or await self._page()

        if ref:
            locator = await self._locator_for_ref(ref, page)
        elif selector:
            locator = await self._locator_in_frames(
                page, lambda target: target.locator(selector)
            )
        elif label:
            locator = await self._locator_in_frames(
                page, lambda target: target.get_by_label(label, exact=False)
            )
        elif role:
            if name:
                locator = await self._locator_in_frames(
                    page,
                    lambda target: target.get_by_role(role, name=name, exact=False),
                )
            else:
                locator = await self._locator_in_frames(
                    page, lambda target: target.get_by_role(role)
                )
        elif text:
            locator = await self._locator_in_frames(
                page, lambda target: target.get_by_text(text, exact=False)
            )
        else:
            raise ValueError("Provide one of ref, selector, label, role or text")

        if index is not None:
            locator = locator.nth(index)
        elif text or label or name:
            # Text based lookups often match wrappers too; first match wins.
            try:
                if await locator.count() > 1:
                    locator = locator.first
            except PlaywrightError:
                pass
        return locator

    # ------------------------------------------------------------------
    # navigation
    # ------------------------------------------------------------------
    async def navigate(
        self,
        url: str,
        *,
        wait_until: str = "domcontentloaded",
        timeout: int | None = None,
    ) -> dict[str, Any]:
        """Go to *url* (the whitelist is enforced here)."""
        url = self._normalize_url(url)
        self.manager.whitelist.ensure(url)
        if wait_until not in _WAIT_UNTIL:
            raise ValueError(f"wait_until must be one of {sorted(_WAIT_UNTIL)}")

        page = await self._page()
        async with self._translate(f"Navigation to {url}"):
            response = await page.goto(
                url,
                wait_until=wait_until,  # type: ignore[arg-type]
                timeout=timeout or self.config.navigation_timeout_ms,
            )
        allowed = self.manager.whitelist.allows(page.url)
        result: dict[str, Any] = {
            "requested_url": url,
            "url": page.url,
            "status": response.status if response is not None else None,
            "whitelisted": allowed,
        }
        if not allowed:
            result["warning"] = (
                "Page redirected outside the whitelist; inspect it before continuing."
            )
        return await self._include_bot_challenge(page, result)

    @staticmethod
    async def _include_bot_challenge(page: Page, result: dict[str, Any]) -> dict[str, Any]:
        try:
            title = await page.title()
            html_snippet = (await page.content())[:120_000]
            frame_urls = [frame.url for frame in page.frames]
        except PlaywrightError:
            return result
        challenge = detect_bot_challenge(
            title=title,
            url=page.url,
            html_snippet=html_snippet,
            frame_urls=frame_urls,
        )
        if challenge:
            result["bot_challenge"] = {"detected": True, **challenge}
        return result

    async def go_back(
        self, *, wait_until: str = "domcontentloaded", timeout: int | None = None
    ) -> dict[str, Any]:
        page = await self._page()
        async with self._translate("Go back"):
            await page.go_back(
                wait_until=wait_until,  # type: ignore[arg-type]
                timeout=timeout or self.config.navigation_timeout_ms,
            )
        return {"url": page.url}

    async def go_forward(
        self, *, wait_until: str = "domcontentloaded", timeout: int | None = None
    ) -> dict[str, Any]:
        page = await self._page()
        async with self._translate("Go forward"):
            await page.go_forward(
                wait_until=wait_until,  # type: ignore[arg-type]
                timeout=timeout or self.config.navigation_timeout_ms,
            )
        return {"url": page.url}

    async def reload(
        self, *, wait_until: str = "domcontentloaded", timeout: int | None = None
    ) -> dict[str, Any]:
        page = await self._page()
        async with self._translate("Reload"):
            await page.reload(
                wait_until=wait_until,  # type: ignore[arg-type]
                timeout=timeout or self.config.navigation_timeout_ms,
            )
        return {"url": page.url}

    @staticmethod
    def _normalize_url(url: str) -> str:
        url = (url or "").strip()
        if not url:
            raise ValueError("url must not be empty")
        if "://" in url or url.startswith("about:"):
            return url
        return "https://" + url

    # ------------------------------------------------------------------
    # perception
    # ------------------------------------------------------------------
    async def snapshot(
        self,
        *,
        max_elements: int = 250,
        include_aria: bool = False,
        include_text: bool = False,
        max_text_chars: int = 8_000,
        include_tabs: bool = True,
    ) -> PageSnapshot:
        """Return a fresh snapshot and register its element refs."""
        page = await self._page()
        snapshot = await build_page_snapshot(
            page,
            max_elements=max_elements,
            include_aria=include_aria,
            include_text=include_text,
            max_text_chars=max_text_chars,
        )
        self._refs = dict(snapshot.ref_map)
        if include_tabs:
            snapshot.tabs = await self.manager.list_tabs()
        return snapshot

    async def find(self, query: str, *, limit: int = 25) -> dict[str, Any]:
        """Search the current page's elements and visible text."""
        snapshot = await self.snapshot(max_elements=500, include_tabs=False)
        matches = search_snapshot(snapshot, query, limit=limit)
        page = await self._page()
        text_matches = 0
        try:
            text_matches = int(
                await page.evaluate(
                    """(query) => {
                        if (!query || !document.body) return 0;
                        const haystack = (document.body.innerText || '').toLowerCase();
                        const needle = String(query).toLowerCase();
                        let count = 0;
                        let index = haystack.indexOf(needle);
                        while (index !== -1 && count < 1000) {
                            count += 1;
                            index = haystack.indexOf(needle, index + needle.length);
                        }
                        return count;
                    }""",
                    query,
                )
            )
        except PlaywrightError:
            pass
        return {
            "query": query,
            "elements": [element.to_dict() for element in matches],
            "element_match_count": len(matches),
            "text_match_count": text_matches,
            "url": page.url,
        }

    # ------------------------------------------------------------------
    # interaction
    # ------------------------------------------------------------------
    async def click(
        self,
        *,
        ref: str | None = None,
        selector: str | None = None,
        text: str | None = None,
        role: str | None = None,
        name: str | None = None,
        label: str | None = None,
        index: int | None = None,
        timeout: int | None = None,
        wait_after_ms: int = 0,
    ) -> dict[str, Any]:
        """Click an element.  Playwright scrolls it into view automatically."""
        page = await self._page()
        locator = await self._resolve(
            ref=ref,
            selector=selector,
            text=text,
            role=role,
            name=name,
            label=label,
            index=index,
            page=page,
        )
        target = self._describe(ref, selector, text, role, name, label)
        tabs_before = len(self.manager.pages)
        async with self._translate(f"Click on {target}"):
            await locator.click(timeout=self._timeout(timeout))
        if wait_after_ms:
            await page.wait_for_timeout(wait_after_ms)
        result: dict[str, Any] = {"clicked": target, "url": page.url}
        tabs_after = len(self.manager.pages)
        if tabs_after != tabs_before:
            result["tab_opened"] = tabs_after > tabs_before
            result["tabs"] = await self.manager.list_tabs()
        return await self._include_bot_challenge(page, result)

    async def fill(
        self,
        value: str,
        *,
        ref: str | None = None,
        selector: str | None = None,
        label: str | None = None,
        index: int | None = None,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        """Replace the contents of an input/textarea/contenteditable."""
        page = await self._page()
        locator = await self._resolve(
            ref=ref,
            selector=selector,
            label=label,
            index=index,
            page=page,
        )
        target = self._describe(ref=ref, selector=selector, label=label)
        async with self._translate(f"Fill {target}"):
            await locator.fill(str(value), timeout=self._timeout(timeout))
        return {"filled": target, "value": str(value), "url": page.url}

    async def type_text(
        self,
        text: str,
        *,
        ref: str | None = None,
        selector: str | None = None,
        label: str | None = None,
        index: int | None = None,
        clear: bool = True,
        delay_ms: int = 25,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        """Click a field and type into it like a human (for autocomplete UIs)."""
        page = await self._page()
        target = self._describe(ref=ref, selector=selector, label=label)
        async with self._translate(f"Type into {target}"):
            if ref or selector or label:
                locator = await self._resolve(
                    ref=ref,
                    selector=selector,
                    label=label,
                    index=index,
                    page=page,
                )
                await locator.click(timeout=self._timeout(timeout))
                if clear:
                    await locator.fill("", timeout=self._timeout(timeout))
                await locator.press_sequentially(
                    str(text), delay=delay_ms, timeout=self._timeout(timeout)
                )
            else:
                # No target: type into whatever is currently focused.
                await page.keyboard.type(str(text), delay=delay_ms)
        return {"typed": str(text), "target": target, "url": page.url}

    async def press(
        self,
        key: str,
        *,
        ref: str | None = None,
        selector: str | None = None,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        """Press a key or combo (``Enter``, ``Control+A``, ``PageDown``)."""
        page = await self._page()
        if ref or selector:
            locator = await self._resolve(ref=ref, selector=selector, page=page)
            async with self._translate(f"Press {key}"):
                await locator.press(key, timeout=self._timeout(timeout))
        else:
            async with self._translate(f"Press {key}"):
                await page.keyboard.press(key)
        return {"pressed": key, "url": page.url}

    async def select_option(
        self,
        *,
        ref: str | None = None,
        selector: str | None = None,
        label: str | None = None,
        value: str | None = None,
        option_index: int | None = None,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        """Choose an option in a ``<select>`` element."""
        if value is None and label is None and option_index is None:
            raise ValueError("Provide value, label or option_index")
        page = await self._page()
        locator = await self._resolve(ref=ref, selector=selector, page=page)
        kwargs: dict[str, Any] = {}
        if value is not None:
            kwargs["value"] = value
        elif label is not None:
            kwargs["label"] = label
        else:
            kwargs["index"] = option_index
        async with self._translate("Select option"):
            selected = await locator.select_option(
                timeout=self._timeout(timeout), **kwargs
            )
        return {"selected": selected, "url": page.url}

    async def check(
        self,
        *,
        ref: str | None = None,
        selector: str | None = None,
        label: str | None = None,
        checked: bool = True,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        """Check or uncheck a checkbox/radio."""
        page = await self._page()
        locator = await self._resolve(
            ref=ref, selector=selector, label=label, page=page
        )
        async with self._translate("Toggle checkbox"):
            if checked:
                await locator.check(timeout=self._timeout(timeout))
            else:
                await locator.uncheck(timeout=self._timeout(timeout))
        return {"checked": checked, "url": page.url}

    async def hover(
        self,
        *,
        ref: str | None = None,
        selector: str | None = None,
        text: str | None = None,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        """Hover an element (menus and tooltips)."""
        page = await self._page()
        locator = await self._resolve(ref=ref, selector=selector, text=text, page=page)
        async with self._translate("Hover"):
            await locator.hover(timeout=self._timeout(timeout))
        return {"hovered": self._describe(ref, selector, text=text), "url": page.url}

    async def scroll(
        self,
        *,
        direction: str = "down",
        amount: int = 700,
        ref: str | None = None,
        selector: str | None = None,
    ) -> dict[str, Any]:
        """Scroll the page, or scroll a specific element into view."""
        page = await self._page()
        direction = direction.lower()

        if ref or selector:
            locator = await self._resolve(ref=ref, selector=selector, page=page)
            async with self._translate("Scroll to element"):
                await locator.scroll_into_view_if_needed()
        elif direction in {"top", "bottom"}:
            position = 0 if direction == "top" else 10**9
            await page.evaluate("(y) => window.scrollTo(0, y)", position)
        elif direction in {"up", "down", "left", "right"}:
            dx = dy = 0
            if direction == "down":
                dy = amount
            elif direction == "up":
                dy = -amount
            elif direction == "right":
                dx = amount
            elif direction == "left":
                dx = -amount
            await page.mouse.wheel(dx, dy)
            await page.wait_for_timeout(150)
        else:
            raise ValueError("direction must be up/down/left/right/top/bottom")

        position = await page.evaluate(
            """() => ({
                scroll_x: Math.round(window.scrollX),
                scroll_y: Math.round(window.scrollY),
                viewport_height: window.innerHeight,
                page_height: Math.max(
                    document.body ? document.body.scrollHeight : 0,
                    document.documentElement
                        ? document.documentElement.scrollHeight
                        : 0
                )
            })"""
        )
        return {"direction": direction, "url": page.url, **position}

    # ------------------------------------------------------------------
    # files / downloads
    # ------------------------------------------------------------------
    async def upload_files(
        self,
        files: list[str] | str,
        *,
        ref: str | None = None,
        selector: str | None = None,
        button_ref: str | None = None,
        button_selector: str | None = None,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        """Attach files to a file input, or open a file chooser and attach them.

        Two flows are supported:

        * ``ref``/``selector`` points at ``<input type="file">`` -> files are
          set directly.
        * ``ref``/``selector`` (or ``button_ref``/``button_selector``) points at
          a button that opens the OS file picker -> the native chooser is
          intercepted by Playwright.
        """
        page = await self._page()
        paths = [files] if isinstance(files, str) else list(files)
        if not paths:
            raise ValueError("No files to upload")
        resolved: list[str] = []
        for item in paths:
            path = Path(item).expanduser().resolve()
            if not path.exists():
                raise FileNotFoundError(path)
            resolved.append(str(path))

        direct = ref or selector
        trigger_ref = button_ref or (None if button_ref or button_selector else ref)
        trigger_selector = button_selector or (
            None if button_ref or button_selector else selector
        )

        if direct:
            candidate = await self._resolve(ref=ref, selector=selector, page=page)
            try:
                is_file_input = bool(
                    await candidate.evaluate(
                        "(el) => el.tagName === 'INPUT' && "
                        "(el.type || '').toLowerCase() === 'file'"
                    )
                )
            except PlaywrightError:
                is_file_input = False
            if is_file_input:
                async with self._translate("Set input files"):
                    await candidate.set_input_files(
                        resolved, timeout=self._timeout(timeout)
                    )
                return {
                    "uploaded": resolved,
                    "method": "input",
                    "url": page.url,
                }

        if trigger_ref or trigger_selector:
            trigger = await self._resolve(
                ref=trigger_ref, selector=trigger_selector, page=page
            )
        elif button_ref or button_selector:
            trigger = await self._resolve(
                ref=button_ref, selector=button_selector, page=page
            )
        else:
            # No target: find the first file input on the page/iframes.
            frames = page.frames or [page]
            for frame in frames:
                candidate = frame.locator('input[type="file"]')
                if await candidate.count() > 0:
                    async with self._translate("Set input files"):
                        await candidate.first.set_input_files(
                            resolved, timeout=self._timeout(timeout)
                        )
                    return {
                        "uploaded": resolved,
                        "method": "input",
                        "url": page.url,
                    }
            raise ElementNotFoundError(
                "No file input found. Pass the upload button's ref/selector."
            )

        async with self._translate("Choose files"):
            async with page.expect_file_chooser(
                timeout=self._timeout(timeout)
            ) as chooser_info:
                await trigger.click(timeout=self._timeout(timeout))
            chooser = await chooser_info.value
            await chooser.set_files(resolved)
        return {"uploaded": resolved, "method": "chooser", "url": page.url}

    async def screenshot(
        self,
        *,
        path: str | None = None,
        full_page: bool = False,
        ref: str | None = None,
        selector: str | None = None,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        """Take a screenshot of the page or a single element."""
        page = await self._page()
        if path:
            target = self.manager.resolve_path(path)
        else:
            stamp = time.strftime("%Y%m%d_%H%M%S")
            suffix = "element" if (ref or selector) else "page"
            target = self.config.screenshots_dir / f"{suffix}_{stamp}.png"
        if target.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
            target = target.with_suffix(".png")
        target.parent.mkdir(parents=True, exist_ok=True)

        async with self._translate("Screenshot"):
            if ref or selector:
                locator = await self._resolve(ref=ref, selector=selector, page=page)
                await locator.screenshot(
                    path=str(target), timeout=self._timeout(timeout)
                )
            else:
                await page.screenshot(
                    path=str(target),
                    full_page=full_page,
                    timeout=self._timeout(timeout),
                )
        return {
            "path": str(target),
            "bytes": target.stat().st_size if target.exists() else 0,
            "full_page": full_page,
            "url": page.url,
        }

    def downloads(self) -> list[str]:
        """List downloaded files, newest first."""
        directory = self.config.downloads_dir
        if not directory.exists():
            return []
        files = [path for path in directory.iterdir() if path.is_file()]
        files.sort(key=lambda item: item.stat().st_mtime, reverse=True)
        return [str(path) for path in files]

    # ------------------------------------------------------------------
    # waiting / reading
    # ------------------------------------------------------------------
    async def wait(
        self,
        *,
        seconds: float | None = None,
        selector: str | None = None,
        text: str | None = None,
        state: str = "visible",
        timeout: int | None = None,
    ) -> dict[str, Any]:
        """Wait for time, a selector or a piece of text."""
        page = await self._page()
        if selector:
            async with self._translate(f"Wait for selector {selector!r}"):
                await page.wait_for_selector(
                    selector,
                    state=state,  # type: ignore[arg-type]
                    timeout=timeout or self.config.default_timeout_ms,
                )
        elif text:
            locator = page.get_by_text(text, exact=False).first
            async with self._translate(f"Wait for text {text!r}"):
                await locator.wait_for(
                    state=state,  # type: ignore[arg-type]
                    timeout=timeout or self.config.default_timeout_ms,
                )
        else:
            await page.wait_for_timeout(
                int((seconds if seconds is not None else 1) * 1000)
            )
        return {"waited": True, "url": page.url}

    async def extract_text(
        self,
        *,
        selector: str | None = None,
        max_chars: int = 20_000,
    ) -> dict[str, Any]:
        """Read visible text from the page or one element."""
        page = await self._page()
        async with self._translate("Extract text"):
            if selector:
                locator = await self._resolve(selector=selector, page=page)
                text = await locator.inner_text()
            else:
                try:
                    text = await page.inner_text("body")
                except PlaywrightError:
                    text = await page.content()
        truncated = len(text) > max_chars
        if truncated:
            text = text[:max_chars].rstrip() + "\n... (truncated)"
        return {
            "text": text,
            "characters": len(text),
            "truncated": truncated,
            "url": page.url,
        }

    async def html(
        self,
        *,
        selector: str | None = None,
        max_chars: int = 50_000,
    ) -> dict[str, Any]:
        """Return raw HTML for the page or a single element."""
        page = await self._page()
        async with self._translate("Read HTML"):
            if selector:
                locator = await self._resolve(selector=selector, page=page)
                content = await locator.inner_html()
            else:
                content = await page.content()
        truncated = len(content) > max_chars
        if truncated:
            content = content[:max_chars] + "\n<!-- truncated -->"
        return {"html": content, "truncated": truncated, "url": page.url}

    async def links(self, *, limit: int = 200) -> dict[str, Any]:
        """List links visible in the main document."""
        page = await self._page()
        try:
            items = await page.evaluate(
                """(limit) => Array.from(document.querySelectorAll('a[href]'))
                    .slice(0, limit)
                    .map((anchor) => ({
                        text: (anchor.innerText || anchor.getAttribute('aria-label') || '')
                            .replace(/\\s+/g, ' ').trim().slice(0, 160),
                        href: anchor.href
                    }))
                    .filter((item) => item.href)""",
                limit,
            )
        except PlaywrightError as exc:
            raise BrowserActionError(f"Could not read links: {exc}") from exc
        return {"links": items, "url": page.url}

    # ------------------------------------------------------------------
    # tabs / misc
    # ------------------------------------------------------------------
    async def tabs(
        self,
        action: str = "list",
        *,
        index: int | None = None,
        url: str | None = None,
    ) -> dict[str, Any]:
        """List, open, switch or close tabs."""
        action = action.lower()
        if action == "list":
            return {"tabs": await self.manager.list_tabs()}
        if action in {"new", "open"}:
            page = await self.manager.new_page(url)
            return {"opened": page.url, "tabs": await self.manager.list_tabs()}
        if action in {"switch", "select"}:
            if index is None:
                raise ValueError("index is required to switch tabs")
            page = await self.manager.switch_tab(index)
            return {"url": page.url, "tabs": await self.manager.list_tabs()}
        if action == "close":
            tabs = await self.manager.close_tab(index)
            return {"tabs": tabs}
        raise ValueError("action must be list/new/switch/close")

    async def fill_form(self, fields: list[dict[str, Any]]) -> dict[str, Any]:
        """Fill several fields in one call.

        Each field is a dict with ``value`` plus one of ``ref``, ``selector``
        or ``label``::

            [{"ref": "f0e4", "value": "Karthikeya"},
             {"label": "Email", "value": "me@example.com"}]
        """
        results: list[dict[str, Any]] = []
        for field in fields:
            if "value" not in field:
                results.append({"field": field, "ok": False, "error": "missing value"})
                continue
            value = field["value"]
            try:
                result = await self.fill(
                    value,
                    ref=field.get("ref"),
                    selector=field.get("selector"),
                    label=field.get("label"),
                    index=field.get("index"),
                )
                results.append({"field": field, "ok": True, **result})
            except Exception as exc:  # noqa: BLE001 - collect per field
                results.append({"field": field, "ok": False, "error": str(exc)})
        filled = sum(1 for item in results if item["ok"])
        return {"filled": filled, "total": len(fields), "results": results}

    async def evaluate(self, expression: str, arg: Any | None = None) -> dict[str, Any]:
        """Run JavaScript in the page (power tool, use sparingly)."""
        page = await self._page()
        try:
            if arg is None:
                value = await page.evaluate(expression)
            else:
                value = await page.evaluate(expression, arg)
        except PlaywrightError as exc:
            raise BrowserActionError(f"Evaluate failed: {exc}") from exc
        return {"result": value, "url": page.url}

    async def status(self) -> dict[str, Any]:
        """Browser/tab status for the agent."""
        return await self.manager.status()

    async def close(self) -> None:
        """Shut the browser down."""
        await self.manager.stop()
