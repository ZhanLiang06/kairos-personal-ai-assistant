"""
Tests for the scheduled finance report emails.

Every test runs on throwaway ledgers under `tmp_path`, with the mail server
and the narration model replaced, so nothing is sent and nothing is called.
"""

from __future__ import annotations

import smtplib
from datetime import date, datetime
from decimal import Decimal
from email import message_from_bytes
from pathlib import Path

import pytest

from src.db.finance_sqlite import (
    SCHEMA_VERSION,
    finance_db,
    get_schema_version,
    init_finance_db,
    migrate_finance_db,
)
from src.finance import report_store, summary
from src.finance.reports import (
    build_report,
    is_due,
    last_completed_month,
    last_completed_week,
)
from src.finance.service import add_category, record_transaction, set_budget, set_goal
from src.notify import mailer
from src.notify.render import build_message, render, subject_for
from src.notify.skins import MODES, SKINS, TOKENS, get_skin

SMTP_ENV = {
    "KAIROS_SMTP_HOST": "smtp.example.test",
    "KAIROS_SMTP_PORT": "587",
    "KAIROS_SMTP_USER": "user",
    "KAIROS_SMTP_PASSWORD": "secret",
    "KAIROS_MAIL_FROM": "reports@example.test",
}


# --- Fixtures -------------------------------------------------------


def seed(db: Path, emoji_name: str = "Food <b>&") -> Path:
    """July 2026 and the week of 20-26 July, with known amounts."""
    with finance_db(db) as connection:
        connection.execute("INSERT OR IGNORE INTO accounts (name) VALUES ('Cash')")
    add_category(emoji_name, emoji="🍜", db_path=db)
    add_category("Transport", emoji="🚌", db_path=db)
    entries = [
        ("2026-06-10T12:00:00", "40.00", emoji_name),  # previous month
        ("2026-07-14T12:00:00", "10.00", emoji_name),  # previous week
        ("2026-07-20T09:00:00", "25.50", emoji_name),
        ("2026-07-22T18:00:00", "4.50", "Transport"),
        ("2026-07-26T23:59:00", "20.00", emoji_name),  # last minute of the week
        ("2026-07-27T00:00:00", "99.00", emoji_name),  # next week
    ]
    for occurred_at, amount, category in entries:
        record_transaction(
            amount=amount,
            category=category,
            account="Cash",
            occurred_at=datetime.fromisoformat(occurred_at),
            db_path=db,
        )
    return db


@pytest.fixture
def ledger(empty_db: Path) -> Path:
    return seed(empty_db)


@pytest.fixture(autouse=True)
def no_model(monkeypatch: pytest.MonkeyPatch):
    """The AI text never reaches the model: it returns fixed lines."""
    import src.llm.finance_report as finance_report

    monkeypatch.setattr(
        finance_report,
        "analyze_period",
        lambda facts: ("Spending was steady.", ("Food led the week.",), True),
        raising=True,
    )


@pytest.fixture
def smtp_env(monkeypatch: pytest.MonkeyPatch):
    for key, value in SMTP_ENV.items():
        monkeypatch.setenv(key, value)


class FakeSMTP:
    """Records what a real SMTP session would have been asked to do."""

    sessions: list["FakeSMTP"] = []
    offers_starttls = True

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port = host, port
        self.calls: list[str] = []
        self.sent = []
        FakeSMTP.sessions.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def ehlo(self):
        self.calls.append("ehlo")

    def has_extn(self, name):
        return FakeSMTP.offers_starttls

    def starttls(self, context=None):
        self.calls.append("starttls")

    def login(self, user, password):
        self.calls.append(f"login:{user}")

    def send_message(self, message):
        self.calls.append("send")
        self.sent.append(message)


@pytest.fixture
def fake_smtp(monkeypatch: pytest.MonkeyPatch):
    FakeSMTP.sessions = []
    FakeSMTP.offers_starttls = True
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    return FakeSMTP


