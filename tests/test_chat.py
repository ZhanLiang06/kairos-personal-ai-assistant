"""One chat turn: what the browser is told, and what is saved for the next turn."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from src.conversations import agent, chat
from src.conversations.attachments import ChatImage
from src.conversations.context import build_conversation_context
from src.conversations.database import (
    create_conversation,
    get_conversation,
    get_conversation_events,
    set_user_conversation_title,
)


class FakeAgent:
    """Replays model and tool messages the way LangGraph streams them."""

    def __init__(self, updates):
        self.updates = updates

    def stream(self, *args, **kwargs):
        for update in self.updates:
            if isinstance(update, Exception):
                raise update
            yield update


TOOL_RUN = [
    {
        "model": {
            "messages": [
                AIMessage(
                    content="",
                    id="batch-1",
                    tool_calls=[
                        {"name": "add", "args": {"x": 1}, "id": "call-1"},
                        {"name": "look", "args": {}, "id": "call-2"},
                    ],
                )
            ]
        }
    },
    {"tools": {"messages": [ToolMessage("one", name="add", tool_call_id="call-1")]}},
    {"tools": {"messages": [ToolMessage("two", name="look", tool_call_id="call-2")]}},
    {"model": {"messages": [AIMessage(content="All done", id="batch-2")]}},
]


@pytest.fixture
def run_chat(signed_in_user, monkeypatch):
    """Send one message to an agent that replays the given updates."""
    monkeypatch.setattr(chat, "generate_conversation_title", lambda text: f"About {text}")

    def run(updates, conversation_id=None, message="hello", images=()):
        monkeypatch.setattr(agent, "build_agent", lambda: FakeAgent(updates))
        is_new = conversation_id is None
        conversation_id = conversation_id or create_conversation()
        events = list(chat.stream_chat(conversation_id, is_new, message, list(images)))
        return conversation_id, events

    return run


def names(events):
    return [event["data"].get("code", event["event"]) for event in events]


def test_a_run_is_announced_step_by_step(run_chat):
    _, events = run_chat(TOOL_RUN)

    assert names(events) == [
        "conversation_ready",
        "agent_started",
        "tool_call_requested",
        "tool_call_requested",
        "tool_result_received",
        "tool_result_received",
        "assistant_response_ready",
        "agent_finished",
        "final",
        "conversation_title_updated",
    ]
    run_events = [event["data"] for event in events[1:-1]]
    assert len({data["run_id"] for data in run_events}) == 1
    assert all(data["elapsed_ms"] >= data["step_ms"] >= 0 for data in run_events)
    assert events[-2]["data"]["reply"] == "All done"


def test_the_next_turn_replays_the_tools_of_the_last_one(run_chat):
    conversation_id, _ = run_chat(TOOL_RUN)

    question, calls, first, second, reply = build_conversation_context(conversation_id)

    assert isinstance(question, HumanMessage) and question.content.endswith("User message: hello")
    assert [call["id"] for call in calls.tool_calls] == ["call-1", "call-2"]
    assert calls.tool_calls[0]["args"] == {"x": 1}
    assert (first.content, second.content, reply.content) == ("one", "two", "All done")


def test_a_failed_run_is_reported_and_kept_in_the_thread(run_chat):
    conversation_id, events = run_chat([TOOL_RUN[0], RuntimeError("no quota")])

    error = next(event for event in events if event["event"] == "error")
    assert error["data"] == {"message": "agent_run_failed", "detail": "no quota"}

    last = get_conversation_events(conversation_id)[-1]
    assert (last.event_type, last.content, last.status) == ("run_error", "no quota", "failed")
    assert last.run_id == events[1]["data"]["run_id"]


def test_a_run_without_a_reply_is_kept_as_an_error(run_chat):
    conversation_id, _ = run_chat([{"model": {"messages": [AIMessage(content="  ")]}}])

    stored = get_conversation_events(conversation_id)
    assert [event.event_type for event in stored] == ["user_message", "run_error"]


@pytest.mark.parametrize("existing", [False, True])
def test_a_rejected_image_leaves_no_empty_thread(run_chat, existing):
    conversation_id = create_conversation() if existing else None
    bad = ChatImage(data_url="data:text/plain;base64,aGk=")

    conversation_id, events = run_chat(TOOL_RUN, conversation_id, images=[bad])

    assert names(events) == ["error"]
    assert events[0]["data"]["message"] == "attachment_rejected"
    # Only a thread made for this message goes; an older one keeps its history.
    assert (get_conversation(conversation_id) is not None) == existing


def test_a_title_the_user_chose_is_not_replaced(run_chat, monkeypatch):
    def rename_first(text):
        set_user_conversation_title(conversation_id, "Mine")
        return "Generated"

    monkeypatch.setattr(chat, "generate_conversation_title", rename_first)
    monkeypatch.setattr(agent, "build_agent", lambda: FakeAgent(TOOL_RUN))
    conversation_id = create_conversation()

    events = list(chat.stream_chat(conversation_id, True, "hello", []))

    assert names(events)[-1] == "final"
    assert get_conversation(conversation_id).title == "Mine"
