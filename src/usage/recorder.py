"""
Records every model call Kairos makes: who, what for, how many tokens.

A `UsageRecorder` is attached to a model when it is built, so LangChain
calls it around each request, whichever way the request was made (the
agent's loop, structured output, a plain invoke). One chat message usually
means several rows, because the agent calls the model once per step.

The user comes from `current_user_or_none()`. Which conversation and run a
call belongs to comes from the LangChain config's metadata for the agent,
and from `usage_context` for the single calls.

LangChain catches and logs anything a callback raises, so a problem here
costs a row and never a reply.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import LLMResult

from src.auth.context import current_user_or_none
from src.usage.pricing import cost_nanos
from src.usage.store import ModelCall, record

# A call that never reported its end (its thread was killed, say) stops being
# shown as running after this long.
STALE_SECONDS = 600

_conversation_id: ContextVar[str | None] = ContextVar("kairos_usage_conversation", default=None)

_running: dict[UUID, dict[str, Any]] = {}
_running_lock = threading.Lock()


@contextmanager
def usage_context(conversation_id: str) -> Iterator[None]:
    """
    Attribute the model calls in this block to a conversation.

    Not for use around a `yield` in a streaming endpoint: Starlette runs each
    step of a generator in its own copy of the context.
    """
    token = _conversation_id.set(conversation_id)
    try:
        yield
    finally:
        _conversation_id.reset(token)


def running_calls() -> list[dict[str, Any]]:
    """Calls in progress in this process, oldest first."""
    cutoff = time.monotonic() - STALE_SECONDS
    with _running_lock:
        for run_id in [key for key, call in _running.items() if call["clock"] < cutoff]:
            del _running[run_id]
        return [
            {key: call[key] for key in ("user_id", "feature", "model", "started_at")}
            for call in _running.values()
        ]


def _announce() -> None:
    """Tell the owner's open dashboards. Imported late: the API imports the models."""
    from src.api.live import notify_owners

    notify_owners("usage")


class UsageRecorder(BaseCallbackHandler):
    def __init__(self, feature: str, model: str) -> None:
        self.feature = feature
        self.model = model

    def on_chat_model_start(self, serialized, messages, *, run_id: UUID, metadata=None, **kwargs) -> None:
        user = current_user_or_none()
        metadata = metadata or {}
        with _running_lock:
            _running[run_id] = {
                "clock": time.monotonic(),
                "started_at": datetime.now(UTC).isoformat(timespec="milliseconds"),
                "user_id": user.id if user else None,
                "feature": self.feature,
                "model": self.model,
                "conversation_id": metadata.get("kairos_conversation_id") or _conversation_id.get(),
                "run_id": metadata.get("kairos_run_id"),
            }
        _announce()

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs) -> None:
        generation = response.generations[0][0] if response.generations and response.generations[0] else None
        message = getattr(generation, "message", None)
        usage = getattr(message, "usage_metadata", None) or {}
        self._finish(run_id, usage=usage)

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs) -> None:
        # The class name only: the message can quote what was sent.
        self._finish(run_id, error=type(error).__name__)

    def _finish(self, run_id: UUID, usage: dict | None = None, error: str | None = None) -> None:
        with _running_lock:
            started = _running.pop(run_id, None)
        if started is None:
            return

        usage = usage or {}
        input_tokens = usage.get("input_tokens", 0)
        output_tokens = usage.get("output_tokens", 0)
        cached = (usage.get("input_token_details") or {}).get("cache_read", 0)
        thinking = (usage.get("output_token_details") or {}).get("reasoning", 0)

        try:
            record(
                ModelCall(
                    user_id=started["user_id"],
                    feature=self.feature,
                    model=self.model,
                    status="error" if error else "ok",
                    error=error,
                    duration_ms=int((time.monotonic() - started["clock"]) * 1000),
                    input_tokens=input_tokens,
                    cached_tokens=cached,
                    output_tokens=output_tokens,
                    thinking_tokens=thinking,
                    cost_nanos=None if error else cost_nanos(self.model, input_tokens, cached, output_tokens),
                    conversation_id=started["conversation_id"],
                    run_id=started["run_id"],
                )
            )
        finally:
            # The call is over even if its row could not be written.
            _announce()
