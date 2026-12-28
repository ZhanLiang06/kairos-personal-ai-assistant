"""Creating and upgrading the databases (`src.core.database`)."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from src.auth import database as accounts
from src.conversations import database as conversations
from src.core.database import migrate, schema_version, transaction
from src.finance import schema as finance

CREATE = "CREATE TABLE notes (id INTEGER PRIMARY KEY, text TEXT); INSERT INTO notes (text) VALUES ('kept');"
EXTEND = "ALTER TABLE notes ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0;"


def test_each_migration_runs_once(tmp_path: Path):
    path = tmp_path / "notes.sqlite3"

    migrate(path, [CREATE])
    migrate(path, [CREATE, EXTEND])
    migrate(path, [CREATE, EXTEND])

    with transaction(path) as connection:
        assert schema_version(connection) == 2
        assert [tuple(row) for row in connection.execute("SELECT text, pinned FROM notes")] == [("kept", 0)]


def test_a_failed_upgrade_changes_nothing(tmp_path: Path):
    path = tmp_path / "notes.sqlite3"
    migrate(path, [CREATE])

    with pytest.raises(sqlite3.OperationalError):
        migrate(path, [CREATE, EXTEND, "CREATE TABLE extra (id INTEGER); INSERT INTO missing VALUES (1);"])

    with transaction(path) as connection:
        assert schema_version(connection) == 1
        assert [row["name"] for row in connection.execute("SELECT name FROM sqlite_master")] == ["notes"]
        assert [row["name"] for row in connection.execute("PRAGMA table_info(notes)")] == ["id", "text"]


def test_an_error_undoes_the_whole_transaction(tmp_path: Path):
    path = tmp_path / "notes.sqlite3"
    migrate(path, [CREATE])

    with pytest.raises(RuntimeError):
        with transaction(path) as connection:
            connection.execute("DELETE FROM notes")
            raise RuntimeError

    with transaction(path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 1


def test_simultaneous_setup_does_not_lock(tmp_path: Path):
    """Two processes, the API and the report runner, can both be first."""
    databases = {"app": accounts, "conversations": conversations, "finance": finance}

    with ThreadPoolExecutor(max_workers=4) as pool:
        runs = [
            pool.submit(migrate, tmp_path / f"{name}.sqlite3", module.MIGRATIONS)
            for name, module in databases.items()
            for _ in range(4)
        ]
        for run in runs:
            run.result()

    for name, module in databases.items():
        with transaction(tmp_path / f"{name}.sqlite3") as connection:
            assert schema_version(connection) == len(module.MIGRATIONS)


def test_the_oldest_conversations_gain_the_later_columns(tmp_path: Path):
    path = tmp_path / "conversations.sqlite3"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE conversations (id TEXT PRIMARY KEY, title TEXT, created_at TEXT, updated_at TEXT);
        CREATE TABLE conversation_events (
            id INTEGER PRIMARY KEY, conversation_id TEXT, event_type TEXT, content TEXT, tool_name TEXT,
            tool_call_id TEXT, tool_args_json TEXT, tool_result TEXT, tool_result_preview TEXT,
            status TEXT, run_id TEXT, created_at TEXT
        );
        INSERT INTO conversations VALUES ('c1', 'Old', 'then', 'then');
        """
    )
    connection.close()

    migrate(path, conversations.MIGRATIONS)

    with transaction(path) as connection:
        assert connection.execute("SELECT title_source FROM conversations").fetchone()[0] == "pending"
        connection.execute("SELECT tool_call_batch_id, runtime_context, attachments_json FROM conversation_events")
