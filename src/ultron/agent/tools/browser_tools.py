import json
from typing import Any

from langchain_core.tools import StructuredTool

from ultron.agent.grounding import GroundingGuard
from ultron.browser.tools import BrowserToolbox, get_tool_specs

_browser_toolbox: BrowserToolbox | None = None


def get_browser_toolbox() -> BrowserToolbox:
    """Return the shared browser toolbox, creating it without starting a browser."""
    global _browser_toolbox
    if _browser_toolbox is None:
        _browser_toolbox = BrowserToolbox()
    return _browser_toolbox


def _make_tool(spec: dict[str, Any], guard: GroundingGuard | None = None) -> StructuredTool:
    name = spec["name"]

    async def invoke(**arguments: Any) -> str:
        arguments = {key: value for key, value in arguments.items() if value is not None}
        if guard is not None:
            try:
                guard.before_browser_call(name, arguments)
            except ValueError as error:
                guard.reject_write("browser_upload", str(error))
                raise
        result = await get_browser_toolbox().call(name, arguments)
        if guard is not None:
            guard.after_browser_call(name, arguments, result)
        return json.dumps(result, default=str)

    return StructuredTool.from_function(
        coroutine=invoke,
        name=name,
        description=spec["description"],
        args_schema=spec["parameters"],
    )


def get_browser_tools(guard: GroundingGuard | None = None) -> list[StructuredTool]:
    """Build LangChain tools from the browser package's tool specifications."""
    return [_make_tool(spec, guard) for spec in get_tool_specs()]


BROWSER_TOOLS = get_browser_tools()


async def close_browser() -> None:
    """Close the shared browser toolbox if it has been created."""
    global _browser_toolbox
    if _browser_toolbox is not None:
        toolbox = _browser_toolbox
        _browser_toolbox = None
        await toolbox.close()