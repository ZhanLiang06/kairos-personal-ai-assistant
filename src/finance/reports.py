"""
The weekly and monthly finance reports: which period is due, and what goes in one.

Every figure comes from `summary` and `service`, the same code behind the
Finance page, so a report can never disagree with the dashboard. The only
model output is the opening summary and the closing analysis from
`analyze_period`. The model is given the finished figures and the period's
transactions, and is forbidden from doing arithmetic of its own.

The report holds money as integer minor units; renderers format them with
`format_minor_units`, so no renderer does sums of its own.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Literal

from src.core.settings import DEFAULT_FRONTEND_URL, get_settings
from src.finance import summary
from src.finance.budgets import budget_progress, get_goal
from src.finance.money import format_minor_units
from src.finance.transactions import list_transactions

ReportKind = Literal["weekly", "monthly"]
KINDS: tuple[ReportKind, ...] = ("weekly", "monthly")

TOP_CATEGORIES = 5

# Transactions handed to the model with the figures. A month rarely has more;
# past this the figures alone carry the analysis.
MAX_FACT_TRANSACTIONS = 250

# How long after a period ends its report may still go out. The runner fires
# daily; this lets a run missed while the PC was off be made up, without
# sending a stale report to someone who switched reports on weeks later.
CATCH_UP_DAYS: dict[ReportKind, int] = {"weekly": 3, "monthly": 5}


# --- Periods --------------------------------------------------------


def last_completed_week(today: date) -> tuple[date, date]:
    """The most recent Monday-to-Sunday week that has fully ended."""
    this_monday = today - timedelta(days=today.weekday())
    return summary.week_bounds(this_monday - timedelta(days=7))


def last_completed_month(today: date) -> tuple[date, date]:
    """The most recent calendar month that has fully ended."""
    last_day_previous = today.replace(day=1) - timedelta(days=1)
    return summary.month_bounds(last_day_previous.year, last_day_previous.month)


def latest_period(kind: ReportKind, today: date) -> tuple[date, date]:
    return last_completed_week(today) if kind == "weekly" else last_completed_month(today)


def is_due(kind: ReportKind, period_end: date, today: date) -> bool:
    """Whether `today` is inside the window in which this period's report may go out."""
    days_since_end = (today - period_end).days
    return 1 <= days_since_end <= CATCH_UP_DAYS[kind]


# --- The report -----------------------------------------------------


@dataclass(frozen=True)
class CategoryLine:
    name: str
    emoji: str | None
    expense_minor: int
    transaction_count: int
    share_percent: Decimal  # of the period's total expense, 0-100, one decimal


@dataclass(frozen=True)
class SubcategoryLine:
    category: str
    name: str | None
    expense_minor: int
    transaction_count: int


@dataclass(frozen=True)
class BudgetLine:
    category: str
    emoji: str | None
    spent_minor: int
    limit_minor: int
    percent_used: Decimal

    @property
    def over(self) -> bool:
        return self.spent_minor > self.limit_minor


@dataclass(frozen=True)
class GoalLine:
    target_income_minor: int | None
    target_savings_minor: int | None
    actual_income_minor: int
    actual_savings_minor: int  # the month's net: income minus expense


