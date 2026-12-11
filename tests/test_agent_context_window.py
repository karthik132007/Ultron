import asyncio

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.runtime import Runtime
from pydantic import Field

from ultron.agent import context_window


class RecordingSummaryModel(BaseChatModel):
    calls: list[list] = Field(default_factory=list)

    @property
    def _llm_type(self):
        return "recording-summary-test-model"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.calls.append(messages)
        return ChatResult(
            generations=[
                ChatGeneration(message=AIMessage(content="Concise task summary"))
            ]
        )


def test_context_middleware_summarizes_old_messages_and_keeps_current_task(monkeypatch):
    monkeypatch.setattr(context_window, "SUMMARY_TRIGGER_TOKENS", 50)
    monkeypatch.setattr(context_window, "RECENT_CONTEXT_TOKENS", 10)
    monkeypatch.setattr(context_window, "SUMMARY_INPUT_TOKENS", 100)
    monkeypatch.setattr(context_window, "TASK_ANCHOR_TOKENS", 50)
    model = RecordingSummaryModel()
    middleware = context_window.build_context_window_middleware(model)
    current_task = HumanMessage(content="Continue with the current listing.")
    initial_task = HumanMessage(
        content="Search internships on Wellfound and LinkedIn; skip Indeed."
    )
    messages = [
        initial_task,
        AIMessage(content="Old analysis. " * 100),
        current_task,
    ]

    updated = asyncio.run(
        middleware.abefore_model({"messages": messages}, Runtime(context=None))
    )

    assert updated is not None
    assert len(model.calls) == 1
    assert isinstance(updated["messages"][0], RemoveMessage)
    assert any(
        isinstance(message, HumanMessage)
        and "Concise task summary" in message.content
        for message in updated["messages"]
    )
    assert updated["messages"][-1] == current_task
    assert "Original user task" in model.calls[0][-1].text
    assert "Old analysis." in model.calls[0][-1].text