# --- Periods --------------------------------------------------------


@pytest.mark.parametrize(
    "today, expected",
    [
        (date(2026, 7, 27), (date(2026, 7, 20), date(2026, 7, 26))),  # Monday
        (date(2026, 8, 2), (date(2026, 7, 20), date(2026, 7, 26))),  # Sunday: its own week is unfinished
        (date(2026, 1, 1), (date(2025, 12, 22), date(2025, 12, 28))),
    ],
)
def test_last_completed_week(today, expected):
    assert last_completed_week(today) == expected


@pytest.mark.parametrize(
    "today, expected",
    [
        (date(2026, 8, 1), (date(2026, 7, 1), date(2026, 7, 31))),
        (date(2026, 8, 31), (date(2026, 7, 1), date(2026, 7, 31))),
        (date(2027, 1, 1), (date(2026, 12, 1), date(2026, 12, 31))),
        (date(2026, 3, 1), (date(2026, 2, 1), date(2026, 2, 28))),
    ],
)
def test_last_completed_month(today, expected):
    assert last_completed_month(today) == expected


def test_catch_up_window_edges():
    end = date(2026, 7, 26)
    assert not is_due("weekly", end, end)
    assert is_due("weekly", end, date(2026, 7, 27))
    assert is_due("weekly", end, date(2026, 7, 29))
    assert not is_due("weekly", end, date(2026, 7, 30))

    month_end = date(2026, 7, 31)
    assert is_due("monthly", month_end, date(2026, 8, 1))
    assert is_due("monthly", month_end, date(2026, 8, 5))
    assert not is_due("monthly", month_end, date(2026, 8, 6))


# --- Storage --------------------------------------------------------


def test_new_ledger_has_reports_on_by_default(empty_db: Path):
    settings = report_store.get_settings(empty_db)
    assert settings.weekly_enabled and settings.monthly_enabled and settings.email_enabled
    assert (settings.skin, settings.mode) == ("telemetry", "dark")


def test_v2_ledger_migrates_to_v3_with_reports_on_and_data_intact(tmp_path: Path):
    db = tmp_path / "finance.sqlite3"
    init_finance_db(db)
    seed(db)
    with finance_db(db) as connection:
        connection.execute("DROP TABLE report_deliveries")
        connection.execute("DROP TABLE report_settings")
        connection.execute("PRAGMA user_version = 2")
        before = connection.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]

    assert migrate_finance_db(db) == SCHEMA_VERSION == 3
    assert get_schema_version(db) == 3
    with finance_db(db) as connection:
        assert connection.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == before
    assert report_store.get_settings(db).email_enabled


def test_update_settings_changes_only_given_fields(empty_db: Path):
    report_store.update_settings(empty_db, weekly_enabled=False, skin="pink")
    settings = report_store.get_settings(empty_db)
    assert not settings.weekly_enabled
    assert settings.monthly_enabled
    assert settings.skin == "pink"
    with pytest.raises(ValueError):
        report_store.update_settings(empty_db, skin="neon")


def test_delivery_log_upserts_and_counts_attempts(empty_db: Path):
    start, end = date(2026, 7, 20), date(2026, 7, 26)
    failed = report_store.record_delivery("weekly", start, end, "email", "boom", db_path=empty_db)
    assert failed.status == "failed" and failed.attempts == 1
    sent = report_store.record_delivery("weekly", start, end, "email", None, db_path=empty_db)
    assert sent.status == "sent" and sent.attempts == 2 and sent.error is None
    assert report_store.latest_deliveries(empty_db)["weekly"].status == "sent"


# --- Building the report --------------------------------------------