@dataclass(frozen=True)
class FinanceReport:
    kind: ReportKind
    period_start: date
    period_end: date
    currency: str

    total_expense_minor: int
    total_income_minor: int
    net_minor: int
    transaction_count: int
    average_daily_expense_minor: int

    previous_expense_minor: int
    expense_change_percent: Decimal | None  # None when the previous period had no spend

    daily: tuple[tuple[date, int], ...]  # (day, expense) for every day of the period
    previous_daily: tuple[tuple[date, int], ...]  # the previous period, for comparison
    top_categories: tuple[CategoryLine, ...]
    all_categories: tuple[CategoryLine, ...]
    subcategories: tuple[SubcategoryLine, ...]
    budgets: tuple[BudgetLine, ...]  # monthly only
    goal: GoalLine | None  # monthly only

    summary: str  # AI: opens the report
    analysis: tuple[str, ...]  # AI: closes it, a few short points
    narrated: bool  # whether the model produced the two above
    link: str | None

    @property
    def title(self) -> str:
        return "Weekly report" if self.kind == "weekly" else "Monthly report"

    @property
    def period_label(self) -> str:
        """`14–20 Dec 2026`, `28 Dec 2026 – 3 Jan 2027` or `December 2026`."""
        start, end = self.period_start, self.period_end
        if self.kind == "monthly":
            return start.strftime("%B %Y")
        if start.year != end.year:
            return f"{start.day} {start:%b %Y} – {end.day} {end:%b %Y}"
        if start.month != end.month:
            return f"{start.day} {start:%b} – {end.day} {end:%b %Y}"
        return f"{start.day}–{end.day} {end:%b %Y}"

    @property
    def previous_label(self) -> str:
        return "last week" if self.kind == "weekly" else "last month"

    @property
    def is_empty(self) -> bool:
        return self.transaction_count == 0


def _percent(part: int, whole: int) -> Decimal:
    if whole <= 0:
        return Decimal("0.0")
    value = Decimal(part) * 100 / Decimal(whole)
    return value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def frontend_link(path: str = "/finance") -> str | None:
    # The same default the Google Calendar redirect uses (src/api/integrations.py).
    base = get_settings().kairos_frontend_url.rstrip("/") or DEFAULT_FRONTEND_URL
    return f"{base}{path}"


def build_report(
    kind: ReportKind,
    period_start: date,
    period_end: date,
    db_path: str | Path | None = None,
    narrate: bool = True,
) -> FinanceReport:
    """Gather one period's report from the ledger at `db_path`."""
    if kind == "monthly":
        comparison = summary.month_over_month(period_start.year, period_start.month, db_path=db_path)
    else:
        comparison = summary.compare_to_previous_period(period_start, period_end, db_path=db_path)

    current, previous = comparison.current, comparison.previous
    total = current.total_expense_minor

    spending = [entry for entry in current.by_category if entry.expense_minor > 0]
    categories = tuple(
        CategoryLine(
            name=entry.category,
            emoji=entry.emoji,
            expense_minor=entry.expense_minor,
            transaction_count=entry.transaction_count,
            share_percent=_percent(entry.expense_minor, total),
        )
        for entry in spending
    )
    subcategories = tuple(
        SubcategoryLine(
            category=entry.category,
            name=entry.subcategory,
            expense_minor=entry.expense_minor,
            transaction_count=entry.transaction_count,
        )
        for entry in current.by_subcategory
        if entry.expense_minor > 0
    )

    budgets: tuple[BudgetLine, ...] = ()
    goal: GoalLine | None = None
    if kind == "monthly":
        budgets = tuple(
            BudgetLine(
                category=item.budget.category,
                emoji=item.budget.category_emoji,
                spent_minor=item.spent_minor,
                limit_minor=item.budget.limit_minor,
                percent_used=_percent(item.spent_minor, item.budget.limit_minor),
            )
            for item in budget_progress(period_start, db_path=db_path)
        )
        stored_goal = get_goal(period_start, db_path=db_path)
        if stored_goal is not None and (
            stored_goal.target_income_minor is not None
            or stored_goal.target_savings_minor is not None
        ):
            goal = GoalLine(
                target_income_minor=stored_goal.target_income_minor,
                target_savings_minor=stored_goal.target_savings_minor,
                actual_income_minor=current.total_income_minor,
                actual_savings_minor=current.net_minor,
            )

    report = FinanceReport(
        kind=kind,
        period_start=period_start,
        period_end=period_end,
        currency=current.base_currency,
        total_expense_minor=total,
        total_income_minor=current.total_income_minor,
        net_minor=current.net_minor,
        transaction_count=current.transaction_count,
        average_daily_expense_minor=current.average_daily_expense_minor,
        previous_expense_minor=previous.total_expense_minor,
        expense_change_percent=comparison.expense_change_percent,
        daily=tuple((entry.day, entry.expense_minor) for entry in current.daily_totals),
        previous_daily=tuple((entry.day, entry.expense_minor) for entry in previous.daily_totals),
        top_categories=categories[:TOP_CATEGORIES],
        all_categories=categories,
        subcategories=subcategories,
        budgets=budgets,
        goal=goal,
        summary="",
        analysis=(),
        narrated=False,
        link=frontend_link(),
    )

    if not narrate or report.is_empty:
        return report

    # Imported here so building a report without AI text (tests, dry runs,
    # previews) never loads the model stack.
    from dataclasses import replace

    from src.finance.commentary import analyze_period

    ai_summary, analysis, narrated = analyze_period(report_facts(report, db_path))
    return replace(report, summary=ai_summary, analysis=analysis, narrated=narrated)


