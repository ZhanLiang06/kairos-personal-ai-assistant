"""
Transactions: the one path that writes money into the ledger.

The dashboard, the agent's tools and the auto debits all call these
functions rather than issuing SQL of their own, so validation, FX
resolution, and money arithmetic cannot drift between them.

Two rules are enforced here rather than trusted to callers:

- `base_amount_minor` is always computed server-side from the resolved
  rate. An LLM must never supply a converted amount, because arithmetic
  is exactly what it is least reliable at.
- Categories, subcategories, and accounts must already exist and be
  active. Nothing is auto-created on the write path, so a typo produces
  a clear error instead of silently spawning a near-duplicate category.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from src.core import clock
from src.finance.accounts import DEFAULT_ACCOUNT, lookup_account_id
from src.finance.categories import lookup_category_id, lookup_subcategory_id
from src.finance.codes import code_for_table, next_code
from src.finance.database import finance_db
from src.finance.errors import FinanceError
from src.finance.fx import BASE_CURRENCY, normalize_currency, resolve_fx_rate_scaled
from src.finance.money import convert_to_base_minor, format_minor_units, to_minor_units
from src.finance.unset import UNSET, Unset, updated_text

VALID_DIRECTIONS = ("expense", "income")
VALID_SOURCES = ("manual", "agent", "import")


@dataclass(frozen=True)
class Transaction:
    """
    A stored transaction with its lookups already resolved to names.

    `code` is the identity to show the user and accept back from the
    agent. `id` stays internal; see `src/finance/codes.py`.
    """

    id: int
    code: str | None
    occurred_at: str
    account: str
    category: str
    subcategory: str | None
    note: str | None
    description: str | None
    direction: str
    amount_minor: int
    currency: str
    fx_rate_scaled: int
    base_amount_minor: int
    base_currency: str
    source: str


@dataclass(frozen=True)
class TransactionPage:
    """One page of transactions plus the total matching the filter."""

    transactions: tuple[Transaction, ...]
    total: int
    limit: int
    offset: int

    @property
    def has_more(self) -> bool:
        return self.offset + len(self.transactions) < self.total


# --- Reading --------------------------------------------------------

_SELECT = """
    SELECT t.id, t.code, t.occurred_at, a.name AS account,
           c.name AS category, s.name AS subcategory,
           t.note, t.description, t.direction, t.amount_minor,
           t.currency, t.fx_rate_scaled, t.base_amount_minor,
           t.base_currency, t.source
    FROM transactions t
    JOIN accounts a ON a.id = t.account_id
    JOIN categories c ON c.id = t.category_id
    LEFT JOIN subcategories s ON s.id = t.subcategory_id
