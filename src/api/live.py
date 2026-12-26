"""
Live updates: tell a user's other open devices that something changed.

Every write a user makes (a transaction, a renamed thread, a chat run that
recorded a purchase) is announced on that user's change stream. Each open
tab holds one `GET /api/events` connection and refetches what the
announcement names. The stream carries *what* changed, never the data
itself, so the normal endpoints stay the one place that shapes a response
and checks who may see it.

Topics:

- `finance`: transactions, categories, budgets, goals.
- `conversations`: the thread list or a thread's messages. Carries
  `conversation_id` when one thread is meant.
- `calendar`: the calendar connection or its events.
- `usage`: a model call started or finished, any user's. Owner only, sent by
  `notify_owners`.

The bus lives in this process's memory. That fits how Kairos runs: one
uvicorn process behind the tunnel. A second worker would need a shared
broker (Redis pub/sub, say) in its place.

Each tab sends a random client id in the `X-Kairos-Client` header on its
writes. An announcement carries the id of the tab that caused it, so that
tab can skip refetching what it already shows.
"""

import asyncio
import json
import threading
from collections.abc import AsyncIterator
from contextvars import ContextVar

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src.auth.context import current_user, current_user_or_none
from src.auth.users import get_user

TOPICS = ("finance", "conversations", "calendar")

# Cloudflare drops a connection that has been silent for 100 seconds, and
# phone networks often sooner. A comment line every 20 keeps it open.
HEARTBEAT_SECONDS = 20

CLIENT_HEADER = "x-kairos-client"

_client_id: ContextVar[str | None] = ContextVar("kairos_client_id", default=None)


class ChangeBus:
    """Fan-out of change announcements to each user's open streams.

    Writes happen on worker threads (sync endpoints, the agent's tools), so
    `publish` is thread-safe: it hands the message to each subscriber's own
    event loop rather than touching the queue directly.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]]] = {}

    def subscribe(self, user_id: str) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=100)
        entry = (asyncio.get_running_loop(), queue)
        with self._lock:
            self._subscribers.setdefault(user_id, []).append(entry)
        return queue

    def unsubscribe(self, user_id: str, queue: asyncio.Queue) -> None:
        with self._lock:
            entries = [entry for entry in self._subscribers.get(user_id, []) if entry[1] is not queue]
            if entries:
                self._subscribers[user_id] = entries
            else:
                self._subscribers.pop(user_id, None)

    def publish(self, user_id: str, message: dict) -> None:
        with self._lock:
            entries = list(self._subscribers.get(user_id, []))
        for loop, queue in entries:
            try:
                loop.call_soon_threadsafe(_offer, queue, message)
            except RuntimeError:
                # That stream's loop has closed; its unsubscribe is on the way.
                pass

    def subscribed_users(self) -> list[str]:
        with self._lock:
            return list(self._subscribers)

    def subscriber_count(self, user_id: str) -> int:
        with self._lock:
            return len(self._subscribers.get(user_id, []))


def _offer(queue: asyncio.Queue, message: dict) -> None:
    # A stream that stopped reading should not grow without bound. Losing an
    # announcement only means a refetch happens at the next one, or when the
    # tab is looked at again.
    try:
        queue.put_nowait(message)
    except asyncio.QueueFull:
        pass


bus = ChangeBus()


def notify(*topics: str, conversation_id: str | None = None) -> None:
    """Announce a change for the calling user. A no-op outside a request."""
    user = current_user_or_none()
    if user is None or not topics:
        return

    message: dict = {"topics": sorted(set(topics))}
    if conversation_id:
        message["conversation_id"] = conversation_id
    source = _client_id.get()
    if source:
        message["source"] = source
    bus.publish(user.id, message)


def notify_owners(*topics: str) -> None:
    """Announce something about the whole app, whoever caused it, to its owner."""
    for user_id in bus.subscribed_users():
        user = get_user(user_id)
        if user is not None and user.is_owner:
            bus.publish(user_id, {"topics": sorted(set(topics))})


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
        token = _client_id.set(client)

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
            _client_id.reset(token)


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
            except asyncio.TimeoutError:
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
