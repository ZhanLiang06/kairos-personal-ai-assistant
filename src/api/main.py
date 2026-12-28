import json
import logging
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator

from src.api.account import router as account_router
from src.api.attachments import (
    AttachmentError,
    ChatImage,
    delete_attachments,
    image_blocks,
    save_attachments,
)
from src.api.attachments import router as attachment_router
from src.api.calendar import router as calendar_router
from src.api.finance import router as finance_router
from src.api.integrations import router as integrations_router
from src.api.live import ChangeNotifyMiddleware, notify
from src.api.live import router as live_router
from src.api.reports import router as reports_router
from src.api.usage import router as usage_router
from src.auth.middleware import AuthMiddleware
from src.db.conver_sqlite import (
    add_assistant_message,
    add_run_error,
    add_tool_call,
    add_tool_result,
    add_user_message,
    create_conversation,
    delete_conversation,
    get_conversation,
    get_conversation_attachment_ids,
    get_conversation_events,
    list_conversations,
    set_user_conversation_title,
    update_generated_conversation_title,
)
from src.llm.conversation_context import build_conversation_context
from src.llm.conversation_title import generate_conversation_title
from src.llm.image_digest import describe_attachments
from src.llm.langchain_agent import build_runtime_context, message_text, run_agent, stream_agent_events
from src.logging.agent_event_log import append_agent_event
from src.usage.recorder import usage_context

load_dotenv()

# Library loggers stay at WARNING. Kairos's own report progress, never what
# people wrote: data/logs is shared, while each chat belongs to one user.
logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("src").setLevel(logging.INFO)
logger = logging.getLogger(__name__)

# The frontend is a separate Vite build deployed to Cloudflare Pages, so this
# app serves JSON only. 5173 is the Vite dev server; 4173 is `vite preview`.
ALLOWED_ORIGINS = [
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "http://127.0.0.1:4173",
    "http://localhost:4173",
    "https://kairos.zhanliang.dev",
    # Old domain, kept while it still serves the previous build. Remove once
    # it is retired in Cloudflare.
    "https://bojiakpui-xyz-student-web-app.me",
    "https://www.bojiakpui-xyz-student-web-app.me",
]

app = FastAPI(title="Personal Assistance with AI Agents", description="An API for personal assistance using AI agents.")
TITLE_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="conversation-title")

# Innermost: it needs the user the auth middleware sets, and it announces a
# write to the user's other devices once the response has gone out.
app.add_middleware(ChangeNotifyMiddleware)

# Added before CORS, so it sits inside CORS: its 401 and 403 answers then still
# carry CORS headers and the frontend can read them.
app.add_middleware(AuthMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    # PUT and DELETE are needed by the finance dashboard's CRUD calls.
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
    # X-Kairos-Client tags a write with the tab that made it (src/api/live.py).
    allow_headers=["Content-Type", "X-Kairos-Client"],
)

# Nothing is created at start-up. The accounts database sets itself up on
# first use (src/auth/users.py), and each user's finance and conversation
# databases on that user's first request (src/userspace.py).

app.include_router(account_router)
# Before the finance router, so /api/finance/reports never meets a finance path parameter.
app.include_router(reports_router)
app.include_router(finance_router)
app.include_router(calendar_router)
app.include_router(attachment_router)
app.include_router(integrations_router)
app.include_router(live_router)
app.include_router(usage_router)

class ChatRequest(BaseModel):
    # An image can be the whole message -- a pasted receipt asks its own
    # question -- so text is only required when nothing is attached.
    message: str = Field(default="", description="User message to send to the agent.")
    conversation_id: str | None = Field(
        default=None,
        description="Selected conversation ID. If omitted, a new conversation is created.",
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
    id: str
    title: str
    title_source: str
    created_at: str
    updated_at: str


class ConversationEventResponse(BaseModel):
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

def _resolve_conversation_id(
    requested_conversation_id: str | None,
) -> tuple[str, bool]:
    if requested_conversation_id is None:
        return create_conversation(), True

    conversation = get_conversation(requested_conversation_id)
    if conversation is None:
        raise HTTPException(
            status_code=404,
            detail="Conversation not found.",
        )

    return requested_conversation_id, False


def _generate_and_store_conversation_title(
    conversation_id: str,
    first_user_message: str,
) -> str | None:
    with usage_context(conversation_id):
        generated_title = generate_conversation_title(first_user_message)
    if update_generated_conversation_title(conversation_id, generated_title):
        return generated_title

    return None

def _title_seed(message: str, attachments: list) -> str:
    """What the title generator names a thread by.

    An image-only message has no words to title a thread with, so the digest
    summary stands in for them.
    """
    if message.strip():
        return message

    summaries = [
        attachment.fields.get("summary")
        for attachment in attachments
        if attachment.fields.get("summary")
    ]
    return "; ".join(summaries) if summaries else "Shared an image"


def _sse_event(event: str, data: dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False)
    return f"event: {event}\ndata: {payload}\n\n"

@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "Personal Assistance with AI Agents"}