"""


def get_transaction(
    transaction_id: int,
    db_path: str | Path | None = None,
) -> Transaction | None:
    """
    Return one transaction by internal id, or None if missing or deleted.

    Prefer `get_transaction_by_code` anywhere a user or the agent picked
    the record; the id is an implementation detail.
    """
    with finance_db(db_path) as connection:
        row = connection.execute(
            f"{_SELECT} WHERE t.id = ? AND t.deleted_at IS NULL",
            (transaction_id,),
        ).fetchone()

    return Transaction(**dict(row)) if row is not None else None


def get_transaction_by_code(
    code: str,
    db_path: str | Path | None = None,
) -> Transaction | None:
    """
    Return one transaction by design code, or None if missing or deleted.

    Raises `InvalidCodeError` if the string is not a transaction code, so
    a mistyped or wrong-table code fails loudly instead of quietly
    matching nothing.
    """
    normalized = code_for_table(code, "transactions")

    with finance_db(db_path) as connection:
        row = connection.execute(
            f"{_SELECT} WHERE t.code = ? AND t.deleted_at IS NULL",
            (normalized,),
        ).fetchone()

    return Transaction(**dict(row)) if row is not None else None


def list_transactions(
    period_start: date | None = None,
    period_end: date | None = None,
    category: str | None = None,
    account: str | None = None,
    search: str | None = None,
    limit: int = 100,
    offset: int = 0,
    db_path: str | Path | None = None,
) -> TransactionPage:
    """
    List live transactions newest-first, filtered and paginated.

    Date bounds are inclusive and translated to the same half-open
    timestamp range the summary uses, so a listing and a summary over
    the same period always cover exactly the same rows.
    """
    conditions = ["t.deleted_at IS NULL"]
    parameters: list[object] = []

    if period_start is not None:
        conditions.append("t.occurred_at >= ?")
        parameters.append(f"{period_start.isoformat()}T00:00:00")

    if period_end is not None:
        conditions.append("t.occurred_at < ?")
        parameters.append(
            f"{(period_end + timedelta(days=1)).isoformat()}T00:00:00"
        )

    if category:
        conditions.append("c.name = ?")
        parameters.append(category.strip())

    if account:
        conditions.append("a.name = ?")
        parameters.append(account.strip())

    if search:
        conditions.append(
            "(t.note LIKE ? OR t.description LIKE ? OR t.code LIKE ?)"
        )
        pattern = f"%{search.strip()}%"
        parameters.extend([pattern, pattern, pattern.upper()])

    where = " AND ".join(conditions)

    if limit < 1:
        raise FinanceError("limit must be at least 1.")

    if offset < 0:
        raise FinanceError("offset cannot be negative.")

    with finance_db(db_path) as connection:
        total = int(
            connection.execute(
                f"""
                SELECT count(*) AS total
                FROM transactions t
                JOIN accounts a ON a.id = t.account_id
                JOIN categories c ON c.id = t.category_id
                WHERE {where}
                """,
                parameters,
            ).fetchone()["total"]
        )

        rows = connection.execute(
            f"""
            {_SELECT}
            WHERE {where}
            ORDER BY t.occurred_at DESC, t.id DESC
            LIMIT ? OFFSET ?
            """,
            [*parameters, limit, offset],
        ).fetchall()

    return TransactionPage(
        transactions=tuple(Transaction(**dict(row)) for row in rows),
        total=total,
        limit=limit,
        offset=offset,
    )


def get_deleted_transaction_by_code(
    code: str,
    db_path: str | Path | None = None,
) -> Transaction | None:
    """Read a soft-deleted transaction. The live lookup deliberately hides these."""
    normalized = code_for_table(code, "transactions")

    with finance_db(db_path) as connection:
        row = connection.execute(
            f"{_SELECT} WHERE t.code = ? AND t.deleted_at IS NOT NULL",
            (normalized,),
        ).fetchone()

    return Transaction(**dict(row)) if row is not None else None


def list_deleted_transactions(
    limit: int = 20,
    db_path: str | Path | None = None,
) -> list[Transaction]:
    """
    Most recently deleted first, so "undo the last one" is the first row.

    Ordering is by deleted_at rather than occurred_at: what matters here is
    the order things were removed, not the order they happened.
    """
    with finance_db(db_path) as connection:
        rows = connection.execute(
            f"{_SELECT} WHERE t.deleted_at IS NOT NULL "
            "ORDER BY t.deleted_at DESC LIMIT ?",
            (limit,),
        ).fetchall()

    return [Transaction(**dict(row)) for row in rows]


# --- Writing --------------------------------------------------------


def _check_direction(direction: str) -> None:
    if direction not in VALID_DIRECTIONS:
        raise FinanceError(
            f"direction must be one of {VALID_DIRECTIONS}, got {direction!r}."
        )


def _positive_minor_units(amount: Decimal | int | str) -> int:
    amount_minor = to_minor_units(amount)
    if amount_minor <= 0:
        raise FinanceError(
            f"Amount must be greater than zero, got {amount}. "
            "Use direction='expense' or 'income' to indicate the sign."
        )
    return amount_minor


def _base_minor_units(amount_minor: int, currency: str, fx_rate_scaled: int) -> int:
    base_amount_minor = convert_to_base_minor(amount_minor, fx_rate_scaled)
    if base_amount_minor <= 0:
        raise FinanceError(
            f"{format_minor_units(amount_minor)} {currency} is worth less than "
            f"0.01 {BASE_CURRENCY}, the smallest amount that can be stored."
        )
    return base_amount_minor


def insert_transaction(
    connection: sqlite3.Connection,
    *,
    occurred_at: datetime,
    account_id: int,
    category_id: int,
    subcategory_id: int | None,
    note: str | None,
    description: str | None,
    direction: str,
    amount_minor: int,
    currency: str,
    fx_rate_scaled: int,
    base_amount_minor: int,
    source: str,
) -> int:
    """
    Insert one already-validated transaction and return its internal id.

    Takes the caller's connection so an auto debit can record the
    transaction and mark its date as done in a single commit.
    """
    cursor = connection.execute(
        """
        INSERT INTO transactions (
            code, occurred_at, account_id, category_id, subcategory_id,
            note, description, direction, amount_minor, currency,
            fx_rate_scaled, base_amount_minor, base_currency, source
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            next_code(connection, "transactions"),
            occurred_at.isoformat(),
            account_id,
            category_id,
            subcategory_id,
            (note or "").strip() or None,
            (description or "").strip() or None,
            direction,
            amount_minor,
            currency,
            fx_rate_scaled,
            base_amount_minor,
            BASE_CURRENCY,
            source,
        ),
    )
    return int(cursor.lastrowid)