def test_weekly_report_figures_match_the_summary(ledger: Path):
    start, end = date(2026, 7, 20), date(2026, 7, 26)
    report = build_report("weekly", start, end, db_path=ledger)
    period = summary.summarize(start, end, db_path=ledger)

    assert report.total_expense_minor == period.total_expense_minor == 5000
    assert report.transaction_count == 3
    assert report.previous_expense_minor == 1000
    assert report.expense_change_percent == Decimal("400.0")
    assert [line.expense_minor for line in report.top_categories] == [4550, 450]
    assert report.top_categories[0].share_percent == Decimal("91.0")
    assert len(report.daily) == 7
    assert report.summary == "Spending was steady."
    assert report.analysis == ("Food led the week.",)
    assert report.budgets == () and report.goal is None
    # The ledger starts in June, so the average covers the 6 weeks before 20 July.
    assert report.average_weeks == 6
    # 40.00 + 10.00 over 6 weeks = 8.33
    assert report.average_week_expense_minor == 833
    assert report.average_change_percent == Decimal("500.2")


def test_monthly_report_has_budgets_and_goal(ledger: Path):
    set_budget("2026-07", "Transport", "4.00", db_path=ledger)
    set_goal("2026-07", target_savings="100", db_path=ledger)
    report = build_report("monthly", date(2026, 7, 1), date(2026, 7, 31), db_path=ledger)

    assert report.total_expense_minor == 15900
    assert report.previous_expense_minor == 4000
    (budget,) = report.budgets
    assert budget.over and budget.percent_used == Decimal("112.5")
    assert report.goal is not None and report.goal.actual_savings_minor == -15900


def test_failed_ai_leaves_its_text_out(ledger: Path, monkeypatch: pytest.MonkeyPatch):
    import src.llm.finance_report as finance_report

    monkeypatch.setattr(finance_report, "analyze_period", lambda facts: ("", (), False))
    report = build_report("weekly", date(2026, 7, 20), date(2026, 7, 26), db_path=ledger)
    assert report.summary == "" and report.analysis == () and report.narrated is False


def test_monthly_report_has_no_average_week(ledger: Path):
    report = build_report("monthly", date(2026, 7, 1), date(2026, 7, 31), db_path=ledger)
    assert report.average_week_expense_minor is None and report.average_change_percent is None


def test_facts_carry_figures_comparisons_and_transactions(ledger: Path):
    from src.finance.reports import report_facts

    report = build_report("weekly", date(2026, 7, 20), date(2026, 7, 26), db_path=ledger, narrate=False)
    facts = report_facts(report, ledger)
    assert "Total expense: MYR 50.00" in facts
    assert "Change vs last week: +400.0%" in facts
    assert "Average weekly expense over the previous 6 weeks: MYR 8.33" in facts
    assert "2026-07-22 Wed: MYR 4.50" in facts
    assert "Transport: MYR 4.50" in facts
    assert "2026-07-27" not in facts  # next week's transaction stays out


# --- The AI's calculator and number check ---------------------------


def test_calculator_tools_are_exact():
    from src.llm.finance_report import (
        calc_average,
        calc_difference,
        calc_percent_change,
        calc_ratio,
        calc_share,
        calc_sum,
    )

    assert calc_sum.invoke({"numbers": ["MYR 1,318.69", "0.31"]}) == "1,319.00"
    assert calc_sum.invoke({"numbers": ["0.1", "0.2"]}) == "0.30"
    assert calc_difference.invoke({"a": "50.00", "b": "10.00"}) == "40.00"
    assert calc_percent_change.invoke({"old": "10.00", "new": "50.00"}) == "+400.0%"
    assert calc_percent_change.invoke({"old": "0", "new": "5"}).startswith("undefined")
    assert calc_share.invoke({"part": "45.50", "whole": "50.00"}) == "91.0%"
    assert calc_average.invoke({"numbers": ["1", "2", "4"]}) == "2.33"
    assert calc_ratio.invoke({"a": "25.50", "b": "4.50"}) == "5.7x"


