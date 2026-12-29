"""
Chat runs that outlive the connection that started them.

A phone drops its connection whenever the screen locks or the signal dips. A
run tied to that connection would stop half way, perhaps after recording a
purchase but before saying so. So each run works in a thread of its own, and
the connection only listens to it. A run ends when it is finished, or when
its user stops it.

The running ones are listed in this process's memory, which fits how Kairos
runs: one uvicorn process.
"""

import threading
from collections.abc import Iterator
from contextvars import copy_context
from queue import Queue
from typing import Any

from src.auth.context import current_user
from src.live import client_id

END = None  # Put in a run's queue after its last event.


class Run:
    def __init__(self) -> None:
        self.events: Queue[dict[str, Any] | None] = Queue()
        self.stopped = threading.Event()


# By user as well as conversation, so nobody can reach another user's run.
_running: dict[tuple[str, str], Run] = {}


def start_run(conversation_id: str, events: Iterator[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    """Work through `events` in the background, and return them as they happen."""
    key = (current_user().id, conversation_id)
    run = Run()
    _running[key] = run

    # copy_context() carries this request's user into the thread. A daemon
    # thread, so that a run cannot keep the server from shutting down.
    threading.Thread(
        target=copy_context().run,
        args=(_work, key, run, events),
        name="chat-run",
        daemon=True,
    ).start()

    return iter(run.events.get, END)


def is_running(conversation_id: str) -> bool:
    return (current_user().id, conversation_id) in _running


def stop_run(conversation_id: str) -> None:
    """Stop the calling user's run, if there is one, before its next step."""
    run = _running.pop((current_user().id, conversation_id), None)
    if run is not None:
        run.stopped.set()


def _work(key: tuple[str, str], run: Run, events: Iterator[dict[str, Any]]) -> None:
    # The tab that sent the message may have moved on by the time the run ends,
    # so it is told about the changes too, like every other tab.
    client_id.set(None)

    try:
        for event in events:
            if run.stopped.is_set():
                break
            run.events.put(event)
    finally:
        # A stopped run may already have been followed by a new one.
        if _running.get(key) is run:
            del _running[key]
        run.events.put(END)