def record_transaction(
    amount: Decimal | int | str,
    category: str,
    currency: str = BASE_CURRENCY,
    direction: str = "expense",
    account: str = DEFAULT_ACCOUNT,
    subcategory: str | None = None,
    occurred_at: datetime | None = None,
    note: str | None = None,
    description: str | None = None,
    source: str = "manual",
    db_path: str | Path | None = None,
) -> Transaction:
    """
    Record one transaction, resolving its exchange rate and base amount.

    `amount` is in the transaction's own currency and must be positive;
    `direction` carries the sign. Pass it as a str or Decimal, never a
    float, so no precision is lost before it reaches the database.
    """
    _check_direction(direction)

    if source not in VALID_SOURCES:
        raise FinanceError(
            f"source must be one of {VALID_SOURCES}, got {source!r}."
        )

    code = normalize_currency(currency)
    amount_minor = _positive_minor_units(amount)
    moment = clock.to_local(occurred_at or clock.local_now())

    # Resolved before opening the write transaction, because auto mode
    # makes a network call and should not hold a database lock.
    fx_rate_scaled = resolve_fx_rate_scaled(code, moment.date(), db_path)
    base_amount_minor = _base_minor_units(amount_minor, code, fx_rate_scaled)

    with finance_db(db_path) as connection:
        # Take the write lock before the next code is read: any page load can
        # be recording an auto debit, and must not pick the same code.
        connection.execute("BEGIN IMMEDIATE")
        account_id = lookup_account_id(connection, account)
        category_id = lookup_category_id(connection, category)

        subcategory_id: int | None = None
        if subcategory:
            subcategory_id = lookup_subcategory_id(
                connection, category_id, category, subcategory
            )

        transaction_id = insert_transaction(
            connection,
            occurred_at=moment,
            account_id=account_id,
            category_id=category_id,
            subcategory_id=subcategory_id,
            note=note,
            description=description,
            direction=direction,
            amount_minor=amount_minor,
            currency=code,
            fx_rate_scaled=fx_rate_scaled,
            base_amount_minor=base_amount_minor,
            source=source,
        )

    stored = get_transaction(transaction_id, db_path)
    if stored is None:
        raise FinanceError("Transaction was inserted but could not be read back.")

    return stored


