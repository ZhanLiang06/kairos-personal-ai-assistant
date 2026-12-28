"""
The web side of live updates: who hears about which request.

What a change stream is, and why, is explained in src/live.py.
"""

import asyncio
import json
from collections.abc import AsyncIterator

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src.auth.context import current_user
from src.live import bus, client_id, notify

TOPICS = ("finance", "conversations", "calendar")

# Cloudflare drops a connection that has been silent for 100 seconds, and
# phone networks often sooner. A comment line every 20 keeps it open.
HEARTBEAT_SECONDS = 20

CLIENT_HEADER = "x-kairos-client"


def _topics_for(method: str, path: str) -> tuple[list[str], str | None]:
    """Which topics a finished request changed, judged from its route alone."""
    if path.startswith("/api/integrations"):
        # The OAuth callback is a GET, and it is the request that connects.
        if method == "GET" and not path.endswith("/callback"):
            return [], None
        return ["calendar"], None

    if method in ("GET", "HEAD"):
        return [], None

    # /explain reads the ledger but changes nothing. Report settings are not
    # ledger data either: the skin sync writes them on every theme switch, and
    # that must not make every open Finance page refetch.
    if path.startswith("/api/finance/reports"):
        return [], None

    if path.startswith("/api/finance") and not path.endswith("/explain"):
        return ["finance"], None

    if path.startswith("/conversations/"):
        conversation_id = path.split("/")[2] or None
        return ["conversations"], conversation_id

    # /chat/stream announces from inside its run instead: the run is still
    # going when the response starts, and it knows which thread it is.
    return [], None


class ChangeNotifyMiddleware:
    """Announces a change once a successful write has finished sending.

    Sits inside the auth middleware, so the user is known. Waiting for the
    last body chunk, not the status line, means the refetch that follows
    sees the write.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        client = None
        for name, value in scope["headers"]:
            if name == CLIENT_HEADER.encode("latin-1"):
                client = value.decode("latin-1")[:64] or None
                break
        token = client_id.set(client)

        topics, conversation_id = _topics_for(scope["method"], scope["path"])
        status = 0

        async def send_and_watch(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)
            if (
                topics
                and message["type"] == "http.response.body"
                and not message.get("more_body", False)
                and status < 400
            ):
                notify(*topics, conversation_id=conversation_id)

        try:
            await self.app(scope, receive, send_and_watch)
        finally:
            client_id.reset(token)


router = APIRouter(prefix="/api", tags=["live"])


def _frame(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


async def _stream(user_id: str) -> AsyncIterator[str]:
    queue = bus.subscribe(user_id)
    try:
        # `retry` sets how soon the browser reconnects after a drop.
        yield "retry: 3000\n" + _frame("ready", {"topics": list(TOPICS)})
        while True:
            try:
                message = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SECONDS)
            except TimeoutError:
                yield ": keep-alive\n\n"
                continue
            yield _frame("change", message)
    finally:
        bus.unsubscribe(user_id, queue)


@router.get("/events")
async def events() -> StreamingResponse:
    """The calling user's change stream, as server-sent events."""
    user = current_user()
    return StreamingResponse(
        _stream(user.id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
