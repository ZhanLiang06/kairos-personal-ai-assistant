"""
A browser that loses its connection must not lose the reply.

These run the real app on a real port, because only a real socket can hang up
half way through a reply the way a phone does.
"""

import http.client
import json
import threading
import time
from uuid import uuid4

import pytest
import uvicorn

from src.conversations import chat
from src.live import bus
from tests.test_multiuser import ALICE, BOB, client, data_dir, login, signing_key  # noqa: F401


@pytest.fixture
def port(client):  # noqa: F811
    from src.api.main import app

    server = uvicorn.Server(uvicorn.Config(app, port=0, lifespan="off", log_level="warning"))
    thread = threading.Thread(target=server.run)
    thread.start()
    wait_until(lambda: server.started)
    yield server.servers[0].sockets[0].getsockname()[1]
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def paused_agent(monkeypatch):
    """An agent that starts, waits to be let go, then replies."""
    let_go = threading.Event()

    def agent(message, **kwargs):
        yield {"event": "status", "data": {"code": "agent_started", "run_id": "r1"}}
        let_go.wait(timeout=10)
        yield {"event": "status", "data": {"code": "agent_finished", "run_id": "r1"}}
        yield {"event": "final", "data": {"reply": f"Recorded: {message}", "run_id": "r1"}}

    monkeypatch.setattr(chat, "stream_agent_events", agent)
    return let_go


def wait_until(condition, seconds=5):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "Waited too long."
        time.sleep(0.02)


def send_and_hang_up(port, headers, conversation_id):
    """Send a message, read until the agent has started, then drop the line."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    body = json.dumps({"message": "lunch 12", "new_conversation_id": conversation_id})
    connection.request("POST", "/chat/stream", body, {**headers, "Content-Type": "application/json"})
    response = connection.getresponse()
    while b"agent_started" not in response.readline():
        pass
    response.close()
    connection.close()
    # Long enough for the server to notice.
    time.sleep(0.5)


def thread_of(client, headers, conversation_id):  # noqa: F811
    detail = client.get(f"/conversations/{conversation_id}", headers=headers).json()
    return detail["running"], [event["content"] for event in detail["events"]]


def test_a_dropped_connection_does_not_lose_the_reply(client, signing_key, port, paused_agent):  # noqa: F811
    alice, conversation_id = login(signing_key, ALICE), str(uuid4())

    send_and_hang_up(port, alice, conversation_id)
    assert thread_of(client, alice, conversation_id) == (True, ["lunch 12"])

    paused_agent.set()
    wait_until(lambda: not thread_of(client, alice, conversation_id)[0])
    assert thread_of(client, alice, conversation_id) == (False, ["lunch 12", "Recorded: lunch 12"])


def test_the_tab_that_sent_the_message_hears_that_it_finished(client, signing_key, paused_agent, monkeypatch):  # noqa: F811
    heard = []
    monkeypatch.setattr(bus, "publish", lambda user_id, message: heard.append(message))
    paused_agent.set()

    headers = {**login(signing_key, ALICE), "X-Kairos-Client": "this-tab"}
    client.post("/chat/stream", json={"message": "lunch 12"}, headers=headers)

    # The tab may be on the finance page by now, and it skips its own changes.
    assert any("finance" in message["topics"] for message in heard)
    assert all("source" not in message for message in heard)


def test_only_the_sender_can_stop_a_run(client, signing_key, port, paused_agent):  # noqa: F811
    alice, conversation_id = login(signing_key, ALICE), str(uuid4())
    send_and_hang_up(port, alice, conversation_id)

    client.post(f"/conversations/{conversation_id}/stop", headers=login(signing_key, BOB))
    assert thread_of(client, alice, conversation_id)[0]

    assert client.post(f"/conversations/{conversation_id}/stop", headers=alice).status_code == 204
    paused_agent.set()
    time.sleep(0.5)
    assert thread_of(client, alice, conversation_id) == (False, ["lunch 12"])
