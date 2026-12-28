"""
Opening a SQLite database, and keeping its tables up to date.

Each database describes its tables as a list of migrations: SQL scripts, or
functions for what SQL alone cannot do. SQLite keeps a number in each file,
`user_version`, that says how many of them the file has had. To change a table,
add a migration to the end of the list. Never edit one that has been released.
"""

import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path

Migration = str | Callable[[sqlite3.Connection], None]

_up_to_date: set[Path] = set()
_lock = threading.Lock()


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Wait briefly when another connection is writing, instead of failing at
    # once with "database is locked".
    connection = sqlite3.connect(path, timeout=5.0)
    connection.row_factory = sqlite3.Row
    return connection


@contextmanager
def transaction(path: Path, foreign_keys: bool = True) -> Iterator[sqlite3.Connection]:
    """
    A connection whose changes are saved together, or not at all after an error.

    It is always closed. That matters on Windows: a file left open, even by a
    connection only waiting for garbage collection, cannot be moved or deleted.
    """
    with closing(_connect(path)) as connection:
        if foreign_keys:
            # SQLite ignores foreign keys unless each connection asks for them.
            connection.execute("PRAGMA foreign_keys = ON")
        with connection:
            yield connection


def schema_version(connection: sqlite3.Connection) -> int:
    return connection.execute("PRAGMA user_version").fetchone()[0]


def migrate(path: Path, migrations: list[Migration]) -> None:
    """Run the migrations this file has not had yet, all in one transaction."""
    with closing(_connect(path)) as connection:
        # Otherwise executescript() would commit halfway. Closing the
        # connection before the COMMIT below undoes everything.
        connection.autocommit = True
        connection.execute("BEGIN IMMEDIATE")

        for number, migration in enumerate(migrations, start=1):
            if number <= schema_version(connection):
                continue
            if isinstance(migration, str):
                connection.executescript(migration)
            else:
                migration(connection)
            connection.execute(f"PRAGMA user_version = {number}")

        connection.execute("COMMIT")


def migrate_once(path: Path, migrations: list[Migration]) -> None:
    """`migrate`, unless this process has already done it for this file."""
    with _lock:
        if path not in _up_to_date:
            migrate(path, migrations)
            _up_to_date.add(path)


def has_column(connection: sqlite3.Connection, table: str, column: str) -> bool:
    return any(row["name"] == column for row in connection.execute(f"PRAGMA table_info({table})"))