@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest) -> ChatResponse:
    message = run_agent(request.message)
    reply = message_text(message[-1])
    return ChatResponse(reply=reply)

@app.post("/chat/stream")
def chat_stream(request: ChatRequest) -> StreamingResponse:
    conversation_id, created_new_conversation = _resolve_conversation_id(
        request.conversation_id,
    )
    
    def event_generator():
        stored_tool_event = False
        final_reply: str | None = None
        latest_run_id: str | None = None
        tool_call_batch_by_id: dict[str, str] = {}
        title_future = None

        try:
            runtime_context = build_runtime_context()
            history = build_conversation_context(conversation_id)
            logger.info("Chat %s: run starting with %d earlier messages", conversation_id, len(history))

            # Storing the images first means a rejection is reported before the
            # run starts, rather than halfway through a reply about them.
            try:
                attachments = save_attachments(request.images)
            except AttachmentError as attachment_error:
                # The conversation row was created before the request could be
                # checked, so a rejection here would otherwise leave an empty
                # thread sitting in the sidebar.
                if created_new_conversation:
                    delete_conversation(conversation_id)

                yield _sse_event("error", {
                    "message": "attachment_rejected",
                    "detail": str(attachment_error),
                })
                return

            yield _sse_event("status", {
                "code": "conversation_ready",
                "message": "Conversation ready",
                "conversation_id": conversation_id,
                "attachments": [attachment.as_dict() for attachment in attachments],
            })

            if attachments:
                # One vision call per image, before the agent runs. It is the
                # only time these pixels are ever read: later turns replay the
                # transcription this produces.
                yield _sse_event("status", {
                    "code": "reading_images",
                    "message": f"Reading {len(attachments)} image(s)",
                })
                with usage_context(conversation_id):
                    describe_attachments(attachments)
                yield _sse_event("status", {
                    "code": "images_read",
                    "message": "Images read",
                    "attachments": [attachment.as_dict() for attachment in attachments],
                })

            add_user_message(
                conversation_id,
                request.message,
                runtime_context=runtime_context,
                attachments=[attachment.as_dict() for attachment in attachments],
            )
            # Other devices see the thread, and the question, before the run ends.
            notify("conversations", conversation_id=conversation_id)

            if created_new_conversation:
                # A plain thread pool starts with an empty context, so the
                # title would be written with no user set. copy_context()
                # carries this request's user across.
                title_future = TITLE_EXECUTOR.submit(
                    copy_context().run,
                    _generate_and_store_conversation_title,
                    conversation_id,
                    _title_seed(request.message, attachments),
                )

            for agent_event in stream_agent_events(
                request.message,
                history=history,
                runtime_context=runtime_context,
                images=image_blocks(attachments),
                conversation_id=conversation_id,
            ):
                append_agent_event(agent_event)

                event_data = agent_event["data"]
                logger.info(
                    "Chat %s: %s %s",
                    conversation_id,
                    event_data.get("code", agent_event["event"]),
                    event_data.get("tool_name", ""),
                )
                latest_run_id = event_data.get("run_id", latest_run_id)

                stored_tool_event, event_final_reply = _add_conversation_event_to_db(
                    conversation_id,
                    agent_event,
                    stored_tool_event,
                    tool_call_batch_by_id,
                )
                if event_final_reply is not None:
                    final_reply = event_final_reply

                yield _sse_event(agent_event["event"], agent_event["data"])
            
            if final_reply is None or not final_reply.strip():
                add_run_error(
                    conversation_id=conversation_id,
                    error_message="Agent run ended without a final response.",
                    run_id=latest_run_id,
                )

        except Exception as exc:
            # The message can quote the chat, so only its type is logged. The
            # user's own thread keeps the full text.
            logger.error("Chat %s: run failed with %s", conversation_id, type(exc).__name__)
            yield _sse_event("error", {
                    "message": "agent_run_failed",
                    "detail": str(exc),
                },)
            add_run_error(conversation_id, str(exc),run_id=latest_run_id)

        # The agent's tools may have recorded a purchase or booked an event,
        # so every topic is stale, not only the thread.
        notify("conversations", "finance", "calendar", conversation_id=conversation_id)

        if title_future is not None:
            try:
                title = title_future.result()
            except Exception as title_error:
                logger.warning("Conversation title generation failed: %s", type(title_error).__name__)
            else:
                if title is not None:
                    notify("conversations", conversation_id=conversation_id)
                    yield _sse_event("status", {
                        "code": "conversation_title_updated",
                        "message": "Conversation title updated",
                        "conversation_id": conversation_id,
                        "title": title,
                    })
            
    return StreamingResponse(
        event_generator(), 
        media_type="text/event-stream", 
        headers={
            "Cache-Control": "no-cache", 
            "X-Accel-Buffering": "no"
        }
    )