def report_facts(report: FinanceReport, db_path: str | Path | None = None) -> str:
    """
    Everything the model may use, as finished text: the period's figures,
    comparisons, breakdowns, budgets, daily totals and its transactions.

    Every number is formatted here, so the model has something to quote for
    any figure it wants and no reason to calculate one.
    """
    money = lambda minor: f"{report.currency} {format_minor_units(minor)}"  # noqa: E731
    lines = [
        f"Report: {report.kind}, {report.period_label} "
        f"({report.period_start.isoformat()} to {report.period_end.isoformat()})",
        f"Total expense: {money(report.total_expense_minor)}",
        f"Total income: {money(report.total_income_minor)}",
        f"Net: {money(report.net_minor)}",
        f"Transactions: {report.transaction_count}",
        f"Average expense per day: {money(report.average_daily_expense_minor)}",
        f"Expense {report.previous_label}: {money(report.previous_expense_minor)}",
    ]
    if report.expense_change_percent is not None:
        lines.append(f"Change vs {report.previous_label}: {report.expense_change_percent:+}%")
    else:
        lines.append(f"Change vs {report.previous_label}: no spending {report.previous_label}")

    if report.all_categories:
        lines += ["", "Expense by category (share of total, transactions):"]
        for line in report.all_categories:
            lines.append(f"  {line.name}: {money(line.expense_minor)} ({line.share_percent}%, {line.transaction_count})")
    if report.subcategories:
        lines += ["", "Expense by subcategory:"]
        for line in report.subcategories:
            lines.append(f"  {line.category} / {line.name or '(none)'}: {money(line.expense_minor)} ({line.transaction_count})")
    if report.budgets:
        lines += ["", "Budgets:"]
        for line in report.budgets:
            state = "over budget" if line.over else "within budget"
            lines.append(
                f"  {line.category}: spent {money(line.spent_minor)} of {money(line.limit_minor)} "
                f"({line.percent_used}% used, {state})"
            )
    if report.goal:
        goal = report.goal
        if goal.target_income_minor is not None:
            lines.append(f"Income goal: {money(goal.target_income_minor)}; actual {money(goal.actual_income_minor)}")
        if goal.target_savings_minor is not None:
            lines.append(f"Savings goal: {money(goal.target_savings_minor)}; actual net {money(goal.actual_savings_minor)}")

    lines += ["", "Expense by day:"]
    for day, minor in report.daily:
        lines.append(f"  {day.isoformat()} {day:%a}: {money(minor)}")

    page = list_transactions(
        period_start=report.period_start,
        period_end=report.period_end,
        limit=MAX_FACT_TRANSACTIONS,
        db_path=db_path,
    )
    if page.transactions:
        lines += ["", "Transactions (date, direction, category / subcategory, amount, note):"]
        for item in page.transactions:
            note = " ".join(filter(None, [item.note, item.description]))[:80]
            lines.append(
                f"  {item.occurred_at[:16]} {item.direction} {item.category}"
                f"{' / ' + item.subcategory if item.subcategory else ''}: "
                f"{report.currency} {format_minor_units(item.base_amount_minor)}"
                f"{' - ' + note if note else ''}"
            )
        if page.total > len(page.transactions):
            lines.append(f"  ({page.total - len(page.transactions)} more not listed)")

    return "\n".join(lines)
