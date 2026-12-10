"""Framework-agnostic tool definitions for the browser engine.

An agent layer can consume :data:`TOOL_SPECS` (OpenAI function-calling style)
and dispatch calls through :class:`BrowserToolbox`.  No LangChain or model SDK
is required here.
"""

from __future__ import annotations

import asyncio
import copy
import logging
from contextlib import nullcontext
from typing import Any

from .actions import BrowserActions
from .challenges import is_google_sign_in, same_site
from .errors import BrowserError
from .manager import BrowserManager

logger = logging.getLogger(__name__)

_READ_ONLY_TOOLS = {
    "status", "snapshot", "find", "extract_text", "links", "html",
    "screenshot", "downloads",
}
_NAVIGATION_TOOLS = {"open", "back", "forward", "reload", "tabs"}


def is_read_only(name: str, arguments: dict[str, Any]) -> bool:
    name = name.removeprefix("browser_")
    if name == "tabs":
        return str(arguments.get("action") or "list").lower() == "list"
    return name in _READ_ONLY_TOOLS


_TARGET_PROPERTIES: dict[str, Any] = {
    "ref": {
        "type": "string",
        "description": "Element ref from browser_snapshot, e.g. 'f0e12'.",
    },
    "selector": {
        "type": "string",
        "description": "CSS selector. Prefer refs from browser_snapshot.",
    },
}


def _object(
    properties: dict[str, Any],
    required: list[str] | None = None,
    *,
    additional: bool = False,
) -> dict[str, Any]:
    schema: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": additional,
    }
    if required:
        schema["required"] = required
    return schema


TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "browser_status",
        "description": ("Show the current URL, title, open tabs and browser status."),
        "parameters": _object({}),
    },
    {
        "name": "browser_open",
        "description": (
            "Open a URL in the active tab. Only whitelisted job-portal domains "
            "are allowed. Use this to open Indeed, Wellfound, etc."
        ),
        "parameters": _object(
            {
                "url": {"type": "string", "description": "Absolute or bare URL."},
                "wait_until": {
                    "type": "string",
                    "enum": ["commit", "domcontentloaded", "load", "networkidle"],
                    "default": "domcontentloaded",
                },
                "timeout": {"type": "integer", "description": "Timeout in ms."},
            },
            ["url"],
        ),
    },
    {
        "name": "browser_snapshot",
        "description": (
            "Describe the current page: URL, title, tabs and every visible "
            "interactive element with a ref that click/type/fill/upload accept. "
            "Call this after opening a page or after the page changes."
        ),
        "parameters": _object(
            {
                "max_elements": {"type": "integer", "default": 250},
                "include_aria": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include the accessibility tree (larger).",
                },
                "include_text": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include visible page text (larger).",
                },
                "max_text_chars": {"type": "integer", "default": 8000},
            }
        ),
    },
    {
        "name": "browser_find",
        "description": (
            "Search the current page for text, buttons or links matching a "
            "query. Returns matching element refs."
        ),
        "parameters": _object(
            {
                "query": {"type": "string"},
                "limit": {"type": "integer", "default": 25},
            },
            ["query"],
        ),
    },
    {
        "name": "browser_click",
        "description": (
            "Click an element by ref (preferred), CSS selector, label, role or "
            'visible text. Example: {"ref": "f0e12"}.'
        ),
        "parameters": _object(
            {
                **_TARGET_PROPERTIES,
                "text": {"type": "string"},
                "role": {"type": "string"},
                "name": {"type": "string"},
                "label": {"type": "string"},
                "index": {
                    "type": "integer",
                    "description": "Pick the Nth match when several match.",
                },
                "timeout": {"type": "integer"},
                "wait_after_ms": {"type": "integer", "default": 0},
            }
        ),
    },
    {
        "name": "browser_type",
        "description": (
            "Click a field and type into it key by key. Use for autocomplete "
            "inputs and search boxes that react to typing."
        ),
        "parameters": _object(
            {
                **_TARGET_PROPERTIES,
                "label": {"type": "string"},
                "index": {"type": "integer"},
                "text": {"type": "string"},
                "clear": {"type": "boolean", "default": True},
                "delay_ms": {"type": "integer", "default": 25},
                "timeout": {"type": "integer"},
            },
            ["text"],
        ),
    },
    {
        "name": "browser_fill",
        "description": (
            "Replace an input/textarea/contenteditable value directly. Faster "
            "and more reliable than typing for normal forms."
        ),
        "parameters": _object(
            {
                **_TARGET_PROPERTIES,
                "label": {"type": "string"},
                "index": {"type": "integer"},
                "value": {"type": "string"},
                "timeout": {"type": "integer"},
            },
            ["value"],
        ),
    },
    {
        "name": "browser_fill_form",
        "description": (
            "Fill several fields in one call. fields is a list such as "
            '[{"ref": "f0e3", "value": "Karthikeya"}, '
            '{"label": "Email", "value": "me@example.com"}].'
        ),
        "parameters": _object(
            {
                "fields": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "ref": {"type": "string"},
                            "selector": {"type": "string"},
                            "label": {"type": "string"},
                            "index": {"type": "integer"},
                            "value": {"type": "string"},
                        },
                        "required": ["value"],
                    },
                }
            },
            ["fields"],
        ),
    },
    {
        "name": "browser_press",
        "description": (
            "Press a key or key combo. With a ref/selector the key goes to that "
            "element (useful for Enter after typing); without, to the page."
        ),
        "parameters": _object(
            {
                **_TARGET_PROPERTIES,
                "key": {
                    "type": "string",
                    "description": "e.g. Enter, Escape, Tab, Control+A, PageDown",
                },
                "timeout": {"type": "integer"},
            },
            ["key"],
        ),
    },
    {
        "name": "browser_select",
        "description": "Choose an option in a <select> dropdown.",
        "parameters": _object(
            {
                **_TARGET_PROPERTIES,
                "value": {"type": "string"},
                "label": {"type": "string"},
                "option_index": {"type": "integer"},
                "timeout": {"type": "integer"},
            }
        ),
    },
    {
        "name": "browser_check",
        "description": "Check or uncheck a checkbox or radio button.",
        "parameters": _object(
            {
                **_TARGET_PROPERTIES,
                "label": {"type": "string"},
                "checked": {"type": "boolean", "default": True},
                "timeout": {"type": "integer"},
            }
        ),
    },
    {
        "name": "browser_hover",
        "description": "Hover an element to reveal menus or tooltips.",
        "parameters": _object(
            {
                **_TARGET_PROPERTIES,
                "text": {"type": "string"},
                "timeout": {"type": "integer"},
            }
        ),
    },
    {
        "name": "browser_scroll",
        "description": (
            "Scroll the page up/down/left/right/top/bottom, or scroll a "
            "specific element into view."
        ),
        "parameters": _object(
            {
                "direction": {
                    "type": "string",
                    "enum": ["up", "down", "left", "right", "top", "bottom"],
                    "default": "down",
                },
                "amount": {"type": "integer", "default": 700},
                **_TARGET_PROPERTIES,
            }
        ),
    },
    {
        "name": "browser_screenshot",
        "description": (
            "Take a PNG screenshot of the page or an element. Returns the saved "
            "file path."
        ),
        "parameters": _object(
            {
                "path": {
                    "type": "string",
                    "description": "Optional file name/path.",
                },
                "full_page": {"type": "boolean", "default": False},
                **_TARGET_PROPERTIES,
                "timeout": {"type": "integer"},
            }
        ),
    },
    {
        "name": "browser_upload",
        "description": (
            "Attach files (resume, cover letter) to a file input. Provide the "
            "file input's ref/selector, or the upload button's ref/selector."
        ),
        "parameters": _object(
            {
                "files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Absolute paths on the server.",
                },
                **_TARGET_PROPERTIES,
                "button_ref": {"type": "string"},
                "button_selector": {"type": "string"},
                "timeout": {"type": "integer"},
            },
            ["files"],
        ),
    },
    {
        "name": "browser_wait",
        "description": (
            "Wait for a number of seconds, a CSS selector, or visible text."
        ),
        "parameters": _object(
            {
                "seconds": {"type": "number"},
                "selector": {"type": "string"},
                "text": {"type": "string"},
                "state": {
                    "type": "string",
                    "enum": ["attached", "detached", "visible", "hidden"],
                    "default": "visible",
                },
                "timeout": {"type": "integer"},
            }
        ),
    },
    {
        "name": "browser_extract_text",
        "description": "Read visible text from the whole page or one element.",
        "parameters": _object(
            {
                "selector": {"type": "string"},
                "max_chars": {"type": "integer", "default": 20000},
            }
        ),
    },
    {
        "name": "browser_links",
        "description": "List links visible in the main document.",
        "parameters": _object({"limit": {"type": "integer", "default": 200}}),
    },
    {
        "name": "browser_html",
        "description": "Read raw HTML of the page or one element.",
        "parameters": _object(
            {
                "selector": {"type": "string"},
                "max_chars": {"type": "integer", "default": 50000},
            }
        ),
    },
    {
        "name": "browser_back",
        "description": "Go back in browser history.",
        "parameters": _object({"timeout": {"type": "integer"}}),
    },
    {
        "name": "browser_forward",
        "description": "Go forward in browser history.",
        "parameters": _object({"timeout": {"type": "integer"}}),
    },
    {
        "name": "browser_reload",
        "description": "Reload the current page.",
        "parameters": _object({"timeout": {"type": "integer"}}),
    },
    {
        "name": "browser_tabs",
        "description": "List open tabs, open a new tab, switch tabs or close one.",
        "parameters": _object(
            {
                "action": {
                    "type": "string",
                    "enum": ["list", "new", "switch", "close"],
                    "default": "list",
                },
                "index": {"type": "integer"},
                "url": {"type": "string"},
            }
        ),
    },
    {
        "name": "browser_eval",
        "description": (
            "Run JavaScript in the page. Powerful escape hatch for tricky "
            "widgets; prefer normal actions when possible."
        ),
        "parameters": _object(
            {
                "expression": {"type": "string"},
                "arg": {"description": "Optional JSON argument."},
            },
            ["expression"],
        ),
    },
    {
        "name": "browser_downloads",
        "description": "List files downloaded by the browser, newest first.",
        "parameters": _object({}),
    },
]


