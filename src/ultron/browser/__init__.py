"""Ultron browser engine.

Public entry points::

    from ultron.browser import BrowserManager, BrowserActions, BrowserToolbox

    async with BrowserManager() as manager:
        actions = BrowserActions(manager)
        page = await actions.navigate("https://in.indeed.com/")
        snapshot = await actions.snapshot()
        print(snapshot.to_text())

        toolbox = BrowserToolbox(actions)
        await toolbox.call("browser_snapshot", {})
"""

from __future__ import annotations

from .actions import BrowserActions
from .config import BrowserConfig
from .errors import (
    BrowserActionError,
    BrowserError,
    BrowserLaunchError,
    BrowserNotStartedError,
    ElementNotFoundError,
    NavigationBlockedError,
)
from .manager import BrowserManager
from .perception import (
    ElementInfo,
    PageSnapshot,
    build_page_snapshot,
    search_snapshot,
)
from .security import DomainWhitelist
from .tools import (
    TOOL_SPECS,
    BrowserToolbox,
    as_openai_tools,
    get_tool_specs,
)

__all__ = [
    "TOOL_SPECS",
    "BrowserActionError",
    "BrowserActions",
    "BrowserConfig",
    "BrowserError",
    "BrowserLaunchError",
    "BrowserManager",
    "BrowserNotStartedError",
    "BrowserToolbox",
    "DomainWhitelist",
    "ElementInfo",
    "ElementNotFoundError",
    "NavigationBlockedError",
    "PageSnapshot",
    "as_openai_tools",
    "build_page_snapshot",
    "get_tool_specs",
    "search_snapshot",
]

__version__ = "0.1.0"
