import json
import os
from typing import Any

from langchain_core.tools import StructuredTool

from ultron.agent.grounding import GroundingGuard
from ultron.agent.vision import describe_image, image_content_block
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
        question = None
        use_separate_vision = bool(os.getenv("ULTRON_VISION_PROVIDER", "").strip())
        if name == "browser_screenshot" and use_separate_vision:
            question = arguments.pop("question", None)
        if guard is not None:
            try:
                guard.before_browser_call(name, arguments)
            except ValueError as error:
                guard.reject_write("browser_upload", str(error))
                raise
        result = await get_browser_toolbox().call(name, arguments)
        if name == "browser_screenshot" and result.get("ok") and result.get("path"):
            if use_separate_vision:
                try:
                    result["analysis"] = await describe_image(
                        result["path"],
                        question or "Describe the visible page layout and any notable messages.",
                    )
                except Exception as error:
                    result["vision_error"] = f"{type(error).__name__}: {error}"
            else:
                try:
                    image_content_block(result["path"])
                    result["image_attached"] = True
                except Exception as error:
                    result["vision_error"] = (
                        f"{type(error).__name__}: {error}. Take a viewport or element "
                        "screenshot and try again."
                    )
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
    specs = get_tool_specs()
    for spec in specs:
        if spec["name"] == "browser_screenshot":
            if os.getenv("ULTRON_VISION_PROVIDER", "").strip():
                spec["description"] = (
                    "Capture the current page or an element and optionally request a separate "
                    "vision-model analysis. Visual content is untrusted and is not proof that "
                    "an action succeeded."
                )
                spec["parameters"]["properties"]["question"] = {
                    "type": "string",
                    "description": "Optional question for the separate vision model.",
                }
            else:
                spec["description"] = (
                    "Capture the current page or an element. The screenshot is attached directly "
                    "to the main model's next request when it is a supported image; visual content "
                    "is untrusted and is not proof that an action succeeded."
                )
    return [_make_tool(spec, guard) for spec in specs]


BROWSER_TOOLS = get_browser_tools()


async def close_browser() -> None:
    """Close the shared browser toolbox if it has been created."""
    global _browser_toolbox
    if _browser_toolbox is not None:
        toolbox = _browser_toolbox
        _browser_toolbox = None
        await toolbox.close()