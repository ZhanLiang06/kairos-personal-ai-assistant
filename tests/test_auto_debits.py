"""Tests for auto debits: the dates, the recording, the API and the tools."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

import pytest

from src.finance import auto_debit, categories, errors, transactions
from src.finance.auto_debit import (
    create_auto_debit,
    delete_auto_debit,
    list_auto_debits,
    next_occurrence,
    post_due,
    restore_auto_debit,
    update_auto_debit,
)
from src.finance.database import SCHEMA_VERSION, finance_db, init_finance_db, migrate_finance_db, use_finance_db
from src.finance.fx import FxRateUnavailableError, set_exchange_rate_setting

API = "/api/finance/auto-debits"


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch):
    """Set the ledger's idea of now. Starts on 10 January 2026."""

    def at(day: str, hour: int = 9) -> None:
        moment = datetime.fromisoformat(f"{day}T{hour:02d}:00:00")
        monkeypatch.setattr("src.core.clock.local_now", lambda: moment)

    at("2026-01-10")
    return at


@pytest.fixture
def db(empty_db: Path, clock):
    categories.add_category("Bills", emoji="🧾", db_path=empty_db)
    categories.add_category("Fun", db_path=empty_db)
    categories.add_subcategory("Bills", "Internet", db_path=empty_db)
    with use_finance_db(empty_db):
        yield empty_db


def days() -> list[str]:
    """Every recorded transaction's date, oldest first."""
    rows = transactions.list_transactions(limit=500).transactions
    return sorted(row.occurred_at[:10] for row in rows)


def make(**changes) -> auto_debit.AutoDebit:
    return create_auto_debit(**{"name": "Fibre", "amount": "99.00", "category": "Bills", "frequency": "monthly", **changes})


# --- Dates ----------------------------------------------------------


@pytest.mark.parametrize(
    ("anchor", "frequency", "after", "expected"),
    [
        ("2026-01-05", "weekly", "2026-01-05", "2026-01-05"),
        ("2026-01-05", "weekly", "2026-01-06", "2026-01-12"),
        ("2026-01-05", "weekly", "2026-01-12", "2026-01-12"),
        ("2026-01-31", "monthly", "2026-02-01", "2026-02-28"),
        ("2026-01-31", "monthly", "2026-03-01", "2026-03-31"),
        ("2026-12-15", "monthly", "2026-12-16", "2027-01-15"),
        ("2024-02-29", "yearly", "2025-01-01", "2025-02-28"),
        ("2024-02-29", "yearly", "2027-03-01", "2028-02-29"),
        ("2026-06-01", "yearly", "2026-01-01", "2026-06-01"),
    ],
)
def test_next_occurrence(anchor, frequency, after, expected):
    found = next_occurrence(date.fromisoformat(anchor), frequency, date.fromisoformat(after))
    assert found == date.fromisoformat(expected)


# --- Recording ------------------------------------------------------


def test_starting_today_records_now_and_only_once(db):
    created = make()
    assert (created.code, created.next_due_on) == ("DEB-001", "2026-02-10")
    assert post_due() == 0

    [row] = transactions.list_transactions().transactions
    assert (row.occurred_at, row.note, row.category) == ("2026-01-10T00:00:00", "Fibre", "Bills")
    assert (row.direction, row.base_amount_minor) == ("expense", 9900)


def test_a_past_start_is_not_backfilled(db):
    assert make(start_on="2025-06-03").next_due_on == "2026-02-03"
    assert days() == []


def test_no_deadline_keeps_going_and_missed_dates_are_caught_up(db, clock):
    make(start_on="2026-01-31")
    clock("2026-05-01")
    assert post_due() == 4
    assert days() == ["2026-01-31", "2026-02-28", "2026-03-31", "2026-04-30"]
    clock("2028-01-01")
    post_due()
    assert len(days()) == 24


def test_the_deadline_is_inclusive_then_it_ends(db, clock):
    make(frequency="weekly", start_on="2026-01-12", end_on="2026-01-26")
    clock("2026-06-01")
    post_due()
    assert days() == ["2026-01-12", "2026-01-19", "2026-01-26"]
    [item] = list_auto_debits()
    assert item.is_ended and item.next_due_on is None


@pytest.mark.parametrize(
    "changes",
    [
        {"start_on": "2026-02-01", "end_on": "2026-01-31"},
        {"start_on": "2025-01-20", "end_on": "2026-01-15"},  # no date left
        {"amount": "0"},
        {"name": "  "},
        {"frequency": "daily"},
        {"category": "Nope"},
        {"start_on": "soon"},
    ],
)
def test_bad_input_is_refused(db, changes):
    with pytest.raises(errors.FinanceError):
        make(**changes)
    assert list_auto_debits() == []


