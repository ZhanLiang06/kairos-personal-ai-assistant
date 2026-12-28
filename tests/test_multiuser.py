"""
Two users through the real app: nothing one of them stores reaches the other.

These run `src.api.main` itself, middleware included, with every byte of data
under a temporary folder. The agent, the title generator and the image
reader are replaced with stand-ins, because the point is where data lands,
not what Gemini says, and real calls would be slow, paid and different on
every run.
"""

from __future__ import annotations

import base64
import io
import json
import sqlite3
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from src.auth.context import current_user
from src.auth.terms import TERMS_VERSION
from src.auth.users import get_user_by_email, invite
from src.userspace import UserScope
from tests.test_auth import AUD, TEAM, cf, make_token, signing_key  # noqa: F401

ALICE = "alice@example.com"
BOB = "bob@example.com"


@pytest.fixture
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("KAIROS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("KAIROS_OWNER_EMAIL", ALICE)
    monkeypatch.setenv("CF_ACCESS_TEAM_DOMAIN", TEAM)
    monkeypatch.setenv("CF_ACCESS_AUD", AUD)
    monkeypatch.delenv("KAIROS_DEV_USER_EMAIL", raising=False)
    invite(BOB)
    return tmp_path


@pytest.fixture
def client(data_dir: Path, signing_key, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    from src.api import main
    from src.conversations import chat

    def fake_agent(message, history=None, runtime_context=None, images=None, conversation_id=None):
        # Reads the current user from inside the stream, which Starlette runs
        # on worker threads: proves the user travels with the request.
        time.sleep(0.05)
        email = current_user().email
        yield {"event": "status", "data": {"code": "run_started", "message": "Started", "run_id": "r1"}}
        time.sleep(0.05)
        yield {"event": "final", "data": {"reply": f"{email} said: {message}", "run_id": "r1"}}

    monkeypatch.setattr(chat, "stream_agent_events", fake_agent)
    monkeypatch.setattr(chat, "generate_conversation_title", lambda text: f"Title by {current_user().email}")
    monkeypatch.setattr(chat, "describe_attachments", lambda attachments: attachments)

    test_client = TestClient(main.app, base_url="https://kairos-api.zhanliang.dev")
    for email in (ALICE, BOB):
        headers = login(signing_key, email)
        assert test_client.post("/api/me/terms", json={"version": TERMS_VERSION}, headers=headers).status_code == 200
    return test_client


def login(key, email: str) -> dict[str, str]:
    return cf(make_token(key, email=email))


def png_data_url() -> str:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


def chat(client: TestClient, headers: dict[str, str], message: str, images=None) -> dict:
    """Send one chat message and collect what the stream reported."""
    response = client.post(
        "/chat/stream",
        json={"message": message, "images": images or []},
        headers=headers,
    )
    assert response.status_code == 200

    result: dict = {"attachments": []}
    for block in response.text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        data = json.loads(lines["data"])
        if data.get("code") == "conversation_ready":
            result["conversation_id"] = data["conversation_id"]
            result["attachments"] = data["attachments"]
        if lines["event"] == "final":
            result["reply"] = data["reply"]
    return result


def scope_of(email: str) -> UserScope:
    user = get_user_by_email(email)
    assert user is not None
    return UserScope(user.id)


def test_each_user_sees_only_their_own_data(client, signing_key):
    alice, bob = login(signing_key, ALICE), login(signing_key, BOB)

    sent = chat(client, alice, "my secret receipt", images=[{"data_url": png_data_url(), "name": "r.png"}])
    conversation_id = sent["conversation_id"]
    attachment_id = sent["attachments"][0]["id"]
    assert client.post("/api/finance/categories", json={"name": "Alice only"}, headers=alice).status_code == 201

    # Alice still sees all of it.
    assert [c["id"] for c in client.get("/conversations", headers=alice).json()] == [conversation_id]
    assert client.get(f"/api/attachments/{attachment_id}", headers=alice).status_code == 200

    # Bob sees none of it, even holding the exact ids.
    assert client.get("/conversations", headers=bob).json() == []
    assert client.get(f"/conversations/{conversation_id}", headers=bob).status_code == 404
    assert client.get(f"/api/attachments/{attachment_id}", headers=bob).status_code == 404
    assert client.delete(f"/conversations/{conversation_id}", headers=bob).status_code == 404
    bob_categories = [c["name"] for c in client.get("/api/finance/categories", headers=bob).json()]
    assert "Alice only" not in bob_categories

    # And Bob's failed delete left Alice's thread alone.
    assert client.get(f"/conversations/{conversation_id}", headers=alice).status_code == 200


def test_files_land_in_the_owners_folder(client, signing_key):
    chat(client, login(signing_key, BOB), "hello", images=[{"data_url": png_data_url(), "name": "a.png"}])

    bob = scope_of(BOB)
    assert len(list(bob.attachments_dir.glob("*"))) == 1
    assert bob.event_log.exists()

    alice = scope_of(ALICE)
    assert not alice.attachments_dir.exists() or not any(alice.attachments_dir.iterdir())
    assert not alice.event_log.exists()


def test_title_thread_writes_as_the_right_user(client, signing_key):
    conversation_id = chat(client, login(signing_key, BOB), "hello")["conversation_id"]

    thread = client.get(f"/conversations/{conversation_id}", headers=login(signing_key, BOB)).json()
    assert thread["conversation"]["title"] == f"Title by {BOB}"


def test_simultaneous_chats_stay_apart(client, signing_key):
    results: dict[str, dict] = {}

    def run(email: str) -> None:
        results[email] = chat(client, login(signing_key, email), f"message from {email}")

    threads = [threading.Thread(target=run, args=(email,)) for email in (ALICE, BOB) * 3]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    for email in (ALICE, BOB):
        assert results[email]["reply"] == f"{email} said: message from {email}"

        with sqlite3.connect(scope_of(email).conversations_db) as connection:
            messages = {
                row[0]
                for row in connection.execute(
                    "SELECT content FROM conversation_events WHERE event_type = 'user_message'"
                )
            }
        assert messages == {f"message from {email}"}


def test_refused_request_creates_nothing(data_dir):
    from src.api import main

    client = TestClient(main.app, base_url="https://kairos-api.zhanliang.dev")
    assert client.get("/conversations").status_code == 401
    assert client.get("/api/finance/categories").status_code == 401

    assert not (data_dir / "users").exists()
    assert not (data_dir / "finance.sqlite3").exists()
    assert not (data_dir / "conversations.sqlite3").exists()


def test_terms_gate_the_whole_app(data_dir, signing_key):
    from src.api import main

    client = TestClient(main.app, base_url="https://kairos-api.zhanliang.dev")
    headers = login(signing_key, BOB)

    response = client.get("/conversations", headers=headers)
    assert response.status_code == 403
    assert response.json()["detail"] == "terms_not_accepted"


def test_square_brackets_do_not_break_a_thread(client, signing_key):
    """History was once printed as Rich markup, so "[/b]" ended every later run."""
    alice = login(signing_key, ALICE)
    text = "why does [/b] or [/home/me] break"
    first = chat(client, alice, text)

    second = client.post(
        "/chat/stream",
        json={"message": "still there?", "conversation_id": first["conversation_id"]},
        headers=alice,
    )

    assert first["reply"].endswith(text)
    assert "still there?" in second.text and "event: error" not in second.text


def test_chats_stay_out_of_the_shared_log(client, signing_key, caplog, capfd):
    caplog.set_level("DEBUG", logger="src")
    alice = login(signing_key, ALICE)
    first = chat(client, alice, "my secret salary")
    client.post(
        "/chat/stream",
        json={"message": "and my secret rent", "conversation_id": first["conversation_id"]},
        headers=alice,
    )

    printed = capfd.readouterr()
    assert first["conversation_id"] in caplog.text
    assert "secret" not in caplog.text + printed.out + printed.err
