"""Monthly budgets per category, and the month's income and savings goal."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from src.finance.categories import lookup_category_id
from src.finance.codes import code_for_table, next_code
from src.finance.database import finance_db
from src.finance.errors import FinanceError
from src.finance.money import to_minor_units
from src.finance.summary import month_bounds, summarize
from src.finance.unset import UNSET, Unset, updated_text


@dataclass(frozen=True)
class Budget:
    id: int
    code: str | None
    month: str
    category: str
    category_emoji: str | None
    limit_minor: int


@dataclass(frozen=True)
class BudgetProgress:
    """A budget alongside what has actually been spent against it."""

    budget: Budget
    spent_minor: int

    @property
    def remaining_minor(self) -> int:
        """Negative once the budget is exceeded."""
        return self.budget.limit_minor - self.spent_minor

    @property
    def percent_used(self) -> Decimal:
        return (
            Decimal(self.spent_minor) * 100 / Decimal(self.budget.limit_minor)
        ).quantize(Decimal("0.1"))

    @property
    def is_over(self) -> bool:
        return self.spent_minor > self.budget.limit_minor


@dataclass(frozen=True)
class Goal:
    id: int
    code: str | None
    month: str
    target_income_minor: int | None
    target_savings_minor: int | None
    notes: str | None


def normalize_month(month: date | str) -> str:
    """
    Coerce a month to the stored `YYYY-MM-01` form.

    Accepts a date, `2026-08`, or `2026-08-17`; all mean August 2026. The
    schema's CHECK requires the first of the month, so normalizing here
    keeps that constraint from surfacing as a confusing IntegrityError.
    """
    if isinstance(month, date):
        return month.replace(day=1).isoformat()

    text = month.strip()

    if len(text) == 7:
        text = f"{text}-01"

    try:
        parsed = date.fromisoformat(text)
    except ValueError as error:
        raise FinanceError(
            f"{month!r} is not a month. Use YYYY-MM, such as 2026-08."
        ) from error

    return parsed.replace(day=1).isoformat()


# --- Budgets --------------------------------------------------------

_BUDGET_SELECT = """
    SELECT b.id, b.code, b.month, c.name AS category,
           c.emoji AS category_emoji, b.limit_minor
    FROM budgets b
    JOIN categories c ON c.id = b.category_id
