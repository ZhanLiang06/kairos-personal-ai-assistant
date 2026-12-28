"""
Reading and writing a user's report settings and delivery log.

Both tables live in the user's own `finance.sqlite3` (schema v3), so every
function takes the same optional `db_path` the rest of the finance layer
does: the runner passes each user's ledger, and API requests fall through to
the signed-in user's.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

from src.core.clock import utc_now
from src.finance.database import finance_db

SKINS = ("telemetry", "edgerunner", "pink")
MODES = ("dark", "light")
Channel = Literal["email"]


@dataclass(frozen=True)
class ReportSettings:
    weekly_enabled: bool
    monthly_enabled: bool
    email_enabled: bool
    skin: str
    mode: str
    updated_at: str

    def kind_enabled(self, kind: str) -> bool:
        return self.weekly_enabled if kind == "weekly" else self.monthly_enabled


@dataclass(frozen=True)
class Delivery:
    kind: str
    period_start: str
    period_end: str
    channel: str
    status: str
    error: str | None
    attempts: int
    attempted_at: str
    sent_at: str | None


def get_settings(db_path: str | Path | None = None) -> ReportSettings:
    with finance_db(db_path) as connection:
        # The migration inserts this row; recreate it if something removed it,
        # with the same on-by-default values.
        connection.execute(
            "INSERT OR IGNORE INTO report_settings (id, updated_at) VALUES (1, ?)",
            (utc_now(),),
        )
        row = connection.execute(
            """
            SELECT weekly_enabled, monthly_enabled, email_enabled, skin, mode, updated_at
            FROM report_settings WHERE id = 1
            """
        ).fetchone()

    return ReportSettings(
        weekly_enabled=bool(row["weekly_enabled"]),
        monthly_enabled=bool(row["monthly_enabled"]),
        email_enabled=bool(row["email_enabled"]),
        skin=row["skin"],
        mode=row["mode"],
        updated_at=row["updated_at"],
    )


def update_settings(
    db_path: str | Path | None = None,
    *,
    weekly_enabled: bool | None = None,
    monthly_enabled: bool | None = None,
    email_enabled: bool | None = None,
    skin: str | None = None,
    mode: str | None = None,
) -> ReportSettings:
    """Change only the fields given. Raises ValueError for an unknown skin or mode."""
    if skin is not None and skin not in SKINS:
        raise ValueError(f"Unknown skin {skin!r}.")
    if mode is not None and mode not in MODES:
        raise ValueError(f"Unknown mode {mode!r}.")

    changes = {
        "weekly_enabled": None if weekly_enabled is None else int(weekly_enabled),
        "monthly_enabled": None if monthly_enabled is None else int(monthly_enabled),
        "email_enabled": None if email_enabled is None else int(email_enabled),
        "skin": skin,
        "mode": mode,
    }
    changes = {column: value for column, value in changes.items() if value is not None}

    get_settings(db_path)  # makes sure the row exists
    if changes:
        assignments = ", ".join(f"{column} = ?" for column in changes)
        with finance_db(db_path) as connection:
            connection.execute(
                f"UPDATE report_settings SET {assignments}, updated_at = ? WHERE id = 1",
                (*changes.values(), utc_now()),
            )

    return get_settings(db_path)


def _delivery(row) -> Delivery:
    return Delivery(**dict(row))


def get_delivery(
    kind: str,
    period_start: date,
    channel: Channel,
    db_path: str | Path | None = None,
) -> Delivery | None:
    with finance_db(db_path) as connection:
        row = connection.execute(
            """
            SELECT kind, period_start, period_end, channel, status, error,
                   attempts, attempted_at, sent_at
            FROM report_deliveries
            WHERE kind = ? AND period_start = ? AND channel = ?
            """,
            (kind, period_start.isoformat(), channel),
        ).fetchone()
    return _delivery(row) if row is not None else None


def record_delivery(
    kind: str,
    period_start: date,
    period_end: date,
    channel: Channel,
    error: str | None,
    db_path: str | Path | None = None,
) -> Delivery:
    """Log one attempt: sent when `error` is None, failed otherwise."""
    now = utc_now()
    status = "sent" if error is None else "failed"
    with finance_db(db_path) as connection:
        connection.execute(
            """
            INSERT INTO report_deliveries
                (kind, period_start, period_end, channel, status, error,
                 attempts, attempted_at, sent_at)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
            ON CONFLICT (kind, period_start, channel) DO UPDATE SET
                status = excluded.status,
                error = excluded.error,
                attempts = report_deliveries.attempts + 1,
                attempted_at = excluded.attempted_at,
                sent_at = excluded.sent_at
            """,
            (
                kind,
                period_start.isoformat(),
                period_end.isoformat(),
                channel,
                status,
                error,
                now,
                now if error is None else None,
            ),
        )

    delivery = get_delivery(kind, period_start, channel, db_path=db_path)
    assert delivery is not None
    return delivery


def latest_deliveries(db_path: str | Path | None = None) -> dict[str, Delivery]:
    """The most recent attempt for each report kind, keyed by kind."""
    with finance_db(db_path) as connection:
        rows = connection.execute(
            """
            SELECT kind, period_start, period_end, channel, status, error,
                   attempts, attempted_at, sent_at
            FROM report_deliveries d
            WHERE attempted_at = (
                SELECT MAX(attempted_at) FROM report_deliveries WHERE kind = d.kind
            )
            """
        ).fetchall()
    return {row["kind"]: _delivery(row) for row in rows}
