"""The accounts money is spent from and received into."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from src.finance.codes import next_code
from src.finance.database import finance_db
from src.finance.errors import FinanceError, UnknownAccountError

DEFAULT_ACCOUNT = "Bank Accounts"


@dataclass(frozen=True)
class Account:
    id: int
    code: str | None
    name: str
    is_active: bool


def _account(row: sqlite3.Row) -> Account:
    return Account(id=row["id"], code=row["code"], name=row["name"], is_active=bool(row["is_active"]))


def list_accounts(
    include_inactive: bool = False,
    db_path: str | Path | None = None,
) -> list[Account]:
    """Return accounts, active-only unless asked otherwise."""
    where = "" if include_inactive else "WHERE is_active = 1"

    with finance_db(db_path) as connection:
        rows = connection.execute(f"SELECT * FROM accounts {where} ORDER BY name").fetchall()

    return [_account(row) for row in rows]


def add_account(name: str, db_path: str | Path | None = None) -> Account:
    """Create an account. Names are unique case-insensitively."""
    clean_name = name.strip()
    if not clean_name:
        raise FinanceError("Account name cannot be empty.")

    with finance_db(db_path) as connection:
        try:
            row = connection.execute(
                "INSERT INTO accounts (code, name) VALUES (?, ?) RETURNING *",
                (next_code(connection, "accounts"), clean_name),
            ).fetchone()
        except sqlite3.IntegrityError as error:
            raise FinanceError(f"An account named {clean_name!r} already exists.") from error

    return _account(row)


def _ensure_default_account(connection: sqlite3.Connection) -> None:
    """
    Give an empty ledger its default account.

    A new user's ledger starts with no accounts, and nothing in the UI or
    the agent's tools creates one, so the first transaction would fail.
    Only an empty table is seeded: once any account exists, deactivated
    ones included, the user's choices stand.
    """
    if connection.execute("SELECT 1 FROM accounts LIMIT 1").fetchone():
        return

    connection.execute(
        "INSERT INTO accounts (code, name) VALUES (?, ?)",
        (next_code(connection, "accounts"), DEFAULT_ACCOUNT),
    )


def lookup_account_id(connection: sqlite3.Connection, name: str) -> int:
    """The id of an active account. The error lists the ones there are."""
    _ensure_default_account(connection)

    row = connection.execute(
        "SELECT id FROM accounts WHERE name = ? AND is_active = 1",
        (name.strip(),),
    ).fetchone()

    if row is None:
        available = connection.execute(
            "SELECT name FROM accounts WHERE is_active = 1 ORDER BY name"
        ).fetchall()
        raise UnknownAccountError(
            f"Unknown or inactive account {name!r}. "
            f"Available: {', '.join(item['name'] for item in available) or 'none'}."
        )

    return row["id"]
