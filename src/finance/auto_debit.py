"""
Auto debits: spending that repeats weekly, monthly or yearly.

An auto debit never moves money. It writes the ledger entry for a payment
the user's bank or card makes by itself, on the day it is due, so nobody has
to remember to type it in.

There is no scheduler. `post_due` records everything that has come due and
is called whenever the ledger is about to be read: by every finance request,
by the agent's finance tools, and by the daily report run. Whoever looks
sees complete figures, and dates missed while the PC was off are caught up
on their own dates.

Two rules keep the ledger right:

- A date is recorded at most once. The transaction, its row in
  `auto_debit_postings` and the move to the next date share one commit, and
  that table's unique key is the backstop.
- Nothing is back-filled when a schedule is set up. A first date in the past
  only fixes the day it falls on; recording starts from today, because
  earlier payments may already be in the ledger.
"""

from __future__ import annotations

import calendar
import logging
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

from src.core import clock
from src.core.clock import utc_now
from src.finance.accounts import DEFAULT_ACCOUNT, lookup_account_id
from src.finance.categories import lookup_category_id, lookup_subcategory_id
from src.finance.codes import code_for_table, next_code
from src.finance.database import finance_db
from src.finance.errors import FinanceError
from src.finance.fx import BASE_CURRENCY, normalize_currency, resolve_fx_rate_scaled
from src.finance.money import convert_to_base_minor, to_minor_units
from src.finance.transactions import insert_transaction
from src.finance.unset import UNSET, Unset

logger = logging.getLogger(__name__)

FREQUENCIES = ("weekly", "monthly", "yearly")

# How long a failed one is left alone. A missing exchange rate would
# otherwise cost every page load a network timeout.
RETRY_AFTER = timedelta(minutes=15)


@dataclass(frozen=True)
class AutoDebit:
    """`next_due_on` is None once the deadline has passed."""

    code: str
    name: str
    amount_minor: int
    currency: str
    account: str
    category: str
    category_emoji: str | None
    subcategory: str | None
    frequency: str
    start_on: str
    end_on: str | None
    next_due_on: str | None
    last_error: str | None

    @property
    def is_ended(self) -> bool:
        return self.next_due_on is None


# --- Dates ----------------------------------------------------------


def _add_months(anchor: date, months: int) -> date:
    """The anchor's day in a later month, or that month's last day if shorter."""
    year, month = divmod(anchor.year * 12 + anchor.month - 1 + months, 12)
    month += 1
    return date(year, month, min(anchor.day, calendar.monthrange(year, month)[1]))


def next_occurrence(anchor: date, frequency: str, on_or_after: date) -> date:
    """
    The first due date on or after a day.

    Always counted from the anchor, never from the previous due date, so a
    debit on the 31st falls on 28 February and is back on the 31st in March.
    """
    if on_or_after <= anchor:
        return anchor

    if frequency == "weekly":
        weeks = -(-(on_or_after - anchor).days // 7)
        return anchor + timedelta(weeks=weeks)

    step = 12 if frequency == "yearly" else 1
    apart = (on_or_after.year - anchor.year) * 12 + on_or_after.month - anchor.month
    months = apart // step * step
    candidate = _add_months(anchor, months)
    return candidate if candidate >= on_or_after else _add_months(anchor, months + step)


def _parse_day(value: date | str, label: str) -> date:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value.strip())
    except ValueError as error:
        raise FinanceError(f"{label} {value!r} is not a date. Use YYYY-MM-DD.") from error


def _today() -> date:
    return clock.local_now().date()


# --- Reading --------------------------------------------------------

_SELECT = """
    SELECT d.*, a.name AS account, c.name AS category,
           c.emoji AS category_emoji, s.name AS subcategory
    FROM auto_debits d
    JOIN accounts a ON a.id = d.account_id
    JOIN categories c ON c.id = d.category_id
    LEFT JOIN subcategories s ON s.id = d.subcategory_id
"""


def _ended(row: sqlite3.Row) -> bool:
    return row["end_on"] is not None and row["next_due_on"] > row["end_on"]


def _from_row(row: sqlite3.Row) -> AutoDebit:
    return AutoDebit(
        code=row["code"],
        name=row["name"],
        amount_minor=row["amount_minor"],
        currency=row["currency"],
        account=row["account"],
        category=row["category"],
        category_emoji=row["category_emoji"],
        subcategory=row["subcategory"],
        frequency=row["frequency"],
        start_on=row["start_on"],
        end_on=row["end_on"],
        next_due_on=None if _ended(row) else row["next_due_on"],
        last_error=row["last_error"],
    )