def test_number_check_rejects_numbers_it_was_not_given():
    from src.llm.finance_report import _numbers_in, verify_numbers

    allowed = _numbers_in("Total expense: MYR 1,318.69 over 55 transactions")
    assert verify_numbers("You spent MYR 1,318.69 across 55 transactions.", allowed)
    assert verify_numbers("Food led the month.", allowed)
    assert not verify_numbers("That is about MYR 1,300 a month.", allowed)
    assert not verify_numbers("Spending rose 24%.", allowed)


class FakeAIMessage:
    def __init__(self, content="", tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls or []


class ScriptedModel:
    """Asks for one calculation, then answers using it, plus one made-up number."""

    def __init__(self):
        self.seen = []

    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        self.seen.append(messages)
        if len(self.seen) == 1:
            return FakeAIMessage(tool_calls=[{"name": "calc_ratio", "args": {"a": "45.50", "b": "4.50"}, "id": "c1"}])
        import json

        return FakeAIMessage(
            json.dumps(
                {
                    "summary": "You spent MYR 50.00, up 400.0% on last week.",
                    "analysis": [
                        "Food was 10.1x Transport.",
                        "Food made up roughly 90% of spending.",
                        "Transport was a single small purchase.",
                    ],
                }
            )
        )


def test_analysis_keeps_tool_results_and_drops_its_own_arithmetic(monkeypatch: pytest.MonkeyPatch):
    import importlib

    import src.llm.finance_report as finance_report

    real = importlib.reload(finance_report)  # undo the autouse stub for this test
    model = ScriptedModel()
    monkeypatch.setattr(real, "build_report_model", lambda: model)
    monkeypatch.setattr(real, "message_text", lambda message: message.content)

    summary, analysis, ok = real.analyze_period(
        "Total expense: MYR 50.00\nChange vs last week: +400.0%\nFood: MYR 45.50\nTransport: MYR 4.50"
    )
    assert ok
    assert summary == "You spent MYR 50.00, up 400.0% on last week."
    # 10.1x came from the calculator; "roughly 90%" did not, so it is dropped.
    assert analysis == ("Food was 10.1x Transport.", "Transport was a single small purchase.")
    from langchain_core.messages import ToolMessage

    tool_replies = [m.content for m in model.seen[-1] if isinstance(m, ToolMessage)]
    assert tool_replies == ["10.1x"]


def test_empty_period_is_marked_empty(empty_db: Path):
    report = build_report("weekly", date(2026, 7, 20), date(2026, 7, 26), db_path=empty_db)
    assert report.is_empty
    assert "no spending recorded" in subject_for(report)


# --- Skins and rendering --------------------------------------------


@pytest.mark.parametrize("skin", SKINS)
@pytest.mark.parametrize("mode", MODES)
def test_every_skin_has_a_full_palette_from_base_css(skin, mode):
    palette = get_skin(skin, mode)
    for token in TOKENS:
        assert palette[token].startswith("#"), token


def test_unknown_skin_falls_back_to_telemetry():
    assert get_skin("neon", "sepia").name == "telemetry"


@pytest.mark.parametrize("skin", SKINS)
def test_rendered_email_escapes_names_and_links_its_images(ledger: Path, skin: str, smtp_env):
    report = build_report("monthly", date(2026, 7, 1), date(2026, 7, 31), db_path=ledger)
    rendered = render(report, get_skin(skin, "dark"))

    assert "Food &lt;b&gt;&amp;" in rendered.html
    assert "<b>&" not in rendered.html
    assert set(rendered.images) == {"daily", "pie", "cumulative"}

    message = build_message(rendered, sender="Kairos <reports@example.test>", recipient="me@example.test", pdf=b"%PDF-1.4", pdf_name="r.pdf")
    raw = message.as_bytes()
    assert len(raw) < 1_000_000

    parsed = message_from_bytes(raw)
    html = next(part for part in parsed.walk() if part.get_content_type() == "text/html").get_payload(decode=True).decode()
    cids = {part["Content-ID"].strip("<>") for part in parsed.walk() if part.get_content_type() == "image/png"}
    assert len(cids) == 3
    for cid in cids:
        assert f"cid:{cid}" in html
    assert any(part.get_content_type() == "application/pdf" for part in parsed.walk())
    assert any(part.get_content_type() == "text/plain" for part in parsed.walk())


@pytest.mark.parametrize("skin", SKINS)
def test_pdf_renders_with_summary_categories_and_budget_pages(ledger: Path, skin: str):
    from src.notify.pdf import render_pdf

    set_budget("2026-07", "Transport", "4.00", db_path=ledger)
    report = build_report("monthly", date(2026, 7, 1), date(2026, 7, 31), db_path=ledger)
    pdf = render_pdf(report, get_skin(skin, "light"))

    assert pdf.startswith(b"%PDF")
    assert pdf.count(b"/Type /Page\n") + pdf.count(b"/Type /Page ") >= 3 or pdf.count(b"/Page") >= 3


# --- Sending mail ---------------------------------------------------


def test_email_unavailable_until_every_setting_is_present(monkeypatch: pytest.MonkeyPatch):
    for key in SMTP_ENV:
        monkeypatch.delenv(key, raising=False)
    assert not mailer.email_available()
    for key, value in SMTP_ENV.items():
        monkeypatch.setenv(key, value)
    assert mailer.email_available()
    monkeypatch.setenv("KAIROS_SMTP_PASSWORD", "  ")
    assert mailer.missing_settings() == ["KAIROS_SMTP_PASSWORD"]


def test_port_587_uses_starttls_before_login(smtp_env, fake_smtp):
    from email.message import EmailMessage

    mailer.send(EmailMessage())
    (session,) = fake_smtp.sessions
    assert session.calls.index("starttls") < session.calls.index("login:user") < session.calls.index("send")


def test_refuses_a_server_without_starttls(smtp_env, fake_smtp):
    from email.message import EmailMessage

    fake_smtp.offers_starttls = False
    with pytest.raises(smtplib.SMTPException):
        mailer.send(EmailMessage())
    assert "send" not in fake_smtp.sessions[0].calls


def test_port_465_uses_implicit_tls(smtp_env, fake_smtp, monkeypatch: pytest.MonkeyPatch):
    from email.message import EmailMessage

    monkeypatch.setenv("KAIROS_SMTP_PORT", "465")
    mailer.send(EmailMessage())
    assert "starttls" not in fake_smtp.sessions[0].calls
    assert fake_smtp.sessions[0].port == 465


def test_sender_gets_a_display_name(smtp_env):
    assert mailer.load_settings().sender == "Kairos <reports@example.test>"


@pytest.mark.parametrize(
    ("host", "expected"),
    [("smtp.gmail.com", "abcdefghijklmnop"), ("smtp.example.test", "abcd\u00a0efgh ijkl mnop")],
)
def test_only_a_gmail_app_password_loses_its_spaces(smtp_env, monkeypatch: pytest.MonkeyPatch, host, expected):
    from src.notify import mailer

    monkeypatch.setenv("KAIROS_SMTP_HOST", host)
    monkeypatch.setenv("KAIROS_SMTP_PASSWORD", " abcd\u00a0efgh ijkl mnop ")
    assert mailer.load_settings().password == expected


def test_a_character_smtp_cannot_send_is_explained():
    from src.notify import mailer

    with pytest.raises(UnicodeEncodeError) as caught:
        "pass\u00a0word".encode("ascii")
    assert "retype it in .env" in mailer.describe_error(caught.value)


# --- The runner -----------------------------------------------------


@pytest.fixture
def two_users(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, smtp_env):
    from src.auth.terms import TERMS_VERSION
    from src.auth.users import accept_terms, create_user, init_app_db
    from src.userspace import scope_for

    monkeypatch.setenv("KAIROS_DATA_DIR", str(tmp_path / "data"))
    init_app_db()
    alice = accept_terms(create_user("alice@example.test", "owner").id, TERMS_VERSION)
    bob = accept_terms(create_user("bob@example.test", "member").id, TERMS_VERSION)
    seed(scope_for(alice).finance_db)
    seed(scope_for(bob).finance_db)
    return alice, bob


class Outbox:
    def __init__(self, fail_for: set[str] | None = None):
        self.sent = []
        self.fail_for = fail_for or set()

    def __call__(self, message, settings=None):
        if message["To"] in self.fail_for:
            raise smtplib.SMTPRecipientsRefused({message["To"]: (550, b"no")})
        self.sent.append(message)


MONDAY = date(2026, 7, 27)


def test_runner_sends_each_due_report_once(two_users):
    from src.finance.report_runner import run_due_reports

    outbox = Outbox()
    outcomes = run_due_reports(today=MONDAY, send=outbox)
    assert sorted(message["To"] for message in outbox.sent) == ["alice@example.test", "bob@example.test"]
    assert {o.status for o in outcomes} == {"sent"}
    assert all(message["Subject"].startswith("Kairos weekly report") for message in outbox.sent)

    again = Outbox()
    assert run_due_reports(today=date(2026, 7, 28), send=again) == []
    assert again.sent == []


def test_runner_sends_nothing_outside_the_window(two_users):
    from src.finance.report_runner import run_due_reports

    outbox = Outbox()
    run_due_reports(today=date(2026, 7, 31), send=outbox)  # Friday: weekly window closed
    assert outbox.sent == []


def test_one_users_failure_does_not_stop_the_next_and_is_retried(two_users):
    from src.finance.report_runner import run_due_reports
    from src.userspace import scope_for

    alice, bob = two_users
    outbox = Outbox(fail_for={"alice@example.test"})
    outcomes = run_due_reports(today=MONDAY, send=outbox)
    assert [message["To"] for message in outbox.sent] == ["bob@example.test"]
    assert {(o.email, o.status) for o in outcomes} == {("alice@example.test", "failed"), ("bob@example.test", "sent")}
    delivery = report_store.get_delivery("weekly", date(2026, 7, 20), "email", db_path=scope_for(alice).finance_db)
    assert delivery.status == "failed" and "refused" in delivery.error

    retry = Outbox()
    run_due_reports(today=date(2026, 7, 28), send=retry)
    assert [message["To"] for message in retry.sent] == ["alice@example.test"]


def test_opted_out_and_disabled_users_are_skipped(two_users):
    from src.auth.users import revoke
    from src.finance.report_runner import run_due_reports
    from src.userspace import scope_for

    alice, bob = two_users
    report_store.update_settings(scope_for(alice).finance_db, weekly_enabled=False)
    revoke(bob.email)
    outbox = Outbox()
    run_due_reports(today=MONDAY, send=outbox)
    assert outbox.sent == []


@pytest.mark.parametrize("force", [False, True])
@pytest.mark.parametrize("accepted", [None, "2000-01-01"])
def test_nobody_is_emailed_before_accepting_the_current_terms(two_users, accepted, force):
    from src.auth.users import app_db
    from src.finance.report_runner import run_due_reports

    alice, bob = two_users
    with app_db() as connection:
        connection.execute("UPDATE users SET terms_version = ? WHERE id = ?", (accepted, bob.id))
        connection.commit()

    outbox = Outbox()
    outcomes = run_due_reports(today=MONDAY, send=outbox, only_kind="weekly", force=force)
    assert [message["To"] for message in outbox.sent] == [alice.email]
    assert [(o.status, o.detail) for o in outcomes if o.email == bob.email] == [
        ("skipped", "has not accepted the current terms")
    ]


def test_users_with_no_spending_get_no_email(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, smtp_env):
    from src.auth.terms import TERMS_VERSION
    from src.auth.users import accept_terms, create_user, init_app_db
    from src.finance.report_runner import run_due_reports

    monkeypatch.setenv("KAIROS_DATA_DIR", str(tmp_path / "data"))
    init_app_db()
    accept_terms(create_user("quiet@example.test", "member").id, TERMS_VERSION)
    outbox = Outbox()
    outcomes = run_due_reports(today=MONDAY, send=outbox)
    assert outbox.sent == []
    assert [(o.status, o.detail) for o in outcomes] == [("skipped", "no transactions in the period")]


def test_dry_run_sends_and_records_nothing(two_users):
    from src.finance.report_runner import run_due_reports
    from src.userspace import scope_for

    alice, _ = two_users
    outbox = Outbox()
    outcomes = run_due_reports(today=MONDAY, send=outbox, dry_run=True)
    assert outbox.sent == []
    assert {o.status for o in outcomes} == {"dry-run"}
    assert report_store.latest_deliveries(scope_for(alice).finance_db) == {}


def test_force_resends_a_sent_period(two_users):
    from src.finance.report_runner import run_due_reports

    run_due_reports(today=MONDAY, send=Outbox())
    outbox = Outbox()
    run_due_reports(today=MONDAY, send=outbox, only_user="alice@example.test", only_kind="weekly", force=True)
    assert [message["To"] for message in outbox.sent] == ["alice@example.test"]


def test_runner_refuses_to_start_without_mail_settings(two_users, monkeypatch: pytest.MonkeyPatch):
    from src.finance.report_runner import run_due_reports

    monkeypatch.delenv("KAIROS_SMTP_PASSWORD")
    outcomes = run_due_reports(today=MONDAY, send=Outbox())
    assert [o.status for o in outcomes] == ["failed"]
    assert "KAIROS_SMTP_PASSWORD" in outcomes[0].detail
    assert "secret" not in outcomes[0].detail


# --- API ------------------------------------------------------------


@pytest.fixture
def reports_client(two_users, monkeypatch: pytest.MonkeyPatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import src.api.reports as reports_api
    from src.auth.context import acting_as

    alice, bob = two_users
    by_email = {alice.email: alice, bob.email: bob}
    reports_api._last_test.clear()

    app = FastAPI()

    @app.middleware("http")
    async def as_user(request, call_next):
        with acting_as(by_email[request.headers["x-test-user"]]):
            return await call_next(request)

    app.include_router(reports_api.router)
    outbox = Outbox()
    monkeypatch.setattr(mailer, "send", outbox)
    with TestClient(app) as client:
        yield client, outbox


def test_api_settings_are_per_user(reports_client):
    client, _ = reports_client
    alice = {"x-test-user": "alice@example.test"}
    bob = {"x-test-user": "bob@example.test"}

    body = client.get("/api/finance/reports", headers=alice).json()
    assert body["weekly_enabled"] and body["email_to"] == "alice@example.test" and body["email_available"]

    assert client.put("/api/finance/reports", json={"monthly_enabled": False, "skin": "pink"}, headers=alice).status_code == 200
    assert client.get("/api/finance/reports", headers=bob).json()["monthly_enabled"] is True
    assert client.get("/api/finance/reports", headers=alice).json()["skin"] == "pink"
    assert client.put("/api/finance/reports", json={"skin": "neon"}, headers=alice).status_code == 400


def test_api_test_send_goes_to_the_caller_and_is_rate_limited(reports_client):
    client, outbox = reports_client
    alice = {"x-test-user": "alice@example.test"}

    response = client.post("/api/finance/reports/test", headers=alice)
    assert response.status_code == 200, response.text
    assert [message["To"] for message in outbox.sent] == ["alice@example.test"]
    assert outbox.sent[0]["Subject"].startswith("[Test]")

    assert client.post("/api/finance/reports/test", headers=alice).status_code == 429
    assert client.post("/api/finance/reports/test", headers={"x-test-user": "bob@example.test"}).status_code == 200