def update_transaction(
    code: str,
    amount: Decimal | int | str | None = None,
    currency: str | None = None,
    category: str | None = None,
    subcategory: str | None | Unset = UNSET,
    account: str | None = None,
    direction: str | None = None,
    occurred_at: datetime | None = None,
    note: str | None | Unset = UNSET,
    description: str | None | Unset = UNSET,
    db_path: str | Path | None = None,
) -> Transaction:
    """
    Edit a stored transaction, identified by its design code.

    Omitted arguments are left alone. Passing None explicitly to
    `subcategory`, `note`, or `description` clears that field.

    Exchange-rate handling is the subtle part:

    - Editing the amount alone reuses the rate already locked on the row,
      so correcting a typo cannot silently re-rate the transaction at
      today's rate.
    - Changing the currency, or moving the transaction to a different
      date, resolves a fresh rate, because the stored one no longer
      describes the transaction being recorded.

    Neither path is a "re-rate history" feature: a rate *policy* change
    still never touches an existing row.
    """
    normalized = code_for_table(code, "transactions")

    existing = get_transaction_by_code(normalized, db_path)
    if existing is None:
        raise FinanceError(f"No live transaction with code {normalized}.")

    if direction is not None:
        _check_direction(direction)

    new_currency = (
        normalize_currency(currency) if currency is not None else existing.currency
    )

    if occurred_at is not None:
        moment = clock.to_local(occurred_at)
    else:
        moment = datetime.fromisoformat(existing.occurred_at)

    amount_minor = (
        _positive_minor_units(amount) if amount is not None else existing.amount_minor
    )

    date_changed = moment.date() != datetime.fromisoformat(
        existing.occurred_at
    ).date()

    if new_currency != existing.currency or date_changed:
        fx_rate_scaled = resolve_fx_rate_scaled(new_currency, moment.date(), db_path)
    else:
        fx_rate_scaled = existing.fx_rate_scaled

    base_amount_minor = _base_minor_units(amount_minor, new_currency, fx_rate_scaled)

    with finance_db(db_path) as connection:
        stored = connection.execute(
            "SELECT account_id, category_id, subcategory_id FROM transactions "
            "WHERE code = ? AND deleted_at IS NULL",
            (normalized,),
        ).fetchone()
        if stored is None:
            raise FinanceError(f"No live transaction with code {normalized}.")

        # Only a name that changed is looked up, because lookups accept active
        # records only. A transaction must stay editable after its account or
        # category is deactivated.
        account_id, category_id, subcategory_id = stored
        category_name = existing.category

        if account is not None and account.strip() != existing.account:
            account_id = lookup_account_id(connection, account)

        if category is not None and category.strip() != existing.category:
            category_name = category
            new_category_id = lookup_category_id(connection, category)
            # Subcategories belong to exactly one category, so a move drops it.
            if new_category_id != category_id:
                category_id, subcategory_id = new_category_id, None

        if not isinstance(subcategory, Unset):
            if not subcategory:
                subcategory_id = None
            elif subcategory_id is None or subcategory.strip() != existing.subcategory:
                subcategory_id = lookup_subcategory_id(
                    connection, category_id, category_name, subcategory
                )

        connection.execute(
            """
            UPDATE transactions SET
                occurred_at = ?, account_id = ?, category_id = ?,
                subcategory_id = ?, note = ?, description = ?,
                direction = ?, amount_minor = ?, currency = ?,
                fx_rate_scaled = ?, base_amount_minor = ?,
                updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE code = ? AND deleted_at IS NULL
            """,
            (
                moment.isoformat(),
                account_id,
                category_id,
                subcategory_id,
                updated_text(note, existing.note),
                updated_text(description, existing.description),
                direction if direction is not None else existing.direction,
                amount_minor,
                new_currency,
                fx_rate_scaled,
                base_amount_minor,
                normalized,
            ),
        )

    updated = get_transaction_by_code(normalized, db_path)
    if updated is None:
        raise FinanceError(f"{normalized} vanished during the update.")

    return updated


def delete_transaction(
    code: str,
    db_path: str | Path | None = None,
) -> Transaction:
    """
    Soft-delete a transaction, identified by its design code.

    The row stays, so its code is never recycled and historical reports
    that named it remain interpretable. Returns the transaction as it was
    immediately before deletion, so a caller can confirm what went.
    """
    normalized = code_for_table(code, "transactions")

    existing = get_transaction_by_code(normalized, db_path)
    if existing is None:
        raise FinanceError(f"No live transaction with code {normalized}.")

    with finance_db(db_path) as connection:
        connection.execute(
            """
            UPDATE transactions
            SET deleted_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now'),
                updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE code = ? AND deleted_at IS NULL
            """,
            (normalized,),
        )

    return existing


def restore_transaction(
    code: str,
    db_path: str | Path | None = None,
) -> Transaction:
    """
    Undo a soft delete, identified by the transaction's design code.

    `delete_transaction` only sets `deleted_at`, and its own docstring
    promises the record stays recoverable. This is what keeps that promise.
    Clearing the column puts the row back into every total it used to count
    towards, at its original amount and date - nothing is re-derived.
    """
    normalized = code_for_table(code, "transactions")

    if get_transaction_by_code(normalized, db_path) is not None:
        raise FinanceError(f"Transaction {normalized} is not deleted.")

    deleted = get_deleted_transaction_by_code(normalized, db_path)
    if deleted is None:
        raise FinanceError(f"No transaction with code {normalized}.")

    with finance_db(db_path) as connection:
        connection.execute(
            """
            UPDATE transactions
            SET deleted_at = NULL,
                updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE code = ? AND deleted_at IS NOT NULL
            """,
            (normalized,),
        )

    restored = get_transaction_by_code(normalized, db_path)
    if restored is None:
        raise FinanceError(f"Transaction {normalized} could not be restored.")

    return restored