def _fetch(connection: sqlite3.Connection, code: str, removed: bool = False) -> sqlite3.Row:
    normalized = code_for_table(code, "auto_debits")
    row = connection.execute(
        f"{_SELECT} WHERE d.code = ? AND d.deleted_at IS {'NOT NULL' if removed else 'NULL'}",
        (normalized,),
    ).fetchone()
    if row is None:
        raise FinanceError(f"No {'removed' if removed else 'live'} auto debit with code {normalized}.")
    return row


def _read(code: str, db_path: str | Path | None) -> AutoDebit:
    with finance_db(db_path) as connection:
        return _from_row(_fetch(connection, code))


def list_auto_debits(
    removed: bool = False,
    db_path: str | Path | None = None,
) -> list[AutoDebit]:
    """Auto debits, soonest first with ended ones last; or only the removed ones."""
    with finance_db(db_path) as connection:
        rows = connection.execute(
            f"{_SELECT} WHERE d.deleted_at IS {'NOT NULL' if removed else 'NULL'} "
            "ORDER BY d.next_due_on, d.name"
        ).fetchall()
    return sorted((_from_row(row) for row in rows), key=lambda item: item.is_ended)


# --- Writing --------------------------------------------------------


def _clean_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise FinanceError("An auto debit needs a name.")
    return cleaned


def _clean_amount(amount: Decimal | int | str) -> int:
    amount_minor = to_minor_units(amount)
    if amount_minor <= 0:
        raise FinanceError(f"Amount must be greater than zero, got {amount}.")
    return amount_minor


def _clean_frequency(frequency: str) -> str:
    if frequency not in FREQUENCIES:
        raise FinanceError(f"frequency must be one of {FREQUENCIES}, got {frequency!r}.")
    return frequency


def _check_deadline(start: date, end: date | None) -> None:
    if end is not None and end < start:
        raise FinanceError(f"The deadline {end} is before the first debit {start}.")


