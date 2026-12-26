"""
Token tracking: what gets recorded, what it adds up to, and who may see it.

The model is a stand-in that reports token counts the way Gemini's
LangChain wrapper does. Everything around it (callbacks, the agent loop,
the database, the API) is the real thing.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from src.api import live
from src.auth.context import acting_as
from src.auth.users import create_user
from src.usage import recorder, store
from src.usage.pricing import cost_nanos
from src.usage.recorder import UsageRecorder, running_calls, usage_context
from src.usage.store import ModelCall, record
from tests.test_auth import signing_key  # noqa: F401
from tests.test_multiuser import ALICE, BOB, client, data_dir, login  # noqa: F401

MODEL = "gemini-3.5-flash-lite"


def reply(text: str = "hi") -> AIMessage:
    return AIMessage(
        content=text,
        usage_metadata={
            "input_tokens": 1_000,
            "output_tokens": 200,
            "total_tokens": 1_200,
            "input_token_details": {"cache_read": 400},
            "output_token_details": {"reasoning": 50},
        },
    )


def fake_model(feature: str = "chat", messages=None) -> GenericFakeChatModel:
    return GenericFakeChatModel(
        messages=iter(messages or [reply()]), callbacks=[UsageRecorder(feature, MODEL)]
    )


@pytest.fixture
def announced(monkeypatch):
    sent: list[tuple[str, ...]] = []
    monkeypatch.setattr(live, "notify_owners", lambda *topics: sent.append(topics))
    return sent


def test_cost_charges_cached_input_at_its_own_rate():
    # 600 fresh at $0.30, 400 cached at $0.03, 200 out at $2.50, per million.
    assert cost_nanos(MODEL, 1_000, 400, 200) == 600 * 300 + 400 * 30 + 200 * 2_500
    assert cost_nanos("gemma-4-31b-it", 1_000, 0, 200) == 0  # free, not unknown
    assert cost_nanos("some-other-model", 1_000, 0, 200) is None


def test_a_call_is_recorded_for_the_current_user(signed_in_user, announced):
    with usage_context("thread-1"):
        fake_model("title").invoke("name this")

    (call,) = store.recent_calls("today")
    assert call["user_id"] == signed_in_user.id
    assert (call["feature"], call["model"], call["status"]) == ("title", MODEL, "ok")
    assert (call["input_tokens"], call["cached_tokens"]) == (1_000, 400)
    assert (call["output_tokens"], call["thinking_tokens"]) == (200, 50)
    assert call["cost_nanos"] == cost_nanos(MODEL, 1_000, 400, 200)
    assert "conversation_id" not in call
    assert running_calls() == []
    assert announced == [("usage",), ("usage",)]  # started, finished


def test_a_failed_call_is_recorded_without_its_message(signed_in_user, announced):
    class Broken(GenericFakeChatModel):
        def _generate(self, *args, **kwargs):
            raise ValueError("secret prompt text")

    with pytest.raises(ValueError):
        Broken(messages=iter([]), callbacks=[UsageRecorder("chat", MODEL)]).invoke("x")

    (call,) = store.recent_calls("today")
    assert (call["status"], call["error"], call["cost_nanos"]) == ("error", "ValueError", None)
    totals = store.summary("today")["totals"]
    assert (totals["errors"], totals["unpriced_calls"]) == (1, 0)


def test_a_recording_problem_never_reaches_the_caller(signed_in_user, announced, monkeypatch):
    def broken(call):
        raise OSError("disk full")

    monkeypatch.setattr(recorder, "record", broken)
    assert fake_model().invoke("x").content == "hi"
    assert announced == [("usage",), ("usage",)]  # dashboards still learn it ended


def test_a_call_shows_as_running_until_it_ends(signed_in_user, announced):
    seen = []

    class Watching(GenericFakeChatModel):
        def _generate(self, *args, **kwargs):
            seen.extend(running_calls())
            return super()._generate(*args, **kwargs)

    Watching(messages=iter([reply()]), callbacks=[UsageRecorder("image", MODEL)]).invoke("x")
    assert [(call["user_id"], call["feature"]) for call in seen] == [(signed_in_user.id, "image")]


def test_the_agents_calls_carry_the_thread_and_the_run(signed_in_user, announced, monkeypatch):
    from src.llm import langchain_agent

    monkeypatch.setattr(langchain_agent, "tools_for", lambda capabilities: [])
    monkeypatch.setattr(
        langchain_agent,
        "ChatGoogleGenerativeAI",
        lambda model, temperature, callbacks: GenericFakeChatModel(messages=iter([reply()]), callbacks=callbacks),
    )
    events = list(langchain_agent.stream_agent_events("hello", conversation_id="thread-9"))

    with store._db() as connection:
        (row,) = connection.execute("SELECT * FROM model_calls").fetchall()
    assert row["conversation_id"] == "thread-9"
    assert row["run_id"] == events[0]["data"]["run_id"]
    assert row["user_id"] == signed_in_user.id


@pytest.mark.parametrize(
    ("module", "builder", "feature"),
    [
        ("src.llm.conversation_title", "build_title_model", "title"),
        ("src.llm.image_digest", "build_digest_model", "image"),
        ("src.llm.finance_report", "build_report_model", "finance"),
    ],
)
def test_every_model_kairos_builds_has_a_recorder(monkeypatch, module, builder, feature):
    import importlib

    monkeypatch.setenv("GOOGLE_API_KEY", "test")
    build = getattr(importlib.import_module(module), builder)
    build.cache_clear()
    try:
        built = build()
    finally:
        build.cache_clear()
    model = built if hasattr(built, "callbacks") else built.first
    model = getattr(model, "bound", model)
    assert [callback.feature for callback in model.callbacks] == [feature]


def call(user_id: str, feature: str = "chat", **fields) -> ModelCall:
    values = {"input_tokens": 10, "output_tokens": 5, "cost_nanos": 100, **fields}
    return ModelCall(user_id=user_id, feature=feature, model=MODEL, status="ok", duration_ms=100, **values)


def test_days_are_malaysian_days(signed_in_user):
    record(call(signed_in_user.id), at=datetime(2026, 12, 25, 15, 59, tzinfo=UTC))  # 23:59 on the 25th
    record(call(signed_in_user.id), at=datetime(2026, 12, 25, 16, 0, tzinfo=UTC))  # 00:00 on the 26th

    today = store.summary("today", today=date(2026, 12, 26))
    assert today["totals"]["calls"] == 1
    assert len(today["buckets"]) == 24
    assert today["buckets"][0]["features"]["chat"]["tokens"] == 15

    week = store.summary("7d", today=date(2026, 12, 26))
    assert [len(bucket["features"]) for bucket in week["buckets"]] == [0, 0, 0, 0, 0, 1, 1]


def test_filters_and_groups(signed_in_user):
    other = create_user("other@example.com", "member")
    record(call(signed_in_user.id))
    record(call(other.id, input_tokens=100))
    record(call(other.id, "title", cost_nanos=None))

    everyone = store.summary("today")
    assert [(row["key"], row["calls"]) for row in everyone["by_user"]] == [(other.id, 2), (signed_in_user.id, 1)]
    assert everyone["totals"]["unpriced_calls"] == 1

    filtered = store.summary("today", user_id=other.id, feature="title")
    assert filtered["totals"]["calls"] == 1
    assert len(store.recent_calls("today", user_id=other.id)) == 2


def test_only_the_owner_can_read_usage(client, signing_key):  # noqa: F811
    assert client.get("/api/usage", headers=login(signing_key, BOB)).status_code == 403
    assert client.get("/api/usage").status_code == 401

    body = client.get("/api/usage?range=30d", headers=login(signing_key, ALICE)).json()
    assert len(body["buckets"]) == 30
    assert {account["email"] for account in body["users"]} == {ALICE, BOB}
    assert client.get("/api/usage?range=99y", headers=login(signing_key, ALICE)).status_code == 422


def test_more_calls_says_whether_there_are_more(client, signing_key):  # noqa: F811
    from src.auth.users import get_user_by_email

    for _ in range(3):
        record(call(get_user_by_email(BOB).id))
    owner = login(signing_key, ALICE)
    assert client.get("/api/usage?limit=2", headers=owner).json()["more_calls"] is True
    assert client.get("/api/usage?limit=3", headers=owner).json()["more_calls"] is False


def test_a_members_call_is_announced_to_the_owner_alone(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("KAIROS_DATA_DIR", str(tmp_path))
    owner, member = create_user(ALICE, "owner"), create_user(BOB, "member")
    sent = []
    monkeypatch.setattr(live.bus, "subscribed_users", lambda: [owner.id, member.id])
    monkeypatch.setattr(live.bus, "publish", lambda user_id, message: sent.append((user_id, message)))

    with acting_as(member):
        fake_model().invoke("x")
    assert sent == [(owner.id, {"topics": ["usage"]})] * 2
