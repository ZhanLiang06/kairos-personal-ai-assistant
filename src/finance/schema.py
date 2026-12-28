"""The tables of a ledger, as numbered migrations. See `src.core.database`."""

import sqlite3

from src.core.clock import utc_now
from src.core.database import has_column
from src.finance.codes import backfill_missing_codes

# --- 1: the ledger --------------------------------------------------

_LEDGER = """
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY,

    name TEXT NOT NULL COLLATE NOCASE
        UNIQUE
        CHECK (length(trim(name)) > 0),
    is_active INTEGER NOT NULL DEFAULT 1
        CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (
        strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    ),
    updated_at TEXT NOT NULL DEFAULT (
        strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    )
);

CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY,

    name TEXT NOT NULL COLLATE NOCASE
        UNIQUE
        CHECK (length(trim(name)) > 0),
    emoji TEXT,
    is_active INTEGER NOT NULL DEFAULT 1
        CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (
        strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    ),
    updated_at TEXT NOT NULL DEFAULT (
        strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    )
);

CREATE TABLE IF NOT EXISTS subcategories (
    id INTEGER PRIMARY KEY,

    category_id INTEGER NOT NULL,
    name TEXT NOT NULL COLLATE NOCASE
        CHECK (length(trim(name)) > 0),
    is_active INTEGER NOT NULL DEFAULT 1
        CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (
        strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    ),
    updated_at TEXT NOT NULL DEFAULT (
        strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    ),

    FOREIGN KEY (category_id)
        REFERENCES categories(id),

    UNIQUE (category_id, name)
);

CREATE TABLE IF NOT EXISTS exchange_rate_settings (
    currency TEXT PRIMARY KEY
        CHECK (
            length(currency) = 3
            AND currency = upper(currency)
        ),
    mode TEXT NOT NULL DEFAULT 'auto'
        CHECK (mode IN ('auto', 'manual')),

    -- Rate to MYR multiplied by FX_RATE_SCALE.
    -- Example: 0.58487395 becomes 58487395.
    manual_rate_scaled INTEGER,

    updated_at TEXT NOT NULL DEFAULT (
        strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    ),

    CHECK (
        mode = 'auto'
        OR (
            mode = 'manual'
            AND manual_rate_scaled IS NOT NULL
            AND manual_rate_scaled > 0
        )
    )
);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY,

    -- ISO 8601 timestamp, normalized by the service layer.
    occurred_at TEXT NOT NULL,

    account_id INTEGER NOT NULL,
    category_id INTEGER NOT NULL,
    subcategory_id INTEGER,

    note TEXT,
    description TEXT,

    direction TEXT NOT NULL
        CHECK (direction IN ('expense', 'income')),

    -- Original amount in the currency's minor unit.
    -- Example: CNY 11.90 becomes 1190.
    amount_minor INTEGER NOT NULL
        CHECK (amount_minor > 0),

    currency TEXT NOT NULL
        CHECK (
            length(currency) = 3
            AND currency = upper(currency)
        ),

    -- Locked FX rate multiplied by FX_RATE_SCALE.
    fx_rate_scaled INTEGER NOT NULL
        CHECK (fx_rate_scaled > 0),

    -- Converted MYR amount in sen.
    -- Example: MYR 6.96 becomes 696.
    base_amount_minor INTEGER NOT NULL
        CHECK (base_amount_minor > 0),

    base_currency TEXT NOT NULL DEFAULT 'MYR'
        CHECK (base_currency = 'MYR'),

    source TEXT NOT NULL DEFAULT 'manual'
        CHECK (
            source IN ('manual', 'agent', 'import')
        ),

    created_at TEXT NOT NULL DEFAULT (
        strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    ),
    updated_at TEXT NOT NULL DEFAULT (
        strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    ),

    -- Non-null means the transaction was soft-deleted.
    deleted_at TEXT,

    FOREIGN KEY (account_id)
        REFERENCES accounts(id),

    FOREIGN KEY (category_id)
        REFERENCES categories(id),

    FOREIGN KEY (subcategory_id)
        REFERENCES subcategories(id)
);

CREATE TABLE IF NOT EXISTS budgets (
    id INTEGER PRIMARY KEY,

    -- Stored as YYYY-MM-01.
    month TEXT NOT NULL,

    category_id INTEGER NOT NULL,

    -- Budget limit in MYR sen.
    limit_minor INTEGER NOT NULL
        CHECK (limit_minor > 0),

    created_at TEXT NOT NULL DEFAULT (
        strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    ),
    updated_at TEXT NOT NULL DEFAULT (
        strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    ),

    FOREIGN KEY (category_id)
        REFERENCES categories(id),

    UNIQUE (month, category_id),

    CHECK (
        date(month) IS NOT NULL
        AND month = date(month)
        AND substr(month, 9, 2) = '01'
    )
);

CREATE TABLE IF NOT EXISTS goals (
    id INTEGER PRIMARY KEY,

    -- Stored as YYYY-MM-01.
    month TEXT NOT NULL UNIQUE,

    -- Both values use MYR sen.
    target_income_minor INTEGER
        CHECK (
            target_income_minor IS NULL
            OR target_income_minor >= 0
        ),

    target_savings_minor INTEGER
        CHECK (
            target_savings_minor IS NULL
            OR target_savings_minor >= 0
        ),

    notes TEXT,

    created_at TEXT NOT NULL DEFAULT (
        strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    ),
    updated_at TEXT NOT NULL DEFAULT (
        strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    ),

    CHECK (
        date(month) IS NOT NULL
        AND month = date(month)
        AND substr(month, 9, 2) = '01'
    )
);

CREATE INDEX IF NOT EXISTS idx_subcategories_category_active
    ON subcategories (category_id, is_active);

CREATE INDEX IF NOT EXISTS idx_transactions_active_occurred_at
    ON transactions (occurred_at DESC)
    WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_transactions_active_category_date
    ON transactions (category_id, occurred_at DESC)
    WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_transactions_active_account_date
    ON transactions (account_id, occurred_at DESC)
    WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_transactions_currency
    ON transactions (currency);

CREATE INDEX IF NOT EXISTS idx_budgets_month
    ON budgets (month);
"""