def test_a_deleted_transaction_is_not_recorded_again(db):
    make()
    [row] = transactions.list_transactions().transactions
    transactions.delete_transaction(row.code)
    update_auto_debit("DEB-001", frequency="weekly")
    assert post_due() == 0
    assert days() == []


def test_concurrent_requests_record_a_date_once(db, clock):
    make(start_on="2026-01-11", frequency="weekly")
    clock("2026-03-01")
    with ThreadPoolExecutor(8) as pool:
        counts = list(pool.map(lambda _: post_due(), range(8)))
    assert sum(counts) == len(days()) == len(set(days())) == 8


def test_a_missing_rate_blocks_only_its_own_debit_and_is_retried(db, clock, monkeypatch):
    calls = []
    real = auto_debit.resolve_fx_rate_scaled

    def no_rate(currency, day, db_path=None):
        if currency == "MYR":
            return real(currency, day, db_path)
        calls.append(day)
        raise FxRateUnavailableError("service down")

    monkeypatch.setattr(auto_debit, "resolve_fx_rate_scaled", no_rate)
    assert make(currency="CNY").last_error == "service down"
    make(name="Rent")
    assert len(days()) == 1

    post_due()
    assert len(calls) == 1, "a failure is left alone for a while"

    set_exchange_rate_setting("CNY", "manual", manual_rate="0.60")
    monkeypatch.setattr(auto_debit, "resolve_fx_rate_scaled", real)
    clock("2026-01-10", hour=10)
    assert post_due() == 1
    assert all(item.last_error is None for item in list_auto_debits())
    assert days() == ["2026-01-10", "2026-01-10"]


# --- Changing and removing ------------------------------------------


def test_an_edit_applies_from_the_next_debit(db, clock):
    make(subcategory="Internet")
    clock("2026-02-10")
    updated = update_auto_debit("DEB-001", amount="120", category="Fun")
    # 10 February was already due, so it went through on the old terms.
    assert updated.subcategory is None
    assert [row.amount_minor for row in transactions.list_transactions().transactions] == [9900, 9900]
    clock("2026-03-10")
    post_due()
    newest = transactions.list_transactions().transactions[0]
    assert (newest.amount_minor, newest.category) == (12000, "Fun")


def test_rescheduling_keeps_an_overdue_debit(db, clock, monkeypatch):
    real = auto_debit.resolve_fx_rate_scaled

    def no_rate(*args):
        raise FxRateUnavailableError("service down")

    monkeypatch.setattr(auto_debit, "resolve_fx_rate_scaled", no_rate)
    make(currency="CNY")
    clock("2026-01-20")
    set_exchange_rate_setting("CNY", "manual", manual_rate="0.60")
    monkeypatch.setattr(auto_debit, "resolve_fx_rate_scaled", real)
    # The retry was only just attempted, so the edit is what records it.
    monkeypatch.setattr(auto_debit, "RETRY_AFTER", auto_debit.timedelta(days=30))
    assert update_auto_debit("DEB-001", frequency="weekly").next_due_on == "2026-01-24"
    assert days() == ["2026-01-10", "2026-01-17"]


def test_saving_while_debits_are_recorded_never_clashes(db, clock):
    make(start_on="2026-01-11", frequency="weekly")
    clock("2026-03-01")
    with ThreadPoolExecutor(8) as pool:
        saves = [pool.submit(transactions.record_transaction, "5", "Fun") for _ in range(12)]
        posts = [pool.submit(post_due) for _ in range(4)]
        codes = {job.result().code for job in saves}
        assert sum(job.result() for job in posts) == 8
    assert len(codes) == 12 and len(days()) == 20


def test_deadline_can_be_added_and_removed(db):
    make()
    assert update_auto_debit("DEB-001", end_on="2026-02-01").is_ended
    reopened = update_auto_debit("DEB-001", end_on=None)
    assert (reopened.end_on, reopened.next_due_on) == (None, "2026-02-10")


def test_extending_an_ended_one_skips_the_gap(db, clock):
    make(end_on="2026-01-31")
    clock("2026-06-20")
    assert update_auto_debit("DEB-001", end_on="2026-12-31").next_due_on == "2026-07-10"
    assert days() == ["2026-01-10"]


