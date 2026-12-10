import asyncio
import base64
import json

from langchain.agents import create_agent
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool

from ultron.agent import vision
from ultron.agent.tools import browser_tools


class FakeVisionModel:
    def __init__(self, response="An application form is visible.", error=None):
        self.response = response
        self.error = error
        self.messages = None

    async def ainvoke(self, messages):
        self.messages = messages
        if self.error:
            raise self.error
        return type("Response", (), {"content": self.response})()


def test_describe_image_sends_text_and_base64_image(tmp_path, monkeypatch):
    image_path = tmp_path / "page.png"
    image_bytes = b"test image"
    image_path.write_bytes(image_bytes)
    model = FakeVisionModel()
    monkeypatch.setattr(vision, "create_vision_llm", lambda: model)

    result = asyncio.run(vision.describe_image(image_path, "What is visible?"))

    assert result == "An application form is visible."
    message = model.messages[0]
    assert isinstance(message, HumanMessage)
    assert message.content[0] == {"type": "text", "text": "What is visible?"}
    image = message.content[1]["image_url"]["url"]
    assert image.startswith("data:image/png;base64,")
    assert base64.b64decode(image.split(",", 1)[1]) == image_bytes


def test_image_content_block_rejects_oversized_screenshot(tmp_path, monkeypatch):
    image_path = tmp_path / "large.png"
    image_path.write_bytes(b"12345")
    monkeypatch.setenv("ULTRON_VISION_MAX_IMAGE_BYTES", "4")

    try:
        vision.image_content_block(image_path)
    except ValueError as error:
        assert "exceeds" in str(error)
    else:
        raise AssertionError("Expected oversized screenshot to be rejected")