# --- 2: design codes ------------------------------------------------

_CODE_SEQUENCES = """
-- Monotonic counters behind the design codes. Deliberately
-- separate from the data: a hard DELETE lowers MAX(code), so
-- allocating from the data alone would reuse a freed code and
-- silently repoint any report that named it.
CREATE TABLE IF NOT EXISTS code_sequences (
    table_name TEXT PRIMARY KEY,
    next_value INTEGER NOT NULL
        CHECK (next_value > 0)
);
"""

_TABLES_WITH_CODES = ["accounts", "categories", "subcategories", "transactions", "budgets", "goals"]


def _add_design_codes(connection: sqlite3.Connection) -> None:
    """
    Give every record a code such as TXN-000038 (see `src.finance.codes`).

    Transactions are numbered in `occurred_at` order, so TXN-000001 is the
    oldest. The Money Manager import inserted newest-first, which makes row id
    order the exact reverse. Once assigned, codes are frozen.
    """
    connection.executescript(_CODE_SEQUENCES)

    for table in _TABLES_WITH_CODES:
        # An older Kairos created new ledgers with the column already there.
        if not has_column(connection, table, "code"):
            connection.execute(f"ALTER TABLE {table} ADD COLUMN code TEXT")

    backfill_missing_codes(connection, _TABLES_WITH_CODES)

    for table in _TABLES_WITH_CODES:
        connection.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS idx_{table}_code ON {table} (code)")


# --- 3: the emailed reports -----------------------------------------

# `skin` and `mode` mirror the web app's last-picked look, which otherwise
# lives only in the browser, so the emails can be drawn in it.
_REPORTS = """
CREATE TABLE IF NOT EXISTS report_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    weekly_enabled INTEGER NOT NULL DEFAULT 1
        CHECK (weekly_enabled IN (0, 1)),
    monthly_enabled INTEGER NOT NULL DEFAULT 1
        CHECK (monthly_enabled IN (0, 1)),
    email_enabled INTEGER NOT NULL DEFAULT 1
        CHECK (email_enabled IN (0, 1)),
    skin TEXT NOT NULL DEFAULT 'telemetry'
        CHECK (skin IN ('telemetry', 'edgerunner', 'pink')),
    mode TEXT NOT NULL DEFAULT 'dark'
        CHECK (mode IN ('dark', 'light')),
    updated_at TEXT NOT NULL
);

-- One row per report, period and channel. The unique key is what
-- stops a period being sent twice, however often the runner starts.
CREATE TABLE IF NOT EXISTS report_deliveries (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('weekly', 'monthly')),
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    channel TEXT NOT NULL CHECK (channel IN ('email')),
    status TEXT NOT NULL CHECK (status IN ('sent', 'failed')),
    error TEXT,
    attempts INTEGER NOT NULL DEFAULT 1,
    attempted_at TEXT NOT NULL,
    sent_at TEXT,
    UNIQUE (kind, period_start, channel)
);
"""


def _add_reports(connection: sqlite3.Connection) -> None:
    connection.executescript(_REPORTS)
    # Reports are on by default. Users opt out from the Finance page or the
    # link in every email.
    connection.execute(
        "INSERT OR IGNORE INTO report_settings (id, updated_at) VALUES (1, ?)",
        (utc_now(),),
    )


# --- 4: auto debits -------------------------------------------------

# `start_on` is the anchor every due date is counted from, and `next_due_on` is
# the first date not yet recorded. `end_on` is the optional deadline, inclusive;
# NULL means it runs until removed.
_AUTO_DEBITS = """
CREATE TABLE IF NOT EXISTS auto_debits (
    id INTEGER PRIMARY KEY,

    -- Design code, e.g. DEB-001.
    code TEXT,

    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    amount_minor INTEGER NOT NULL CHECK (amount_minor > 0),
    currency TEXT NOT NULL
        CHECK (length(currency) = 3 AND currency = upper(currency)),
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    category_id INTEGER NOT NULL REFERENCES categories(id),
    subcategory_id INTEGER REFERENCES subcategories(id),
    frequency TEXT NOT NULL
        CHECK (frequency IN ('weekly', 'monthly', 'yearly')),
    start_on TEXT NOT NULL,
    end_on TEXT CHECK (end_on IS NULL OR end_on >= start_on),
    next_due_on TEXT NOT NULL,

    -- Why the last attempt failed (no exchange rate, usually), and
    -- when, so a failing one is not retried on every page load.
    last_error TEXT,
    last_attempt_at TEXT,

    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_auto_debits_code
    ON auto_debits (code);

-- One row per date recorded. The unique key is what stops a date
-- being recorded twice, however many requests notice it is due.
CREATE TABLE IF NOT EXISTS auto_debit_postings (
    id INTEGER PRIMARY KEY,
    auto_debit_id INTEGER NOT NULL REFERENCES auto_debits(id),
    due_on TEXT NOT NULL,
    transaction_id INTEGER NOT NULL REFERENCES transactions(id),
    UNIQUE (auto_debit_id, due_on)
);
"""


MIGRATIONS = [_LEDGER, _add_design_codes, _add_reports, _AUTO_DEBITS]
