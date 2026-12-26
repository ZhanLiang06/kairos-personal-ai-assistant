"""
The log of model calls, one row each, and the sums the dashboard shows.

It lives in the shared accounts database rather than in each user's folder:
the only reader is the owner, looking across everyone. Rows hold counts,
times and ids, never any text from a chat, an image or a ledger.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Literal

from src.auth.users import app_db, app_db_path

# Malaysia, as in src/api/calendar.py: Windows ships no timezone database,
# and Malaysia has no daylight saving.
LOCAL = timezone(timedelta(hours=8))
SQL_OFFSET = "+8 hours"

FEATURES = ("chat", "image", "title", "finance")
Range = Literal["today", "7d", "30d", "90d"]
RANGE_DAYS: dict[str, int] = {"today": 1, "7d": 7, "30d": 30, "90d": 90}

_ready: set[Path] = set()

SCHEMA = """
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


@dataclass(frozen=True)
class ModelCall:
    """One request to a model. Cached is part of input; thinking is part of output."""

    user_id: str | None
    feature: str
    model: str
    status: Literal["ok", "error"]
    duration_ms: int
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    cost_nanos: int | None = None
    conversation_id: str | None = None
    run_id: str | None = None
    error: str | None = None


@contextmanager
def _db() -> Iterator[sqlite3.Connection]:
    path = app_db_path()
    with app_db() as connection:
        if path not in _ready:
            connection.executescript(SCHEMA)
            _ready.add(path)
        yield connection


def _stamp(moment: datetime) -> str:
    # One fixed-width UTC format, so comparing the text compares the times.
    return moment.astimezone(UTC).isoformat(timespec="milliseconds")


def record(call: ModelCall, at: datetime | None = None) -> None:
    with _db() as connection:
        connection.execute(
            """
            INSERT INTO model_calls (
                created_at, user_id, feature, model, conversation_id, run_id, status, error,
                duration_ms, input_tokens, cached_tokens, output_tokens, thinking_tokens, cost_nanos
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _stamp(at or datetime.now(UTC)), call.user_id, call.feature, call.model,
                call.conversation_id, call.run_id, call.status, call.error, call.duration_ms,
                call.input_tokens, call.cached_tokens, call.output_tokens, call.thinking_tokens,
                call.cost_nanos,
            ),
        )


_SUMS = """
    COUNT(*) AS calls,
    COALESCE(SUM(status = 'error'), 0) AS errors,
    COALESCE(SUM(input_tokens), 0) AS input_tokens,
    COALESCE(SUM(cached_tokens), 0) AS cached_tokens,
    COALESCE(SUM(output_tokens), 0) AS output_tokens,
    COALESCE(SUM(thinking_tokens), 0) AS thinking_tokens,
    COALESCE(SUM(cost_nanos), 0) AS cost_nanos,
    COALESCE(SUM(status = 'ok' AND cost_nanos IS NULL), 0) AS unpriced_calls,
    CAST(COALESCE(AVG(CASE WHEN status = 'ok' THEN duration_ms END), 0) AS INTEGER) AS average_ms
"""


def _first_day(range_: Range, today: date) -> date:
    return today - timedelta(days=RANGE_DAYS[range_] - 1)


def _where(range_: Range, today: date, user_id: str | None, feature: str | None) -> tuple[str, list]:
    start = datetime.combine(_first_day(range_, today), time.min, LOCAL)
    clauses, values = ["created_at >= ?"], [_stamp(start)]
    if user_id:
        clauses.append("user_id = ?")
        values.append(user_id)
    if feature:
        clauses.append("feature = ?")
        values.append(feature)
    return " AND ".join(clauses), values


def _bucket_keys(range_: Range, today: date) -> list[str]:
    """Every hour of today, or every day of the range, so quiet ones show as gaps."""
    if range_ == "today":
        return [f"{today.isoformat()}T{hour:02d}" for hour in range(24)]
    first = _first_day(range_, today)
    return [(first + timedelta(days=n)).isoformat() for n in range(RANGE_DAYS[range_])]


def summary(
    range_: Range,
    user_id: str | None = None,
    feature: str | None = None,
    today: date | None = None,
) -> dict:
    today = today or datetime.now(LOCAL).date()
    where, values = _where(range_, today, user_id, feature)
    bucket_format = "%Y-%m-%dT%H" if range_ == "today" else "%Y-%m-%d"

    with _db() as connection:
        def rows(sql: str, *extra) -> list[dict]:
            return [dict(row) for row in connection.execute(sql, (*extra, *values))]

        totals = rows(f"SELECT {_SUMS} FROM model_calls WHERE {where}")[0]
        by_feature = rows(
            f"SELECT feature AS key, {_SUMS} FROM model_calls WHERE {where} "
            "GROUP BY feature ORDER BY SUM(input_tokens + output_tokens) DESC"
        )
        by_user = rows(
            f"SELECT user_id AS key, {_SUMS} FROM model_calls WHERE {where} "
            "GROUP BY user_id ORDER BY SUM(input_tokens + output_tokens) DESC"
        )
        by_model = rows(
            f"SELECT model AS key, {_SUMS} FROM model_calls WHERE {where} "
            "GROUP BY model ORDER BY SUM(input_tokens + output_tokens) DESC"
        )
        points = rows(
            f"SELECT strftime(?, created_at, '{SQL_OFFSET}') AS bucket, feature, "
            "SUM(input_tokens + output_tokens) AS tokens, "
            "COALESCE(SUM(cost_nanos), 0) AS cost_nanos, COUNT(*) AS calls "
            f"FROM model_calls WHERE {where} GROUP BY bucket, feature",
            bucket_format,
        )

    buckets = {key: {"key": key, "features": {}} for key in _bucket_keys(range_, today)}
    for point in points:
        bucket = buckets.get(point["bucket"])
        if bucket is not None:
            bucket["features"][point["feature"]] = {
                "tokens": point["tokens"],
                "cost_nanos": point["cost_nanos"],
                "calls": point["calls"],
            }

    return {
        "totals": totals,
        "by_feature": by_feature,
        "by_user": by_user,
        "by_model": by_model,
        "buckets": list(buckets.values()),
    }


def recent_calls(
    range_: Range,
    user_id: str | None = None,
    feature: str | None = None,
    limit: int = 50,
    today: date | None = None,
) -> list[dict]:
    """The latest calls, newest first. No conversation id: whose thread it was is theirs."""
    today = today or datetime.now(LOCAL).date()
    where, values = _where(range_, today, user_id, feature)
    with _db() as connection:
        rows = connection.execute(
            f"""
            SELECT id, created_at, user_id, feature, model, run_id, status, error, duration_ms,
                   input_tokens, cached_tokens, output_tokens, thinking_tokens, cost_nanos
            FROM model_calls WHERE {where} ORDER BY id DESC LIMIT ?
            """,
            (*values, limit),
        ).fetchall()
    return [dict(row) for row in rows]
