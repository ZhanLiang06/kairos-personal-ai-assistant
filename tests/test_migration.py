"""
Moving pre-accounts data into the owner's folder, on a throwaway copy.

Every test builds a fake old-style `data/` under `tmp_path`. The real data
folder is never read.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from scripts.migrate_to_multiuser import MigrationError, migrate
from src.auth.users import get_user_by_email
from src.db.conver_sqlite import init_conversation_db
from src.db.finance_sqlite import init_finance_db
from src.userspace import UserScope, ensure_user_space

OWNER = "owner@example.com"


def sql(path: Path, statement: str) -> list[tuple]:
    """Run one statement and close the file: Windows can't move an open one."""
    connection = sqlite3.connect(path)
    try:
        with connection:
            return connection.execute(statement).fetchall()
    finally:
        connection.close()


@pytest.fixture
def old_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("KAIROS_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("GOOGLE_CALENDAR_TOKEN_PATH", raising=False)

    init_finance_db(tmp_path / "finance.sqlite3")
    sql(tmp_path / "finance.sqlite3", "INSERT INTO accounts (code, name) VALUES ('ACC-001', 'Cash')")

    init_conversation_db(tmp_path / "conversations.sqlite3")
    sql(
        tmp_path / "conversations.sqlite3",
        "INSERT INTO conversations (id, title, created_at, updated_at) VALUES ('c1', 'Old', 'x', 'x')",
    )

    (tmp_path / "attachments").mkdir()
    (tmp_path / "attachments" / ("a" * 32 + ".png")).write_bytes(b"png")
    (tmp_path / "google_calendar_token.json").write_text('{"refresh_token": "r"}')
    (tmp_path / "event_logs").mkdir()
    (tmp_path / "event_logs" / "agent_events.jsonl").write_text('{"old": 1}\n')
    (tmp_path / "chroma_db").mkdir()
    return tmp_path


def owner_scope() -> UserScope:
    owner = get_user_by_email(OWNER)
    assert owner is not None
    return UserScope(owner.id)


def test_dry_run_changes_nothing(old_data):
    report = migrate(OWNER, dry_run=True)

    assert report.created_owner
    assert len(report.moved) == 5
    assert get_user_by_email(OWNER) is None
    assert (old_data / "finance.sqlite3").exists()
    assert not (old_data / "users").exists()


def test_everything_lands_in_the_owners_folder(old_data):
    report = migrate(OWNER, display_name="zhan")
    scope = owner_scope()

    assert get_user_by_email(OWNER).role == "owner"
    assert get_user_by_email(OWNER).display_name == "zhan"
    assert sql(scope.finance_db, "SELECT name FROM accounts") == [("Cash",)]
    assert sql(scope.conversations_db, "SELECT title FROM conversations") == [("Old",)]
    assert (scope.attachments_dir / ("a" * 32 + ".png")).read_bytes() == b"png"
    assert scope.google_token.exists()
    assert scope.event_log.read_text() == '{"old": 1}\n'

    for name in ("finance.sqlite3", "conversations.sqlite3", "attachments", "google_calendar_token.json"):
        assert not (old_data / name).exists()
    assert (old_data / "chroma_db").exists()

    # And the backup holds a readable copy of the ledger.
    assert sql(report.backup_dir / "finance.sqlite3", "SELECT name FROM accounts") == [("Cash",)]


def test_running_twice_is_safe(old_data):
    migrate(OWNER)
    second = migrate(OWNER)

    assert second.moved == []
    assert second.backup_dir is None
    assert all("already moved" in line for line in second.skipped)


def test_empty_databases_from_an_early_sign_in_are_replaced(old_data):
    # The owner signed in on the new code before migrating: empty databases.
    from src.auth.users import create_user

    owner = create_user(OWNER, "owner")
    ensure_user_space(UserScope(owner.id))

    migrate(OWNER)

    assert sql(owner_scope().finance_db, "SELECT name FROM accounts") == [("Cash",)]


def test_two_real_ledgers_are_never_overwritten(old_data):
    from src.auth.users import create_user

    owner = create_user(OWNER, "owner")
    scope = ensure_user_space(UserScope(owner.id))
    sql(scope.finance_db, "INSERT INTO accounts (code, name) VALUES ('ACC-001', 'New bank')")

    with pytest.raises(MigrationError):
        migrate(OWNER)

    assert sql(scope.finance_db, "SELECT name FROM accounts") == [("New bank",)]
    assert (old_data / "finance.sqlite3").exists()
