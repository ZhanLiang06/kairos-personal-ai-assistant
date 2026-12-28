"""Routes that report on a whole period: totals, commentary, and the dashboard."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from src.api.finance.auto_debits import AutoDebitResponse, get_auto_debits
from src.api.finance.budgets import BudgetResponse, GoalResponse, budget_responses, goal_response
from src.api.finance.categories import (
    AccountResponse,
    CategoryResponse,
    SubcategoryResponse,
    get_accounts,
    get_categories,
    get_subcategories,
)
from src.api.finance.common import MoneyResponse, money, parse_month
from src.api.finance.transactions import TransactionResponse, to_transaction_response
from src.finance import budgets, summary, transactions

router = APIRouter()


class CategoryTotalResponse(BaseModel):
    category: str
    emoji: str | None
    expense: MoneyResponse
    income: MoneyResponse
    transaction_count: int


class SubcategoryTotalResponse(BaseModel):
    category: str
    subcategory: str | None
    expense: MoneyResponse
    income: MoneyResponse
    transaction_count: int


class DailyTotalResponse(BaseModel):
    day: str
    expense: MoneyResponse
    income: MoneyResponse
    transaction_count: int


class SummaryResponse(BaseModel):
    period_start: str
    period_end: str
    day_count: int
    base_currency: str
    total_expense: MoneyResponse
    total_income: MoneyResponse
    net: MoneyResponse
    average_daily_expense: MoneyResponse
    transaction_count: int
    by_category: list[CategoryTotalResponse]
    by_subcategory: list[SubcategoryTotalResponse]
    daily_totals: list[DailyTotalResponse]


def to_summary_response(period: summary.PeriodSummary) -> SummaryResponse:
    return SummaryResponse(
        period_start=period.period_start.isoformat(),
        period_end=period.period_end.isoformat(),
        day_count=period.day_count,
        base_currency=period.base_currency,
        total_expense=money(period.total_expense_minor),
        total_income=money(period.total_income_minor),
        net=money(period.net_minor),
        average_daily_expense=money(period.average_daily_expense_minor),
        transaction_count=period.transaction_count,
        by_category=[
            CategoryTotalResponse(
                category=entry.category,
                emoji=entry.emoji,
                expense=money(entry.expense_minor),
                income=money(entry.income_minor),
                transaction_count=entry.transaction_count,
            )
            for entry in period.by_category
        ],
        by_subcategory=[
            SubcategoryTotalResponse(
                category=entry.category,
                subcategory=entry.subcategory,
                expense=money(entry.expense_minor),
                income=money(entry.income_minor),
                transaction_count=entry.transaction_count,
            )
            for entry in period.by_subcategory
        ],
        daily_totals=[
            DailyTotalResponse(
                day=entry.day.isoformat(),
                expense=money(entry.expense_minor),
                income=money(entry.income_minor),
                transaction_count=entry.transaction_count,
            )
            for entry in period.daily_totals
        ],
    )


class ComparisonResponse(BaseModel):
    previous_start: str
    previous_end: str
    previous_expense: MoneyResponse
    expense_delta: MoneyResponse
    expense_change_percent: str | None


class ExplainRequest(BaseModel):
    month: str | None = None
    start: date | None = None
    end: date | None = None


class ExplainResponse(BaseModel):
    """
    Narrated commentary plus the exact figures it was written from.

    `figures` is returned alongside the prose so the caller can always
    show the numbers, and so a reader can check the narration against
    its own source. `narrated` is False when the model was unavailable
    and `commentary` therefore holds the raw figures instead.
    """

    period_start: str
    period_end: str
    commentary: str
    figures: str
    narrated: bool


class OverviewResponse(BaseModel):
    """
    Everything the dashboard needs for one month, in a single call.

    The page would otherwise fire five requests on load and again after
    every edit; the widgets must agree with each other, and one snapshot
    guarantees that.
    """

    month: str
    summary: SummaryResponse
    comparison: ComparisonResponse
    budgets: list[BudgetResponse]
    goal: GoalResponse | None
    auto_debits: list[AutoDebitResponse]
    categories: list[CategoryResponse]
    subcategories: list[SubcategoryResponse]
    accounts: list[AccountResponse]
    recent: list[TransactionResponse]


@router.get("/summary", response_model=SummaryResponse)
def get_summary(
    start: date | None = None,
    end: date | None = None,
    month: str | None = None,
) -> SummaryResponse:
    """
    Aggregate a period. Supply either `month`, or both `start` and `end`.

    With nothing supplied it reports the current month.
    """
    if start is not None and end is not None:
        if end < start:
            raise HTTPException(status_code=400, detail="end is before start.")
        period = summary.summarize(start, end)
    else:
        first = parse_month(month)
        period = summary.month_summary(first.year, first.month)

    return to_summary_response(period)


@router.post("/explain", response_model=ExplainResponse)
def explain_period(request: ExplainRequest) -> ExplainResponse:
    """
    Narrate a period in plain prose, on demand.

    Deliberately a POST and deliberately not part of /overview: it costs
    a model call, so it happens only when the user asks for it. The
    widgets stay live and free.

    The model never sees the database. It receives the same formatted
    text `format_period_summary` gives the agent, and every figure it may
    use is already in that text.
    """
    if request.start is not None and request.end is not None:
        if request.end < request.start:
            raise HTTPException(status_code=400, detail="end is before start.")
        period = summary.summarize(request.start, request.end, fill_empty_days=False)
    else:
        first = parse_month(request.month)
        start, end = summary.month_bounds(first.year, first.month)
        period = summary.summarize(start, end, fill_empty_days=False)

    figures = summary.format_period_summary(period)

    # Imported here so the finance API does not pull in the model stack
    # unless narration is actually requested.
    from src.finance.commentary import narrate_period_summary

    commentary, narrated = narrate_period_summary(figures)

    return ExplainResponse(
        period_start=period.period_start.isoformat(),
        period_end=period.period_end.isoformat(),
        commentary=commentary,
        figures=figures,
        narrated=narrated,
    )


@router.get("/overview", response_model=OverviewResponse)
def get_overview(month: str | None = None) -> OverviewResponse:
    """One snapshot powering the whole dashboard for a month."""
    first = parse_month(month)

    comparison = summary.month_over_month(first.year, first.month)
    period = comparison.current
    previous = comparison.previous

    recent = transactions.list_transactions(
        period_start=period.period_start,
        period_end=period.period_end,
        limit=50,
    )

    return OverviewResponse(
        month=first.strftime("%Y-%m"),
        summary=to_summary_response(period),
        comparison=ComparisonResponse(
            previous_start=previous.period_start.isoformat(),
            previous_end=previous.period_end.isoformat(),
            previous_expense=money(previous.total_expense_minor),
            expense_delta=money(comparison.expense_delta_minor),
            expense_change_percent=(
                str(comparison.expense_change_percent)
                if comparison.expense_change_percent is not None
                else None
            ),
        ),
        budgets=budget_responses(first),
        goal=goal_response(budgets.get_goal(first)),
        auto_debits=get_auto_debits(),
        categories=get_categories(),
        subcategories=get_subcategories(),
        accounts=get_accounts(),
        recent=[to_transaction_response(item) for item in recent.transactions],
    )