def create_auto_debit(
    name: str,
    amount: Decimal | int | str,
    category: str,
    frequency: str,
    start_on: date | str | None = None,
    end_on: date | str | None = None,
    currency: str = BASE_CURRENCY,
    account: str = DEFAULT_ACCOUNT,
    subcategory: str | None = None,
    db_path: str | Path | None = None,
) -> AutoDebit:
    """
    Set up an auto debit. `start_on` defaults to today, and no `end_on`
    means it runs until it is removed.
    """
    today = _today()
    clean_name = _clean_name(name)
    amount_minor = _clean_amount(amount)
    _clean_frequency(frequency)
    currency_code = normalize_currency(currency)
    start = _parse_day(start_on, "First debit") if start_on is not None else today
    end = _parse_day(end_on, "Deadline") if end_on is not None else None
    _check_deadline(start, end)

    next_due = next_occurrence(start, frequency, today)
    if end is not None and next_due > end:
        raise FinanceError(
            f"Nothing would ever be debited: the next date is {next_due}, "
            f"after the deadline {end}."
        )

    with finance_db(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        account_id = lookup_account_id(connection, account)
        category_id = lookup_category_id(connection, category)
        subcategory_id = (
            lookup_subcategory_id(connection, category_id, category, subcategory)
            if subcategory
            else None
        )
        code = next_code(connection, "auto_debits")
        now = utc_now()
        connection.execute(
            """
            INSERT INTO auto_debits (
                code, name, amount_minor, currency, account_id, category_id,
                subcategory_id, frequency, start_on, end_on, next_due_on,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                code,
                clean_name,
                amount_minor,
                currency_code,
                account_id,
                category_id,
                subcategory_id,
                frequency,
                start.isoformat(),
                end.isoformat() if end else None,
                next_due.isoformat(),
                now,
                now,
            ),
        )

    # One that starts today is due now.
    post_due(db_path=db_path)

    return _read(code, db_path)


def _next_unrecorded(
    connection: sqlite3.Connection,
    auto_debit_id: int,
    start: date,
    frequency: str,
    on_or_after: date,
) -> date:
    """The next due date that has no transaction yet."""
    due = next_occurrence(start, frequency, on_or_after)
    while connection.execute(
        "SELECT 1 FROM auto_debit_postings WHERE auto_debit_id = ? AND due_on = ?",
        (auto_debit_id, due.isoformat()),
    ).fetchone():
        due = next_occurrence(start, frequency, due + timedelta(days=1))
    return due


def update_auto_debit(
    code: str,
    name: str | None = None,
    amount: Decimal | int | str | None = None,
    category: str | None = None,
    frequency: str | None = None,
    start_on: date | str | None = None,
    end_on: date | str | None | Unset = UNSET,
    currency: str | None = None,
    account: str | None = None,
    subcategory: str | None | Unset = UNSET,
    db_path: str | Path | None = None,
) -> AutoDebit:
    """
    Change an auto debit from its next date on. Recorded transactions stay.

    None leaves a field alone, except that `end_on=None` removes the
    deadline and `subcategory=None` clears the subcategory. Changing the
    category drops a subcategory that belonged to the old one.
    """
    # Dates already due belong to the old terms, so record them first.
    post_due(db_path=db_path)
    today = _today()

    with finance_db(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = _fetch(connection, code)

        category_id, subcategory_id = row["category_id"], row["subcategory_id"]
        category_name = row["category"]
        if category is not None and category.strip().casefold() != category_name.casefold():
            category_id = lookup_category_id(connection, category)
            category_name, subcategory_id = category, None
        if not isinstance(subcategory, Unset):
            subcategory_id = (
                lookup_subcategory_id(connection, category_id, category_name, subcategory)
                if subcategory
                else None
            )

        new_frequency = _clean_frequency(frequency) if frequency is not None else row["frequency"]
        start = _parse_day(start_on if start_on is not None else row["start_on"], "First debit")
        deadline = row["end_on"] if isinstance(end_on, Unset) else end_on
        end = _parse_day(deadline, "Deadline") if deadline is not None else None
        _check_deadline(start, end)

        next_due = date.fromisoformat(row["next_due_on"])
        rescheduled = new_frequency != row["frequency"] or start.isoformat() != row["start_on"]
        # Extending one that had already ended picks up from today: the dates
        # in between were not debited. One that is overdue because it could
        # not be recorded still owes that date, so it is counted from there.
        overdue = next_due < today and not _ended(row)
        if rescheduled or (_ended(row) and next_due < today):
            since = next_due if overdue else today
            next_due = _next_unrecorded(connection, row["id"], start, new_frequency, since)

        connection.execute(
            """
            UPDATE auto_debits SET
                name = ?, amount_minor = ?, currency = ?, account_id = ?,
                category_id = ?, subcategory_id = ?, frequency = ?,
                start_on = ?, end_on = ?, next_due_on = ?,
                last_error = NULL, last_attempt_at = NULL, updated_at = ?
            WHERE id = ?
            """,
            (
                _clean_name(name) if name is not None else row["name"],
                _clean_amount(amount) if amount is not None else row["amount_minor"],
                normalize_currency(currency) if currency is not None else row["currency"],
                lookup_account_id(connection, account) if account is not None else row["account_id"],
                category_id,
                subcategory_id,
                new_frequency,
                start.isoformat(),
                end.isoformat() if end else None,
                next_due.isoformat(),
                utc_now(),
                row["id"],
            ),
        )

    post_due(db_path=db_path)

    return _read(code, db_path)


def delete_auto_debit(code: str, db_path: str | Path | None = None) -> AutoDebit:
    """
    Stop an auto debit. What it already recorded stays, and it can be restored.

    A `last_error` on the result means the payment due on `next_due_on` was
    never recorded. Nothing retries it now, so the caller must say so.
    """
    # A payment due up to now was made, so it is recorded before stopping,
    # without waiting out a recent failure: this is the last chance.
    post_due(ignore_backoff=True, db_path=db_path)

    with finance_db(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = _fetch(connection, code)
        connection.execute(
            "UPDATE auto_debits SET deleted_at = ?, updated_at = ? WHERE id = ?",
            (clock.local_now().isoformat(), utc_now(), row["id"]),
        )
        return _from_row(row)


def restore_auto_debit(code: str, db_path: str | Path | None = None) -> AutoDebit:
    """Undo a removal. Dates that passed while it was removed are not debited."""
    today = _today()

    with finance_db(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = _fetch(connection, code, removed=True)
        next_due = date.fromisoformat(row["next_due_on"])
        # Undone the same day, nothing was missed: keep whatever was pending.
        removed_on = date.fromisoformat(row["deleted_at"][:10])
        if not _ended(row) and next_due < today and removed_on < today:
            next_due = _next_unrecorded(
                connection, row["id"], date.fromisoformat(row["start_on"]), row["frequency"], today
            )
        connection.execute(
            "UPDATE auto_debits SET deleted_at = NULL, next_due_on = ?, updated_at = ? WHERE id = ?",
            (next_due.isoformat(), utc_now(), row["id"]),
        )

    post_due(db_path=db_path)

    return _read(code, db_path)


# --- Recording what is due ------------------------------------------


def post_due(
    today: date | None = None,
    ignore_backoff: bool = False,
    db_path: str | Path | None = None,
) -> int:
    """
    Record every debit due up to today, and return how many.

    Database trouble and failed rates never escape: this runs ahead of
    ordinary reads, and one debit that cannot be recorded must not take the
    page down with it. The reason is kept on the auto debit, which stays due
    and is tried again.
    """
    today = today or _today()
    retry_before = (clock.local_now() - RETRY_AFTER).isoformat()
    recorded = 0

    try:
        with finance_db(db_path) as connection:
            due = connection.execute(
                """
                SELECT id, code, last_attempt_at FROM auto_debits
                WHERE deleted_at IS NULL
                  AND next_due_on <= ?
                  AND (end_on IS NULL OR next_due_on <= end_on)
                """,
                (today.isoformat(),),
            ).fetchall()
    except sqlite3.Error:
        logger.exception("Could not check for due auto debits")
        return 0

    for item in due:
        if not ignore_backoff and (item["last_attempt_at"] or "") > retry_before:
            continue
        try:
            while (outcome := _post_next(item["id"], today, db_path)) is not None:
                recorded += outcome
        except Exception as error:
            logger.warning("%s could not be recorded: %s", item["code"], error)
            # The part before the colon says what failed. What follows is the
            # HTTP client's own text, URL included, which is for the log.
            _record_failure(item["id"], str(error).split(": ")[0], db_path)

    return recorded


def _post_next(auto_debit_id: int, today: date, db_path: str | Path | None) -> int | None:
    """
    Record one auto debit's next date.

    Returns 1 once recorded, None when nothing is due, and 0 when another
    request changed it meanwhile and it needs looking at again.
    """
    query = "SELECT * FROM auto_debits WHERE id = ? AND deleted_at IS NULL"

    with finance_db(db_path) as connection:
        row = connection.execute(query, (auto_debit_id,)).fetchone()
    if row is None or _ended(row) or row["next_due_on"] > today.isoformat():
        return None

    # Resolved before the write transaction: it can be a network call.
    due = date.fromisoformat(row["next_due_on"])
    rate = resolve_fx_rate_scaled(row["currency"], due, db_path)
    base_amount_minor = convert_to_base_minor(row["amount_minor"], rate)
    if base_amount_minor <= 0:
        raise FinanceError(f"The amount is worth less than 0.01 {BASE_CURRENCY}.")

    with finance_db(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        current = connection.execute(query, (auto_debit_id,)).fetchone()
        if current is None or tuple(current) != tuple(row):
            return 0

        transaction_id = insert_transaction(
            connection,
            occurred_at=datetime.combine(due, time.min),
            account_id=row["account_id"],
            category_id=row["category_id"],
            subcategory_id=row["subcategory_id"],
            note=row["name"],
            description=f"Auto debit {row['code']}",
            direction="expense",
            amount_minor=row["amount_minor"],
            currency=row["currency"],
            fx_rate_scaled=rate,
            base_amount_minor=base_amount_minor,
            # The schema's list of sources predates auto debits. The user set
            # this up, and auto_debit_postings says where it came from.
            source="manual",
        )
        connection.execute(
            "INSERT INTO auto_debit_postings (auto_debit_id, due_on, transaction_id) VALUES (?, ?, ?)",
            (auto_debit_id, due.isoformat(), transaction_id),
        )
        following = _next_unrecorded(
            connection,
            auto_debit_id,
            date.fromisoformat(row["start_on"]),
            row["frequency"],
            due + timedelta(days=1),
        )
        connection.execute(
            """
            UPDATE auto_debits
            SET next_due_on = ?, last_error = NULL, last_attempt_at = NULL
            WHERE id = ?
            """,
            (following.isoformat(), auto_debit_id),
        )
    return 1


def _record_failure(auto_debit_id: int, reason: str, db_path: str | Path | None) -> None:
    try:
        with finance_db(db_path) as connection:
            connection.execute(
                "UPDATE auto_debits SET last_error = ?, last_attempt_at = ? WHERE id = ?",
                (reason, clock.local_now().isoformat(), auto_debit_id),
            )
    except sqlite3.Error:
        logger.exception("Could not store why an auto debit failed")
