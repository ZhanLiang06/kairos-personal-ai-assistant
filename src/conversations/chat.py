"""One chat turn, from the user's message to the saved reply."""

import logging
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import copy_context
from typing import Any

from src.conversations.agent import build_runtime_context, stream_agent_events
from src.conversations.attachments import (
    Attachment,
    AttachmentError,
    ChatImage,
    image_blocks,
    save_attachments,
)
from src.conversations.context import build_conversation_context
from src.conversations.database import (
    add_assistant_message,
    add_run_error,
    add_tool_call,
    add_tool_result,
    add_user_message,
    delete_conversation,
    update_generated_conversation_title,
)
from src.conversations.event_log import append_agent_event
from src.conversations.events import error_event, status_event
from src.conversations.image_digest import describe_attachments
from src.conversations.title import generate_conversation_title
from src.live import notify
from src.usage.recorder import usage_context

logger = logging.getLogger(__name__)

TITLE_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="conversation-title")


class RunRecorder:
    """Saves what the agent does during one run to its conversation."""

    def __init__(self, conversation_id: str) -> None:
        self.conversation_id = conversation_id
        self.run_id: str | None = None
        self.final_reply = ""
        self._batch_by_tool_call: dict[str, str] = {}

    def save(self, event: dict[str, Any]) -> None:
        data = event["data"]
        self.run_id = data.get("run_id", self.run_id)

        if event["event"] == "final":
            self._save_reply(data.get("reply", ""))
        elif data.get("code") == "tool_call_requested":
            self._save_tool_call(data)
        elif data.get("code") == "tool_result_received":
            self._save_tool_result(data)

    def save_error(self, message: str) -> None:
        add_run_error(self.conversation_id, message, run_id=self.run_id)

    def _save_reply(self, reply: str) -> None:
        self.final_reply = reply
        if reply.strip():
            add_assistant_message(self.conversation_id, reply, run_id=self.run_id)

    def _save_tool_call(self, data: dict[str, Any]) -> None:
        tool_call_id = data.get("tool_call_id")
        batch_id = data.get("tool_call_batch_id")
        if tool_call_id and batch_id:
            self._batch_by_tool_call[tool_call_id] = batch_id

        add_tool_call(
            conversation_id=self.conversation_id,
            tool_name=data.get("tool_name", "tool"),
            tool_call_id=tool_call_id,
            tool_call_batch_id=batch_id,
            tool_args=data.get("tool_args", {}),
            run_id=self.run_id,
        )

    def _save_tool_result(self, data: dict[str, Any]) -> None:
        tool_call_id = data.get("tool_call_id")
        add_tool_result(
            conversation_id=self.conversation_id,
            tool_name=data.get("tool_name", "tool"),
            tool_call_id=tool_call_id,
            tool_call_batch_id=self._batch_by_tool_call.get(tool_call_id),
            tool_result=data.get("result"),
            result_preview=data.get("result_preview", ""),
            run_id=self.run_id,
        )


def stream_chat(
    conversation_id: str,
    is_new_conversation: bool,
    message: str,
    images: list[ChatImage],
) -> Iterator[dict[str, Any]]:
    """Answer one message, yielding an event for each step as it happens."""
    recorder = RunRecorder(conversation_id)
    title: Future | None = None

    try:
        runtime_context = build_runtime_context()
        history = build_conversation_context(conversation_id)
        logger.info("Chat %s: run starting with %d earlier messages", conversation_id, len(history))

        # Storing the images first means a rejection is reported before the
        # run starts, rather than halfway through a reply about them.
        try:
            attachments = save_attachments(images)
        except AttachmentError as error:
            # The conversation row was created before the request could be
            # checked, so a rejection here would otherwise leave an empty
            # thread sitting in the sidebar.
            if is_new_conversation:
                delete_conversation(conversation_id)
            yield error_event("attachment_rejected", str(error))
            return

        yield status_event(
            "conversation_ready",
            "Conversation ready",
            conversation_id=conversation_id,
            attachments=[attachment.as_dict() for attachment in attachments],
        )

        if attachments:
            yield from _read_images(conversation_id, attachments)

        add_user_message(
            conversation_id,
            message,
            runtime_context=runtime_context,
            attachments=[attachment.as_dict() for attachment in attachments],
        )
        # Other devices see the thread, and the question, before the run ends.
        notify("conversations", conversation_id=conversation_id)

        if is_new_conversation:
            title = _start_title(conversation_id, _title_seed(message, attachments))

        for event in stream_agent_events(
            message,
            history=history,
            runtime_context=runtime_context,
            images=image_blocks(attachments),
            conversation_id=conversation_id,
        ):
            append_agent_event(event)
            data = event["data"]
            logger.info(
                "Chat %s: %s %s",
                conversation_id,
                data.get("code", event["event"]),
                data.get("tool_name", ""),
            )
            recorder.save(event)
            yield event

        if not recorder.final_reply.strip():
            recorder.save_error("Agent run ended without a final response.")

    except Exception as error:
        # The message can quote the chat, so only its type is logged. The
        # user's own thread keeps the full text.
        logger.error("Chat %s: run failed with %s", conversation_id, type(error).__name__)
        yield error_event("agent_run_failed", str(error))
        recorder.save_error(str(error))

    # The agent's tools may have recorded a purchase or booked an event,
    # so every topic is stale, not only the thread.
    notify("conversations", "finance", "calendar", conversation_id=conversation_id)

    if title is not None:
        yield from _finish_title(conversation_id, title)


def _read_images(conversation_id: str, attachments: list[Attachment]) -> Iterator[dict[str, Any]]:
    """
    One vision call per image, before the agent runs. It is the only time these
    pixels are ever read: later turns replay the transcription this produces.
    """
    yield status_event("reading_images", f"Reading {len(attachments)} image(s)")
    with usage_context(conversation_id):
        describe_attachments(attachments)
    yield status_event(
        "images_read",
        "Images read",
        attachments=[attachment.as_dict() for attachment in attachments],
    )


# --- The title of a new conversation --------------------------------


def _title_seed(message: str, attachments: list[Attachment]) -> str:
    """
    What the title generator names a thread by.

    An image-only message has no words to title a thread with, so the digest
    summary stands in for them.
    """
    if message.strip():
        return message

    summaries = [
        attachment.fields["summary"]
        for attachment in attachments
        if attachment.fields.get("summary")
    ]
    return "; ".join(summaries) if summaries else "Shared an image"


def _start_title(conversation_id: str, seed: str) -> Future:
    """Write the title in the background, so the reply does not wait for it."""
    # A plain thread pool starts with an empty context, so the title would be
    # written with no user set. copy_context() carries this request's user across.
    return TITLE_EXECUTOR.submit(copy_context().run, _write_title, conversation_id, seed)


def _write_title(conversation_id: str, seed: str) -> str | None:
    """The new title, or None when the user has already chosen one."""
    with usage_context(conversation_id):
        title = generate_conversation_title(seed)
    return title if update_generated_conversation_title(conversation_id, title) else None


def _finish_title(conversation_id: str, pending: Future) -> Iterator[dict[str, Any]]:
    try:
        title = pending.result()
    except Exception as error:
        logger.warning("Conversation title generation failed: %s", type(error).__name__)
        return

    if title is not None:
        notify("conversations", conversation_id=conversation_id)
        yield status_event(
            "conversation_title_updated",
            "Conversation title updated",
            conversation_id=conversation_id,
            title=title,
        )
