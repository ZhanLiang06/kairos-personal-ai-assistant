"""Each user's ledger: where it is, and transactions on it."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from src.auth.context import current_user
from src.auth.users import User
from src.core.database import migrate, migrate_once, transaction
from src.core.paths import PROJECT_ROOT
from src.finance.schema import MIGRATIONS
from src.userspace import scope_for

FX_RATE_SCALE = 100_000_000

# Where the single shared ledger lived before Kairos had accounts. Only the
# migration script reads it now; every user's ledger is in their own folder.
LEGACY_FINANCE_DB_PATH = PROJECT_ROOT / "data" / "finance.sqlite3"

# Points the whole service layer at one file, for tests and scripts, without
# threading a path through every call. Only ever set via `use_finance_db`.
#
# It is a plain module variable, shared by every thread, so the server never
# sets it. Requests reach their own ledger through `current_user()` instead.
_ACTIVE_DB_PATH: Path | None = None


def active_db_path() -> Path:
    """The database used when a caller does not name one: the caller's own ledger."""
    if _ACTIVE_DB_PATH is not None:
        return _ACTIVE_DB_PATH
    return ledger_for(current_user())


def ledger_for(user: User) -> Path:
    """`user`'s ledger, created or upgraded the first time this process needs it."""
    path = scope_for(user).finance_db
    migrate_once(path, MIGRATIONS)
    return path


@contextmanager
def use_finance_db(db_path: str | Path) -> Iterator[Path]:
    """
    Temporarily make `db_path` the default finance database.

    Intended for tests and one-off scripts. Restores the previous value
    on exit, including when the body raises.
    """
    global _ACTIVE_DB_PATH

    previous = _ACTIVE_DB_PATH
    _ACTIVE_DB_PATH = Path(db_path)

    try:
        yield _ACTIVE_DB_PATH
    finally:
        _ACTIVE_DB_PATH = previous


@contextmanager
def finance_db(db_path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    """A transaction on the caller's own ledger, unless another one is named."""
    path = Path(db_path) if db_path is not None else active_db_path()
    with transaction(path) as connection:
        yield connection


def init_finance_db(db_path: str | Path | None = None) -> None:
    """Create a ledger, or bring an older one up to date."""
    migrate(Path(db_path) if db_path is not None else active_db_path(), MIGRATIONS)