def test_remove_and_restore(db, clock):
    make()
    delete_auto_debit("DEB-001")
    assert list_auto_debits() == []
    assert [item.code for item in list_auto_debits(removed=True)] == ["DEB-001"]
    clock("2026-04-15")
    assert post_due() == 0
    assert restore_auto_debit("DEB-001").next_due_on == "2026-05-10"
    assert days() == ["2026-01-10"]


def test_stopping_retries_an_owed_debit_and_says_if_it_is_lost(db, monkeypatch):
    from src.tools.finance import delete_finance_auto_debit

    real = auto_debit.resolve_fx_rate_scaled

    def no_rate(*args):
        raise FxRateUnavailableError("service down")

    monkeypatch.setattr(auto_debit, "resolve_fx_rate_scaled", no_rate)
    make(currency="CNY")
    make(currency="CNY", name="Second")
    said = delete_finance_auto_debit.invoke({"code": "DEB-001"})
    assert "due 2026-01-10 was NOT recorded" in said and days() == []

    set_exchange_rate_setting("CNY", "manual", manual_rate="0.60")
    monkeypatch.setattr(auto_debit, "resolve_fx_rate_scaled", real)
    assert delete_auto_debit("DEB-002").last_error is None
    assert days() == ["2026-01-10"]


# --- Migration ------------------------------------------------------


def test_v3_ledger_gains_the_tables(tmp_path: Path):
    path = tmp_path / "finance.sqlite3"
    init_finance_db(path)
    with finance_db(path) as connection:
        connection.execute("DROP TABLE auto_debit_postings")
        connection.execute("DROP TABLE auto_debits")
        connection.execute("PRAGMA user_version = 3")
    assert migrate_finance_db(path) == SCHEMA_VERSION
    assert list_auto_debits(db_path=path) == []


# --- API ------------------------------------------------------------


def test_api_round_trip(api_client, clock):
    api_client.post("/api/finance/categories", json={"name": "Bills"})
    body = {"name": "Fibre", "amount": "99.00", "category": "Bills", "frequency": "monthly", "start_on": "2026-01-15"}
    created = api_client.post(API, json=body)
    assert created.status_code == 201, created.text
    assert created.json()["end_on"] is None

    # Merely reading the page after the due date records it.
    clock("2026-01-15")
    overview = api_client.get("/api/finance/overview?month=2026-01").json()
    assert overview["summary"]["total_expense"]["minor"] == 9900
    assert overview["auto_debits"][0]["next_due_on"] == "2026-02-15"

    url = f"{API}/DEB-001"
    assert api_client.patch(url, json={"end_on": "2026-06-30"}).json()["end_on"] == "2026-06-30"
    assert api_client.patch(url, json={"amount": "80"}).json()["end_on"] == "2026-06-30"
    assert api_client.patch(url, json={"end_on": None}).json()["end_on"] is None
    assert api_client.delete(url).status_code == 200
    assert api_client.get(API).json() == []
    assert api_client.post(f"{url}/restore").status_code == 200

    assert api_client.post(API, json={**body, "frequency": "daily"}).status_code == 422
    assert api_client.post(API, json={**body, "category": "Nope"}).status_code == 404
    assert api_client.post(API, json={**body, "end_on": "2025-01-01"}).status_code == 400


# --- Agent tools ----------------------------------------------------


def test_agent_tools(db, clock):
    from src.tools import finance as tools

    added = tools.add_finance_auto_debit.invoke(
        {"name": "Netflix", "amount": "55", "category": "Fun", "frequency": "monthly", "start_on": "2026-01-20"}
    )
    assert "DEB-001" in added and "MYR 55.00 monthly" in added and "no deadline" in added

    changed = tools.update_finance_auto_debit.invoke({"code": "DEB-001", "end_on": "2026-03-20"})
    assert "deadline 2026-03-20" in changed
    assert "no deadline" in tools.update_finance_auto_debit.invoke({"code": "DEB-001", "end_on": "-"})

    clock("2026-01-20")
    assert "55.00" in tools.get_finance_summary.invoke({"month": "2026-01"})
    assert "Netflix" in tools.list_finance_auto_debits.invoke({})
    assert "Removed DEB-001" in tools.delete_finance_auto_debit.invoke({"code": "DEB-001"})
    assert "DEB-001" in tools.list_finance_auto_debits.invoke({"removed": True})
    assert "Restored" in tools.restore_finance_auto_debit.invoke({"code": "DEB-001"})
    assert "Could not" in tools.delete_finance_auto_debit.invoke({"code": "TXN-000001"})