"""


def set_budget(
    month: date | str,
    category: str,
    limit: Decimal | int | str,
    db_path: str | Path | None = None,
) -> Budget:
    """
    Create or replace one category's budget for a month.

    `limit` is a MYR major-unit amount and must be positive. Replacing an
    existing budget keeps its design code, because it is the same budget
    with a new number rather than a different budget.
    """
    stored_month = normalize_month(month)
    limit_minor = to_minor_units(limit)

    if limit_minor <= 0:
        raise FinanceError(f"Budget limit must be greater than zero, got {limit}.")

    with finance_db(db_path) as connection:
        category_id = lookup_category_id(connection, category)

        existing = connection.execute(
            "SELECT id FROM budgets WHERE month = ? AND category_id = ?",
            (stored_month, category_id),
        ).fetchone()

        if existing is None:
            connection.execute(
                """
                INSERT INTO budgets (code, month, category_id, limit_minor)
                VALUES (?, ?, ?, ?)
                """,
                (
                    next_code(connection, "budgets"),
                    stored_month,
                    category_id,
                    limit_minor,
                ),
            )
        else:
            connection.execute(
                """
                UPDATE budgets SET limit_minor = ?,
                    updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                WHERE id = ?
                """,
                (limit_minor, existing["id"]),
            )

        row = connection.execute(
            f"{_BUDGET_SELECT} WHERE b.month = ? AND b.category_id = ?",
            (stored_month, category_id),
        ).fetchone()

    return Budget(**dict(row))


def list_budgets(
    month: date | str,
    db_path: str | Path | None = None,
) -> list[Budget]:
    """Return every budget for a month, ordered by category name."""
    stored_month = normalize_month(month)

    with finance_db(db_path) as connection:
        rows = connection.execute(
            f"{_BUDGET_SELECT} WHERE b.month = ? ORDER BY c.name",
            (stored_month,),
        ).fetchall()

    return [Budget(**dict(row)) for row in rows]


def delete_budget(
    code: str,
    db_path: str | Path | None = None,
) -> Budget:
    """
    Remove a budget outright.

    A budget carries no history worth preserving, so unlike a category
    this is a real delete. Its design code is still never reused: the
    counter in `code_sequences` only moves forward.
    """
    normalized = code_for_table(code, "budgets")

    with finance_db(db_path) as connection:
        row = connection.execute(
            f"{_BUDGET_SELECT} WHERE b.code = ?",
            (normalized,),
        ).fetchone()

        if row is None:
            raise FinanceError(f"No budget with code {normalized}.")

        budget = Budget(**dict(row))
        connection.execute("DELETE FROM budgets WHERE id = ?", (budget.id,))

    return budget


def budget_progress(
    month: date | str,
    db_path: str | Path | None = None,
) -> list[BudgetProgress]:
    """
    Pair each budget with the actual spend in its category that month.

    Spend comes from the same aggregation the dashboard and reports use,
    so a budget widget can never disagree with the category breakdown
    sitting next to it.
    """
    stored_month = normalize_month(month)
    period = date.fromisoformat(stored_month)
    start, end = month_bounds(period.year, period.month)

    summary = summarize(start, end, fill_empty_days=False, db_path=db_path)
    spent_by_category = {
        entry.category.casefold(): entry.expense_minor
        for entry in summary.by_category
    }

    return [
        BudgetProgress(
            budget=budget,
            spent_minor=spent_by_category.get(budget.category.casefold(), 0),
        )
        for budget in list_budgets(stored_month, db_path=db_path)
    ]


# --- Goals ----------------------------------------------------------


def set_goal(
    month: date | str,
    target_income: Decimal | int | str | None = None,
    target_savings: Decimal | int | str | None = None,
    notes: str | None | Unset = UNSET,
    db_path: str | Path | None = None,
) -> Goal:
    """
    Create or replace the income and savings targets for a month.

    Either target may be None, meaning "no target set". Zero is a
    different statement from None and is stored as given.
    """
    stored_month = normalize_month(month)

    income_minor = (
        to_minor_units(target_income) if target_income is not None else None
    )
    savings_minor = (
        to_minor_units(target_savings) if target_savings is not None else None
    )

    for label, value in (
        ("target_income", income_minor),
        ("target_savings", savings_minor),
    ):
        if value is not None and value < 0:
            raise FinanceError(f"{label} cannot be negative.")

    existing = get_goal(stored_month, db_path=db_path)

    with finance_db(db_path) as connection:
        if existing is None:
            connection.execute(
                """
                INSERT INTO goals (
                    code, month, target_income_minor,
                    target_savings_minor, notes
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    next_code(connection, "goals"),
                    stored_month,
                    income_minor,
                    savings_minor,
                    updated_text(notes, None),
                ),
            )
        else:
            connection.execute(
                """
                UPDATE goals SET
                    target_income_minor = ?,
                    target_savings_minor = ?,
                    notes = ?,
                    updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                WHERE month = ?
                """,
                (
                    income_minor
                    if target_income is not None
                    else existing.target_income_minor,
                    savings_minor
                    if target_savings is not None
                    else existing.target_savings_minor,
                    updated_text(notes, existing.notes),
                    stored_month,
                ),
            )

    stored = get_goal(stored_month, db_path=db_path)
    if stored is None:
        raise FinanceError(f"Failed to store the goal for {stored_month}.")

    return stored


def get_goal(
    month: date | str,
    db_path: str | Path | None = None,
) -> Goal | None:
    """Return the goal for a month, or None if none is set."""
    stored_month = normalize_month(month)

    with finance_db(db_path) as connection:
        row = connection.execute(
            """
            SELECT id, code, month, target_income_minor,
                   target_savings_minor, notes
            FROM goals WHERE month = ?
            """,
            (stored_month,),
        ).fetchone()

    if row is None:
        return None

    return Goal(**dict(row))