def get_tool_specs() -> list[dict[str, Any]]:
    """Return a copy of the tool specs."""
    return copy.deepcopy(TOOL_SPECS)


def as_openai_tools() -> list[dict[str, Any]]:
    """Return specs wrapped for the OpenAI ``tools`` parameter."""
    return [
        {"type": "function", "function": copy.deepcopy(spec)} for spec in TOOL_SPECS
    ]


class BrowserToolbox:
    """Dispatch tool calls to a :class:`BrowserActions` instance.

    Usage::

        async with BrowserManager() as manager:
            toolbox = BrowserToolbox(BrowserActions(manager))
            result = await toolbox.call(
                "browser_open", {"url": "https://in.indeed.com/"}
            )
    """

    def __init__(
        self,
        actions: BrowserActions | None = None,
        *,
        manager: BrowserManager | None = None,
    ) -> None:
        if actions is None:
            manager = manager or BrowserManager()
            actions = BrowserActions(manager)
        self.actions = actions
        self._mutations = asyncio.Lock()

    @property
    def manager(self) -> BrowserManager:
        return self.actions.manager

    def specs(self) -> list[dict[str, Any]]:
        return get_tool_specs()

    def openai_tools(self) -> list[dict[str, Any]]:
        return as_openai_tools()

    async def call(
        self, name: str, arguments: dict[str, Any] | None = None, *, manual: bool = False
    ) -> dict[str, Any]:
        """Run a tool by name and never raise; errors are returned."""
        read_only = is_read_only(name, arguments or {})
        async with nullcontext() if read_only else self._mutations:
            return await self._call(name, arguments, manual=manual, read_only=read_only)

    async def _call(
        self, name: str, arguments: dict[str, Any] | None, *, manual: bool, read_only: bool
    ) -> dict[str, Any]:
        arguments = dict(arguments or {})
        action = name.removeprefix("browser_")
        handler = getattr(self, f"_tool_{action}", None)
        if handler is None:
            return {
                "ok": False,
                "error": f"Unknown browser tool: {name!r}",
                "error_type": "UnknownTool",
            }
        try:
            page = self.manager.active_page
            tab_action = str(arguments.get("action", "")).lower() if action == "tabs" else ""
            intervention = {}
            if page and not read_only and (
                not manual or (action not in _NAVIGATION_TOOLS and is_google_sign_in(page.url))
            ):
                intervention = await self.manager.page_challenge(page)
            if action == "open":
                arguments["new_tab"] = not manual and bool(intervention)
            if not manual and (action == "open" or tab_action in {"new", "open"}):
                if isinstance(url := arguments.get("url"), str):
                    intervention = await self._navigation_intervention(
                        self.actions._normalize_url(url)
                    )
            if intervention and tab_action not in {"switch", "select"}:
                return {
                    "ok": False,
                    "error": "Browser input is paused pending user intervention.",
                    "error_type": "BrowserInterventionRequired",
                    "url": page.url if page else "",
                    **intervention,
                }
            if action == "fill_form":
                arguments["manual"] = manual
            result = await handler(**arguments)
            if isinstance(result, dict) and not read_only and action not in {"open", "click"}:
                if page := self.manager.active_page:
                    result.update(await self.manager.page_challenge(page))
        except BrowserError as exc:
            logger.debug("Tool %s failed: %s", name, exc)
            page = self.manager.active_page
            return {
                "ok": False,
                "error": str(exc),
                "error_type": type(exc).__name__,
                **(await self.manager.page_challenge(page) if not read_only and page else {}),
            }
        except TypeError as exc:
            return {
                "ok": False,
                "error": f"Invalid arguments for {name}: {exc}",
                "error_type": "InvalidArguments",
            }
        except Exception as exc:
            logger.exception("Unexpected error in tool %s", name)
            return {
                "ok": False,
                "error": str(exc),
                "error_type": type(exc).__name__,
            }
        if isinstance(result, dict):
            payload = dict(result)
            payload.setdefault("ok", True)
            return payload
        return {"ok": True, "result": result}

    async def _navigation_intervention(self, destination: str) -> dict[str, Any]:
        for page in self.manager.intervention_pages():
            if same_site(page.url, destination):
                if intervention := await self.manager.page_challenge(page):
                    return {"url": page.url, **intervention}
        return {}

    async def close(self) -> None:
        await self.actions.close()

    # ------------------------------------------------------------------
    # individual tools
    # ------------------------------------------------------------------
    async def _tool_status(self) -> dict[str, Any]:
        return await self.actions.status()

    async def _tool_open(
        self,
        url: str,
        wait_until: str = "domcontentloaded",
        timeout: int | None = None,
        new_tab: bool = False,
    ) -> dict[str, Any]:
        return await self.actions.navigate(
            url, wait_until=wait_until, timeout=timeout, new_tab=new_tab
        )

    async def _tool_snapshot(
        self,
        max_elements: int = 250,
        include_aria: bool = False,
        include_text: bool = False,
        max_text_chars: int = 8_000,
    ) -> dict[str, Any]:
        snapshot = await self.actions.snapshot(
            max_elements=max_elements,
            include_aria=include_aria,
            include_text=include_text,
            max_text_chars=max_text_chars,
        )
        payload = snapshot.to_dict()
        payload["text"] = snapshot.to_text(
            include_aria=include_aria, include_text=include_text
        )
        return payload

    async def _tool_find(self, query: str, limit: int = 25) -> dict[str, Any]:
        return await self.actions.find(query, limit=limit)

    async def _tool_click(
        self,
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
        return await self.actions.click(
            ref=ref,
            selector=selector,
            text=text,
            role=role,
            name=name,
            label=label,
            index=index,
            timeout=timeout,
            wait_after_ms=wait_after_ms,
        )

    async def _tool_type(
        self,
        text: str,
        ref: str | None = None,
        selector: str | None = None,
        label: str | None = None,
        index: int | None = None,
        clear: bool = True,
        delay_ms: int = 25,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        return await self.actions.type_text(
            text,
            ref=ref,
            selector=selector,
            label=label,
            index=index,
            clear=clear,
            delay_ms=delay_ms,
            timeout=timeout,
        )

    async def _tool_fill(
        self,
        value: str,
        ref: str | None = None,
        selector: str | None = None,
        label: str | None = None,
        index: int | None = None,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        return await self.actions.fill(
            value,
            ref=ref,
            selector=selector,
            label=label,
            index=index,
            timeout=timeout,
        )

    async def _tool_fill_form(
        self, fields: list[dict[str, Any]], *, manual: bool = False
    ) -> dict[str, Any]:
        return await self.actions.fill_form(fields, manual=manual)

    async def _tool_press(
        self,
        key: str,
        ref: str | None = None,
        selector: str | None = None,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        return await self.actions.press(
            key, ref=ref, selector=selector, timeout=timeout
        )

    async def _tool_select(
        self,
        ref: str | None = None,
        selector: str | None = None,
        value: str | None = None,
        label: str | None = None,
        option_index: int | None = None,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        return await self.actions.select_option(
            ref=ref,
            selector=selector,
            value=value,
            label=label,
            option_index=option_index,
            timeout=timeout,
        )

    async def _tool_check(
        self,
        ref: str | None = None,
        selector: str | None = None,
        label: str | None = None,
        checked: bool = True,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        return await self.actions.check(
            ref=ref,
            selector=selector,
            label=label,
            checked=checked,
            timeout=timeout,
        )

    async def _tool_hover(
        self,
        ref: str | None = None,
        selector: str | None = None,
        text: str | None = None,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        return await self.actions.hover(
            ref=ref, selector=selector, text=text, timeout=timeout
        )

    async def _tool_scroll(
        self,
        direction: str = "down",
        amount: int = 700,
        ref: str | None = None,
        selector: str | None = None,
    ) -> dict[str, Any]:
        return await self.actions.scroll(
            direction=direction, amount=amount, ref=ref, selector=selector
        )

    async def _tool_screenshot(
        self,
        path: str | None = None,
        full_page: bool = False,
        ref: str | None = None,
        selector: str | None = None,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        return await self.actions.screenshot(
            path=path,
            full_page=full_page,
            ref=ref,
            selector=selector,
            timeout=timeout,
        )

    async def _tool_upload(
        self,
        files: list[str],
        ref: str | None = None,
        selector: str | None = None,
        button_ref: str | None = None,
        button_selector: str | None = None,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        return await self.actions.upload_files(
            files,
            ref=ref,
            selector=selector,
            button_ref=button_ref,
            button_selector=button_selector,
            timeout=timeout,
        )

    async def _tool_wait(
        self,
        seconds: float | None = None,
        selector: str | None = None,
        text: str | None = None,
        state: str = "visible",
        timeout: int | None = None,
    ) -> dict[str, Any]:
        return await self.actions.wait(
            seconds=seconds,
            selector=selector,
            text=text,
            state=state,
            timeout=timeout,
        )

    async def _tool_extract_text(
        self, selector: str | None = None, max_chars: int = 20_000
    ) -> dict[str, Any]:
        return await self.actions.extract_text(selector=selector, max_chars=max_chars)

    async def _tool_links(self, limit: int = 200) -> dict[str, Any]:
        return await self.actions.links(limit=limit)

    async def _tool_html(
        self, selector: str | None = None, max_chars: int = 50_000
    ) -> dict[str, Any]:
        return await self.actions.html(selector=selector, max_chars=max_chars)

    async def _tool_back(self, timeout: int | None = None) -> dict[str, Any]:
        return await self.actions.go_back(timeout=timeout)

    async def _tool_forward(self, timeout: int | None = None) -> dict[str, Any]:
        return await self.actions.go_forward(timeout=timeout)

    async def _tool_reload(self, timeout: int | None = None) -> dict[str, Any]:
        return await self.actions.reload(timeout=timeout)

    async def _tool_tabs(
        self,
        action: str = "list",
        index: int | None = None,
        url: str | None = None,
    ) -> dict[str, Any]:
        return await self.actions.tabs(action, index=index, url=url)

    async def _tool_eval(
        self, expression: str, arg: Any | None = None
    ) -> dict[str, Any]:
        return await self.actions.evaluate(expression, arg)

    async def _tool_downloads(self) -> dict[str, Any]:
        return {"downloads": self.actions.downloads()}
