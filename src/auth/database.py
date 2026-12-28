"""
The one database every user shares, `data/app.sqlite3`.

It holds the accounts and invites, the short-lived state of a Google Calendar
connection in progress, and the log of model calls. Each user's own chats and
finance live in their own folder instead (see `src/userspace.py`).
"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

from src.core.database import migrate_once, transaction
from src.core.paths import data_root

_ACCOUNTS = """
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

_MODEL_CALLS = """
-- One row per request to a model (see `src.usage.store`). Counts, times and
-- ids only, never any text.
CREATE TABLE IF NOT EXISTS model_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
    feature TEXT NOT NULL,
    model TEXT NOT NULL,
    conversation_id TEXT,
    run_id TEXT,
    status TEXT NOT NULL CHECK (status IN ('ok', 'error')),
    error TEXT,
    duration_ms INTEGER NOT NULL,
    input_tokens INTEGER NOT NULL,
    cached_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    thinking_tokens INTEGER NOT NULL,
    cost_nanos INTEGER
);

CREATE INDEX IF NOT EXISTS model_calls_created ON model_calls (created_at);
"""

MIGRATIONS = [_ACCOUNTS, _MODEL_CALLS]


@contextmanager
def app_db() -> Iterator[sqlite3.Connection]:
    """A transaction on the shared database, which is created on first use."""
    path = data_root() / "app.sqlite3"
    migrate_once(path, MIGRATIONS)
    with transaction(path) as connection:
        yield connection
