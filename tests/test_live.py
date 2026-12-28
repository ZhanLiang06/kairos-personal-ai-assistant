"""
Tests for the live-update change stream (src/live.py).

The middleware is mounted on a tiny app with stub routes, so these tests
check what gets announced without touching any real database.
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from src import live
from src.api.live import ChangeNotifyMiddleware
from src.auth.context import acting_as
from src.auth.users import User


def _user(user_id: str = "u1") -> User:
    return User(
        id=user_id,
        email=f"{user_id}@example.com",
        display_name=user_id,
        role="member",
        created_at="2026-12-20T00:00:00",
        disabled_at=None,
        terms_version=None,
        terms_accepted_at=None,
    )


class _ActAs:
    """Stands in for the auth middleware: every request is `_user()`."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        with acting_as(_user()):
            await self.app(scope, receive, send)


@pytest.fixture
def announced(monkeypatch):
    sent: list[tuple[str, dict]] = []
    monkeypatch.setattr(live.bus, "publish", lambda user_id, message: sent.append((user_id, message)))

    app = FastAPI()

    @app.get("/api/finance/transactions")
    def read():
        return []

    @app.post("/api/finance/transactions", status_code=201)
    def write():
        return {"ok": True}

    @app.post("/api/finance/explain")
    def explain():
        return {"commentary": ""}

    @app.patch("/conversations/{conversation_id}/title")
    def rename(conversation_id: str):
        return {"id": conversation_id}

    @app.delete("/api/finance/transactions/{code}")
    def missing(code: str):
        raise HTTPException(status_code=404, detail="nope")

    app.add_middleware(ChangeNotifyMiddleware)
    app.add_middleware(_ActAs)

    with TestClient(app) as client:
        yield client, sent


def test_a_write_is_announced_with_its_topic_and_source(announced):
    client, sent = announced
    client.post("/api/finance/transactions", headers={"X-Kairos-Client": "tab-a"})

    assert sent == [("u1", {"topics": ["finance"], "source": "tab-a"})]


def test_reads_failures_and_explain_are_not_announced(announced):
    client, sent = announced
    client.get("/api/finance/transactions")
    client.post("/api/finance/explain")
    client.delete("/api/finance/transactions/T-1")

    assert sent == []


def test_a_thread_change_names_the_thread(announced):
    client, sent = announced
    client.patch("/conversations/abc/title")

    assert sent == [("u1", {"topics": ["conversations"], "conversation_id": "abc"})]


def test_the_bus_reaches_only_that_users_streams():
    async def scenario():
        bus = live.ChangeBus()
        mine = bus.subscribe("u1")
        theirs = bus.subscribe("u2")

        bus.publish("u1", {"topics": ["finance"]})
        await asyncio.sleep(0)

        assert mine.get_nowait() == {"topics": ["finance"]}
        assert theirs.empty()

        bus.unsubscribe("u1", mine)
        assert bus.subscriber_count("u1") == 0

    asyncio.run(scenario())


def test_notify_outside_a_request_does_nothing(monkeypatch):
    sent = []
    monkeypatch.setattr(live.bus, "publish", lambda *args: sent.append(args))
    live.notify("finance")
    assert sent == []