@app.get("/conversations", response_model=list[ConversationResponse])
def conversations() -> list[ConversationResponse]:
    return [
        ConversationResponse(
            id=conversation.id,
            title=conversation.title,
            title_source=conversation.title_source,
            created_at=conversation.created_at,
            updated_at=conversation.updated_at,
        )
        for conversation in list_conversations()
    ]

@app.get("/conversations/{conversation_id}", response_model=ConversationDetailResponse)
def conversation_detail(conversation_id: str) -> ConversationDetailResponse:
    conversation = get_conversation(conversation_id)
    if conversation is None:
        raise HTTPException(
            status_code=404,
            detail="Conversation not found.",
        )

    events = get_conversation_events(conversation_id)

    return ConversationDetailResponse(
        conversation=ConversationResponse(
            id=conversation.id,
            title=conversation.title,
            title_source=conversation.title_source,
            created_at=conversation.created_at,
            updated_at=conversation.updated_at,
        ),
        events=[
            ConversationEventResponse(
                id=event.id,
                event_type=event.event_type,
                content=event.content,
                tool_name=event.tool_name,
                tool_call_id=event.tool_call_id,
                tool_call_batch_id=event.tool_call_batch_id,
                tool_args_json=event.tool_args_json,
                tool_result=event.tool_result,
                tool_result_preview=event.tool_result_preview,
                status=event.status,
                run_id=event.run_id,
                created_at=event.created_at,
                attachments=_parse_attachments(event.attachments_json),
            )
            for event in events
        ],
    )


@app.delete("/conversations/{conversation_id}", status_code=204)
def remove_conversation(conversation_id: str) -> None:
    # The thread list needs a way to drop a thread. Deleting a conversation
    # removes its events too, so the agent cannot rebuild history from it.
    if get_conversation(conversation_id) is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    # The rows are about to go, so the ids have to be read before the delete.
    delete_attachments(get_conversation_attachment_ids(conversation_id))
    delete_conversation(conversation_id)


@app.patch("/conversations/{conversation_id}/title", response_model=ConversationResponse)
def update_conversation_title(
    conversation_id: str,
    request: ConversationTitleUpdateRequest,
) -> ConversationResponse:
    title = " ".join(request.title.split())
    if not title:
        raise HTTPException(status_code=422, detail="Conversation title cannot be empty.")

    if not set_user_conversation_title(conversation_id, title):
        raise HTTPException(status_code=404, detail="Conversation not found.")

    conversation = get_conversation(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    return ConversationResponse(
        id=conversation.id,
        title=conversation.title,
        title_source=conversation.title_source,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
    )

def _parse_attachments(attachments_json: str | None) -> list[dict[str, Any]]:
    if not attachments_json:
        return []

    try:
        parsed = json.loads(attachments_json)
    except json.JSONDecodeError:
        return []

    return parsed if isinstance(parsed, list) else []


def _add_conversation_event_to_db(
    conversation_id: str,
    agent_event: dict[str, Any],
    stored_tool_event: bool,
    tool_call_batch_by_id: dict[str, str],
) -> tuple[bool, str | None]:
    event_name = agent_event["event"]
    event_data = agent_event["data"]
    run_id = event_data.get("run_id")
    final_reply: str | None = None

    if event_name == "status":
        code = event_data.get("code")

        if code == "tool_call_requested":
            stored_tool_event = True
            tool_call_id = event_data.get("tool_call_id")
            tool_call_batch_id = event_data.get("tool_call_batch_id")
            if tool_call_id and tool_call_batch_id:
                tool_call_batch_by_id[tool_call_id] = tool_call_batch_id

            add_tool_call(
                conversation_id=conversation_id,
                tool_name=event_data.get("tool_name", "tool"),
                tool_call_id=tool_call_id,
                tool_call_batch_id=tool_call_batch_id,
                tool_args=event_data.get("tool_args", {}),
                run_id=run_id,
            )

        if code == "tool_result_received":
            stored_tool_event = True
            result_preview = event_data.get("result_preview", "")
            tool_call_id = event_data.get("tool_call_id")
            add_tool_result(
                conversation_id=conversation_id,
                tool_name=event_data.get("tool_name", "tool"),
                tool_call_id=tool_call_id,
                tool_call_batch_id=tool_call_batch_by_id.get(tool_call_id),
                tool_result=event_data.get("result"),
                result_preview=result_preview,
                run_id=run_id,
            )

    elif event_name == "final":
        final_reply = event_data.get("reply", "")
        if final_reply.strip():
            add_assistant_message(
                conversation_id=conversation_id,
                content=final_reply,
                run_id=run_id,
            )
    
    return stored_tool_event, final_reply
