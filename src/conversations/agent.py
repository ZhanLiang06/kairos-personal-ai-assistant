from collections.abc import Iterator
from time import perf_counter
from typing import Any
from uuid import uuid4

from langchain.agents import create_agent
from langchain_core.messages import BaseMessage, HumanMessage

from src.ai_model import build_model
from src.capabilities import Capabilities, current_capabilities
from src.conversations.events import final_event, status_event
from src.conversations.prompts import build_system_prompt
from src.core.settings import DEFAULT_MODEL
from src.tools.finance import FINANCE_TOOLS
from src.tools.general import format_current_time, get_current_time
from src.tools.google_calendar import (
    create_google_calendar_events,
    delete_google_calendar_events,
    list_google_calendar_events,
    update_google_calendar_events,
)
from src.tools.obsidian import (
    list_vault_structure,
    search_notes,
)
from src.tools.todos import (
    add_daily_todos,
    delete_daily_todos,
    list_daily_todos,
    update_daily_todos,
)

MAX_AGENT_STEPS = 20

NOTES_TOOLS = [list_vault_structure, search_notes]
CALENDAR_TOOLS = [
    create_google_calendar_events,
    list_google_calendar_events,
    update_google_calendar_events,
    delete_google_calendar_events,
]
TODO_TOOLS = [list_daily_todos, add_daily_todos, update_daily_todos, delete_daily_todos]


def tools_for(capabilities: Capabilities) -> list:
    """The tools one user's agent gets. A tool left out is one it can never call."""
    tools = [get_current_time]
    if capabilities.notes:
        tools += NOTES_TOOLS
    if capabilities.calendar:
        tools += CALENDAR_TOOLS
    if capabilities.todos:
        tools += TODO_TOOLS
    if capabilities.finance:
        tools += FINANCE_TOOLS
    return tools


def build_runtime_context() -> str:
    current_time = format_current_time()
    return f"Runtime context: current Malaysia date/time is {current_time}."


def build_user_content(
    user_question: str,
    runtime_context: str | None = None,
    images: list[dict[str, Any]] | None = None,
) -> str | list[dict[str, Any]]:
    """The user turn: a plain string, or text plus images when any were sent.

    A message carrying an image often has no words at all -- the question is
    implied by the screenshot -- so the text half is kept either way. The
    runtime context line is always worth sending.
    """
    context = runtime_context or build_runtime_context()
    text = f"{context}\n\nUser message: {user_question}"

    if not images:
        return text

    return [{"type": "text", "text": text}, *images]


def build_agent(capabilities: Capabilities | None = None):
    """An agent for the calling user: only their tools, and a prompt about only those."""
    capabilities = capabilities or current_capabilities()
    return create_agent(
        model=build_model("chat", DEFAULT_MODEL, temperature=1.0),
        tools=tools_for(capabilities),
        system_prompt=build_system_prompt(capabilities),
    )


def run_agent(user_question: str) -> str:
    """The reply to one question, with no history and nothing saved."""
    result = build_agent().invoke(
        {"messages": [HumanMessage(content=build_user_content(user_question))]},
        config={"recursion_limit": MAX_AGENT_STEPS},
    )
    return result["messages"][-1].text


def stream_agent_events(
    user_question: str,
    history: list[BaseMessage] | None = None,
    runtime_context: str | None = None,
    images: list[dict[str, Any]] | None = None,
    conversation_id: str | None = None,
) -> Iterator[dict[str, Any]]:
    """Run the agent on one message, yielding an event for each step it takes."""
    run_id = str(uuid4())
    started_at = perf_counter()
    last_event_at = started_at

    def stamped(event: dict[str, Any]) -> dict[str, Any]:
        """Add the run and its timing, which every event of a run carries."""
        nonlocal last_event_at

        now = perf_counter()
        event["data"].update(
            run_id=run_id,
            elapsed_ms=int((now - started_at) * 1000),
            step_ms=int((now - last_event_at) * 1000),
        )
        last_event_at = now
        return event

    agent = build_agent()
    user_content = build_user_content(user_question, runtime_context, images)
    messages = [*(history or []), HumanMessage(content=user_content)]
    reply = ""

    yield stamped(status_event("agent_started", "Starting assistant"))

    update_stream = agent.stream(
        {"messages": messages},
        config={
            "recursion_limit": MAX_AGENT_STEPS,
            # Read by UsageRecorder, to tie each model call to this reply.
            "metadata": {"kairos_conversation_id": conversation_id, "kairos_run_id": run_id},
        },
        stream_mode="updates",
    )

    for update in update_stream:
        model_messages = _node_messages(update.get("model"))
        if model_messages:
            reply = model_messages[-1].text
            for event in _model_events(model_messages[-1]):
                yield stamped(event)

        for tool_message in _node_messages(update.get("tools")):
            yield stamped(_tool_result_event(tool_message))

    yield stamped(status_event("agent_finished", "Assistant finished"))
    yield stamped(final_event(reply))


def _node_messages(node_update: Any) -> list[BaseMessage]:
    if isinstance(node_update, dict) and isinstance(node_update.get("messages"), list):
        return node_update["messages"]

    return []


def _model_events(message: BaseMessage) -> Iterator[dict[str, Any]]:
    """What one model answer means: tools it wants to use, or the final reply."""
    if message.additional_kwargs.get("reasoning_content"):
        yield status_event("reasoning_available", "The assistant reasoned about the next step")

    tool_calls = getattr(message, "tool_calls", None)
    if not tool_calls:
        yield status_event("assistant_response_ready", "Preparing final response")
        return

    batch_id = message.id or str(uuid4())
    for tool_call in tool_calls:
        yield status_event(
            "tool_call_requested",
            f"Planning to use tool: {tool_call['name']}",
            tool_name=tool_call["name"],
            tool_call_id=tool_call["id"],
            tool_call_batch_id=batch_id,
            tool_args=tool_call["args"],
        )


def _tool_result_event(message: BaseMessage) -> dict[str, Any]:
    result = message.text
    return status_event(
        "tool_result_received",
        f"Tool result received from {message.name}",
        tool_name=message.name,
        tool_call_id=getattr(message, "tool_call_id", None),
        result=result,
        result_preview=result[:500],
    )