def test_create_vision_llm_requires_provider_key(monkeypatch):
    monkeypatch.setenv("ULTRON_VISION_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    try:
        vision.create_vision_llm()
    except ValueError as error:
        assert "OPENAI_API_KEY" in str(error)
    else:
        raise AssertionError("Expected missing provider key to fail")


def test_screenshot_tool_marks_image_for_direct_attachment(monkeypatch, tmp_path):
    screenshot_path = tmp_path / "page.png"
    screenshot_path.write_bytes(b"screenshot")
    monkeypatch.delenv("ULTRON_VISION_PROVIDER", raising=False)

    class FakeToolbox:
        async def call(self, name, arguments):
            assert name == "browser_screenshot"
            assert "question" not in arguments
            return {"ok": True, "path": str(screenshot_path)}

    async def unexpected_analysis(*args, **kwargs):
        raise AssertionError("Direct attachment must not make a separate vision call")

    monkeypatch.setattr(browser_tools, "get_browser_toolbox", lambda: FakeToolbox())
    monkeypatch.setattr(browser_tools, "describe_image", unexpected_analysis)
    screenshot_tool = next(
        tool for tool in browser_tools.get_browser_tools()
        if tool.name == "browser_screenshot"
    )

    result = json.loads(asyncio.run(screenshot_tool.ainvoke({})))

    assert result["image_attached"] is True
    assert "analysis" not in result
    assert "data:image" not in json.dumps(result)


def test_screenshot_tool_separate_vision_is_opt_in(monkeypatch, tmp_path):
    screenshot_path = tmp_path / "page.png"
    screenshot_path.write_bytes(b"screenshot")
    monkeypatch.setenv("ULTRON_VISION_PROVIDER", "openai")

    class FakeToolbox:
        async def call(self, name, arguments):
            assert "question" not in arguments
            return {"ok": True, "path": str(screenshot_path)}

    async def fake_analysis(path, question):
        assert path == str(screenshot_path)
        assert question == "Read the visible heading."
        return "The heading says Jobs."

    monkeypatch.setattr(browser_tools, "get_browser_toolbox", lambda: FakeToolbox())
    monkeypatch.setattr(browser_tools, "describe_image", fake_analysis)
    screenshot_tool = next(
        tool for tool in browser_tools.get_browser_tools()
        if tool.name == "browser_screenshot"
    )

    result = json.loads(
        asyncio.run(screenshot_tool.ainvoke({"question": "Read the visible heading."}))
    )

    assert result["path"] == str(screenshot_path)
    assert result["analysis"] == "The heading says Jobs."
    assert "image_attached" not in result


def test_screenshot_tool_preserves_path_when_fallback_fails(monkeypatch, tmp_path):
    screenshot_path = tmp_path / "page.png"
    screenshot_path.write_bytes(b"screenshot")
    monkeypatch.setenv("ULTRON_VISION_PROVIDER", "deepseek")

    class FakeToolbox:
        async def call(self, name, arguments):
            return {"ok": True, "path": str(screenshot_path)}

    async def failed_analysis(path, question):
        raise RuntimeError("provider does not accept images")

    monkeypatch.setattr(browser_tools, "get_browser_toolbox", lambda: FakeToolbox())
    monkeypatch.setattr(browser_tools, "describe_image", failed_analysis)
    screenshot_tool = next(
        tool for tool in browser_tools.get_browser_tools()
        if tool.name == "browser_screenshot"
    )

    result = json.loads(asyncio.run(screenshot_tool.ainvoke({})))

    assert result["path"] == str(screenshot_path)
    assert "provider does not accept images" in result["vision_error"]


def test_screenshot_tool_reports_oversized_image(monkeypatch, tmp_path):
    screenshot_path = tmp_path / "page.png"
    screenshot_path.write_bytes(b"screenshot")
    monkeypatch.delenv("ULTRON_VISION_PROVIDER", raising=False)
    monkeypatch.setenv("ULTRON_VISION_MAX_IMAGE_BYTES", "4")

    class FakeToolbox:
        async def call(self, name, arguments):
            return {"ok": True, "path": str(screenshot_path)}

    monkeypatch.setattr(browser_tools, "get_browser_toolbox", lambda: FakeToolbox())
    screenshot_tool = next(
        tool for tool in browser_tools.get_browser_tools()
        if tool.name == "browser_screenshot"
    )

    result = json.loads(asyncio.run(screenshot_tool.ainvoke({})))

    assert "exceeds" in result["vision_error"]
    assert "Take a viewport or element screenshot" in result["vision_error"]
    assert "image_attached" not in result


def _tool_message(path, *, ok=True, name="browser_screenshot", extra=None):
    payload = {"ok": ok, "path": str(path)}
    if extra:
        payload.update(extra)
    return ToolMessage(
        content=json.dumps(payload),
        tool_call_id="screenshot-call",
        name=name,
    )


class _FakeRequest:
    def __init__(self, messages):
        self.messages = messages

    def override(self, **kwargs):
        return _FakeRequest(kwargs.get("messages", self.messages))


def _image_blocks(messages):
    return [
        block
        for message in messages
        if isinstance(message, HumanMessage) and isinstance(message.content, list)
        for block in message.content
        if isinstance(block, dict) and block.get("type") == "image_url"
    ]


def test_middleware_attaches_only_latest_images_without_mutating_messages(tmp_path, monkeypatch):
    paths = [tmp_path / f"page-{index}.png" for index in range(3)]
    for index, path in enumerate(paths):
        path.write_bytes(f"image-{index}".encode())
    messages = [
        HumanMessage(content="Inspect pages"),
        _tool_message(paths[0]),
        ToolMessage(content="other tool result", tool_call_id="other"),
        _tool_message(paths[1]),
        _tool_message(paths[2]),
    ]
    original_messages = list(messages)
    monkeypatch.setenv("ULTRON_VISION_MAX_IMAGES", "2")
    middleware = vision.ScreenshotVisionMiddleware()

    updated = middleware._request_with_images(_FakeRequest(messages))

    blocks = _image_blocks(updated.messages)
    assert len(blocks) == 2
    assert [
        base64.b64decode(block["image_url"]["url"].split(",", 1)[1])
        for block in blocks
    ] == [b"image-1", b"image-2"]
    assert updated.messages[0] is messages[0]
    assert messages == original_messages
    assert len(messages) == 5


def test_middleware_inserts_image_after_contiguous_tool_results(tmp_path):
    screenshot_path = tmp_path / "page.png"
    screenshot_path.write_bytes(b"image")
    messages = [
        HumanMessage(content="Inspect page"),
        _tool_message(screenshot_path),
        ToolMessage(content="another browser output", tool_call_id="other"),
    ]

    updated = vision.ScreenshotVisionMiddleware()._request_with_images(
        _FakeRequest(messages)
    )

    assert isinstance(updated.messages[1], ToolMessage)
    assert isinstance(updated.messages[2], ToolMessage)
    assert isinstance(updated.messages[3], HumanMessage)
    assert _image_blocks(updated.messages[3:])


def test_middleware_skips_missing_failed_and_fallback_screenshots(tmp_path):
    valid_path = tmp_path / "page.png"
    valid_path.write_bytes(b"image")
    messages = [
        _tool_message(tmp_path / "missing.png"),
        _tool_message(valid_path, ok=False),
        _tool_message(valid_path, extra={"analysis": "fallback used"}),
        _tool_message(valid_path, name="browser_snapshot"),
    ]

    updated = vision.ScreenshotVisionMiddleware()._request_with_images(
        _FakeRequest(messages)
    )

    assert _image_blocks(updated.messages) == []


class RecordingChatModel(BaseChatModel):
    calls: list = []

    @property
    def _llm_type(self):
        return "recording-test-model"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.calls.append(messages)
        if len(self.calls) == 1:
            response = AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "browser_screenshot",
                        "args": {},
                        "id": "screenshot-call",
                        "type": "tool_call",
                    }
                ],
            )
        else:
            response = AIMessage(content="I can see the page.")
        return ChatResult(generations=[ChatGeneration(message=response)])


def test_agent_model_receives_screenshot_as_image_input(tmp_path):
    screenshot_path = tmp_path / "page.png"
    screenshot_path.write_bytes(b"image")

    @tool("browser_screenshot")
    def browser_screenshot() -> str:
        """Return a screenshot result."""
        return json.dumps({"ok": True, "path": str(screenshot_path), "image_attached": True})

    model = RecordingChatModel()
    agent = create_agent(
        model=model,
        tools=[browser_screenshot],
        middleware=[vision.ScreenshotVisionMiddleware()],
    )

    result = agent.invoke({"messages": [HumanMessage(content="Inspect the page.")]})

    assert result["messages"][-1].content == "I can see the page."
    model_messages = model.calls[-1]
    blocks = _image_blocks(model_messages)
    assert len(blocks) == 1
    assert base64.b64decode(blocks[0]["image_url"]["url"].split(",", 1)[1]) == b"image"
    assert not _image_blocks(result["messages"])