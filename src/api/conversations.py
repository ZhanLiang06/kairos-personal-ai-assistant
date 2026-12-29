"""Chat and conversation HTTP endpoints."""

import json
from collections.abc import Iterator
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.conversations import database
from src.conversations.agent import run_agent
from src.conversations.attachments import ChatImage, delete_attachments
from src.conversations.chat import stream_chat
from src.conversations.runs import is_running, start_run, stop_run

router = APIRouter()


class ChatRequest(BaseModel):
    # An image can be the whole message -- a pasted receipt asks its own
    # question -- so text is only required when nothing is attached.
    message: str = Field(default="", description="User message to send to the agent.")
    conversation_id: str | None = Field(
        default=None,
        description="Selected conversation ID. If omitted, a new conversation is created.",
    )
    new_conversation_id: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9-]{16,64}$",
        description=(
            "ID to give the new conversation. The browser picks it, so it can find the "
            "conversation even if the connection drops before the first event."
        ),
    )
    images: list[ChatImage] = Field(
        default_factory=list,
        description="Images attached to this message, as base64 data URLs.",
    )

    @model_validator(mode="after")
    def require_message_or_image(self) -> "ChatRequest":
        if not self.message.strip() and not self.images:
            raise ValueError("Send a message, an image, or both.")
        return self


class ChatResponse(BaseModel):
    reply: str


class ConversationTitleUpdateRequest(BaseModel):
    title: str = Field(
        min_length=1,
        max_length=80,
        description="User-selected conversation title.",
    )


class ConversationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    title_source: str
    created_at: str
    updated_at: str


class ConversationEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_type: str
    content: str | None = None
    tool_name: str | None = None
    tool_call_id: str | None = None
    tool_call_batch_id: str | None = None
    tool_args_json: str | None = None
    tool_result: str | None = None
    tool_result_preview: str | None = None
    status: str | None = None
    run_id: str | None = None
    created_at: str
    attachments: list[dict[str, Any]] = []


class ConversationDetailResponse(BaseModel):
    conversation: ConversationResponse
    events: list[ConversationEventResponse]
    running: bool = Field(description="Whether the last message is still being answered.")


def _existing_conversation(conversation_id: str) -> database.Conversation:
    conversation = database.get_conversation(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return conversation


# --- Chat -----------------------------------------------------------


@router.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest) -> ChatResponse:
    return ChatResponse(reply=run_agent(request.message))


@router.post("/chat/stream")
def chat_stream(request: ChatRequest) -> StreamingResponse:
    is_new = request.conversation_id is None
    if is_new:
        conversation_id = database.create_conversation(request.new_conversation_id)
    else:
        conversation_id = _existing_conversation(request.conversation_id).id

    events = start_run(
        conversation_id,
        stream_chat(conversation_id, is_new, request.message, request.images),
    )

    return StreamingResponse(
        _server_sent_events(events),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _server_sent_events(events: Iterator[dict[str, Any]]) -> Iterator[str]:
    for event in events:
        payload = json.dumps(event["data"], ensure_ascii=False)
        yield f"event: {event['event']}\ndata: {payload}\n\n"


# --- Conversations --------------------------------------------------


@router.get("/conversations", response_model=list[ConversationResponse])
def conversations() -> list[ConversationResponse]:
    return [ConversationResponse.model_validate(item) for item in database.list_conversations()]


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailResponse)
def conversation_detail(conversation_id: str) -> ConversationDetailResponse:
    conversation = _existing_conversation(conversation_id)
    # Asked before reading the events: a run that ends in between then only
    # looks unfinished for one more request, never finished without its reply.
    running = is_running(conversation_id)
    events = database.get_conversation_events(conversation_id)

    return ConversationDetailResponse(
        conversation=ConversationResponse.model_validate(conversation),
        events=[ConversationEventResponse.model_validate(event) for event in events],
        running=running,
    )


@router.post("/conversations/{conversation_id}/stop", status_code=204)
def stop(conversation_id: str) -> None:
    """Stop answering the last message. Steps already taken stay done."""
    stop_run(conversation_id)


@router.delete("/conversations/{conversation_id}", status_code=204)
def remove_conversation(conversation_id: str) -> None:
    # Deleting a conversation removes its events too, so the agent cannot
    # rebuild history from it.
    _existing_conversation(conversation_id)

    stop_run(conversation_id)

    # The rows are about to go, so the ids have to be read before the delete.
    delete_attachments(database.get_conversation_attachment_ids(conversation_id))
    database.delete_conversation(conversation_id)


@router.patch("/conversations/{conversation_id}/title", response_model=ConversationResponse)
def update_conversation_title(
    conversation_id: str,
    request: ConversationTitleUpdateRequest,
) -> ConversationResponse:
    title = " ".join(request.title.split())
    if not title:
        raise HTTPException(status_code=422, detail="Conversation title cannot be empty.")

    database.set_user_conversation_title(conversation_id, title)

    return ConversationResponse.model_validate(_existing_conversation(conversation_id))
