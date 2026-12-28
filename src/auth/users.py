"""
Kairos accounts, in `data/app.sqlite3`.

This is the one database every user shares. It holds who has an account,
which logins point at it, who is invited, and the short-lived state of a
Google Calendar connection in progress. Each user's own chats and finance
live in their own folder instead (see `src/userspace.py`).

Accounts are keyed by a random id, never by email. Folders are named by
that id, so a changed email or a new login provider never moves data:
a new login is just another row in `identities` pointing at the same id.
"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from uuid import uuid4

from src.auth.identity import Identity
from src.core.clock import utc_now
from src.core.paths import data_root
from src.core.settings import get_settings

Role = Literal["owner", "member"]


@dataclass(frozen=True)
class User:
    id: str
    email: str
    display_name: str
    role: Role
    created_at: str
    disabled_at: str | None
    terms_version: str | None
    terms_accepted_at: str | None

    @property
    def is_owner(self) -> bool:
        return self.role == "owner"


def app_db_path() -> Path:
    return data_root() / "app.sqlite3"


def owner_email() -> str:
    return get_settings().kairos_owner_email.lower()


def normalise_email(email: str) -> str:
    return email.strip().lower()


# Accounts databases whose tables are known to exist, so the schema is
# created on first use rather than at import time. Importing the app then
# never creates a file, which keeps the tests away from the real data/.
_initialised: set[Path] = set()


def _open(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    return connection


@contextmanager
def app_db() -> Iterator[sqlite3.Connection]:
    """A transaction on the accounts database: committed, or rolled back on error."""
    path = app_db_path()
    if path not in _initialised:
        init_app_db()

    connection = _open(path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def init_app_db() -> None:
    """Create the accounts tables. Safe to run any number of times."""
    path = app_db_path()
    connection = _open(path)
    try:
        with connection:
            connection.executescript(
                """
                -- One transaction: faster, and never left half done.
                BEGIN IMMEDIATE;

                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE,
                    display_name TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('owner', 'member')),
                    created_at TEXT NOT NULL,
                    disabled_at TEXT,
                    terms_version TEXT,
                    terms_accepted_at TEXT
                );

                -- A login method that points at an account. Cloudflare Access
                -- today; Kairos's own sign-in later, as another provider.
                CREATE TABLE IF NOT EXISTS identities (
                    provider TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (provider, subject)
                );

                CREATE TABLE IF NOT EXISTS invites (
                    email TEXT PRIMARY KEY,
                    invited_at TEXT NOT NULL,
                    accepted_at TEXT
                );

                -- One row per Google Calendar connection in progress, deleted when
                -- Google sends the user back.
                CREATE TABLE IF NOT EXISTS oauth_states (
                    state TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    provider TEXT NOT NULL,
                    code_verifier TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );
                """
            )
    finally:
        connection.close()

    _initialised.add(path)


def get_owner() -> User:
    """The owner's account, for scripts that run outside any request."""
    owner = get_user_by_email(owner_email())
    if owner is None:
        raise SystemExit("The owner has no account yet. Run scripts/migrate_to_multiuser.py first.")
    return owner


def _user(row: sqlite3.Row | None) -> User | None:
    return User(**dict(row)) if row is not None else None


def get_user(user_id: str) -> User | None:
    with app_db() as connection:
        row = connection.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return _user(row)


def get_user_by_email(email: str) -> User | None:
    with app_db() as connection:
        row = connection.execute(
            "SELECT * FROM users WHERE email = ?", (normalise_email(email),)
        ).fetchone()
    return _user(row)


def list_users() -> list[User]:
    with app_db() as connection:
        rows = connection.execute("SELECT * FROM users ORDER BY created_at").fetchall()
    return [User(**dict(row)) for row in rows]


def create_user(email: str, role: Role, display_name: str | None = None) -> User:
    email = normalise_email(email)
    user_id = uuid4().hex
    with app_db() as connection:
        connection.execute(
            """
            INSERT INTO users (id, email, display_name, role, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_id, email, display_name or email.split("@", 1)[0], role, utc_now()),
        )
    user = get_user(user_id)
    assert user is not None
    return user


def _link_identity(connection: sqlite3.Connection, identity: Identity, user_id: str) -> None:
    connection.execute(
        """
        INSERT OR IGNORE INTO identities (provider, subject, user_id, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (identity.provider, identity.subject, user_id, utc_now()),
    )


def resolve_user(identity: Identity) -> User | None:
    """
    The account a verified identity belongs to, creating it if it is allowed one.

    In order:
    1. A login seen before maps straight to its account.
    2. A new login whose email already has an account is linked to it. That is
       how the owner account the migration creates gets its Cloudflare login,
       and how a future sign-in provider reaches existing accounts.
    3. Otherwise an account is created only for the owner email or an invited
       one. Everyone else gets None.

    A disabled account always gets None.
    """
    email = normalise_email(identity.email)

    with app_db() as connection:
        row = connection.execute(
            """
            SELECT users.* FROM identities
            JOIN users ON users.id = identities.user_id
            WHERE identities.provider = ? AND identities.subject = ?
            """,
            (identity.provider, identity.subject),
        ).fetchone()

        if row is None:
            row = connection.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            if row is not None and row["disabled_at"] is None:
                _link_identity(connection, identity, row["id"])

        if row is not None:
            user = _user(row)
            return user if user.disabled_at is None else None

        is_owner = bool(owner_email()) and email == owner_email()
        invite = connection.execute(
            "SELECT email FROM invites WHERE email = ?", (email,)
        ).fetchone()
        if not is_owner and invite is None:
            return None

        user_id = uuid4().hex
        now = utc_now()
        connection.execute(
            """
            INSERT INTO users (id, email, display_name, role, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_id, email, email.split("@", 1)[0], "owner" if is_owner else "member", now),
        )
        _link_identity(connection, identity, user_id)
        if invite is not None:
            connection.execute(
                "UPDATE invites SET accepted_at = ? WHERE email = ?", (now, email)
            )

    return get_user(user_id)


def invite(email: str) -> bool:
    """Allow an email to get an account. False if it was already invited."""
    with app_db() as connection:
        cursor = connection.execute(
            "INSERT OR IGNORE INTO invites (email, invited_at) VALUES (?, ?)",
            (normalise_email(email), utc_now()),
        )
        # Re-inviting someone who was revoked turns their account back on.
        connection.execute(
            "UPDATE users SET disabled_at = NULL WHERE email = ?", (normalise_email(email),)
        )
    return cursor.rowcount == 1


def revoke(email: str) -> bool:
    """
    Remove an invite and switch off the account if one exists.

    The account's folder is left on disk: switching someone off is not the
    same as deleting their history. False if there was nothing to revoke.
    """
    email = normalise_email(email)
    with app_db() as connection:
        removed = connection.execute("DELETE FROM invites WHERE email = ?", (email,)).rowcount
        disabled = connection.execute(
            "UPDATE users SET disabled_at = ? WHERE email = ? AND disabled_at IS NULL",
            (utc_now(), email),
        ).rowcount
    return bool(removed or disabled)


def list_invites() -> list[sqlite3.Row]:
    with app_db() as connection:
        return connection.execute("SELECT * FROM invites ORDER BY invited_at").fetchall()


def accept_terms(user_id: str, version: str) -> User | None:
    with app_db() as connection:
        connection.execute(
            "UPDATE users SET terms_version = ?, terms_accepted_at = ? WHERE id = ?",
            (version, utc_now(), user_id),
        )
    return get_user(user_id)
