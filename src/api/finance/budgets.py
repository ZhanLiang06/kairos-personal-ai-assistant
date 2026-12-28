"""Routes for monthly budgets and the savings goal."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from src.api.finance.common import AMOUNT_PATTERN, MoneyResponse, money, parse_month
from src.finance import budgets

router = APIRouter()


class BudgetResponse(BaseModel):
    code: str | None
    month: str
    category: str
    category_emoji: str | None
    limit: MoneyResponse
    spent: MoneyResponse
    remaining: MoneyResponse
    percent_used: str
    is_over: bool


class BudgetRequest(BaseModel):
    month: str = Field(description="YYYY-MM or YYYY-MM-DD")
    category: str = Field(min_length=1)
    limit: str = Field(pattern=AMOUNT_PATTERN)


class GoalResponse(BaseModel):
    code: str | None
    month: str
    target_income: MoneyResponse | None
    target_savings: MoneyResponse | None
    notes: str | None


class GoalRequest(BaseModel):
    month: str
    target_income: str | None = Field(default=None, pattern=AMOUNT_PATTERN)
    target_savings: str | None = Field(default=None, pattern=AMOUNT_PATTERN)
    notes: str | None = None


def budget_responses(month: date) -> list[BudgetResponse]:
    return [
        BudgetResponse(
            code=item.budget.code,
            month=item.budget.month,
            category=item.budget.category,
            category_emoji=item.budget.category_emoji,
            limit=money(item.budget.limit_minor),
            spent=money(item.spent_minor),
            remaining=money(item.remaining_minor),
            percent_used=str(item.percent_used),
            is_over=item.is_over,
        )
        for item in budgets.budget_progress(month)
    ]


@router.get("/budgets", response_model=list[BudgetResponse])
def get_budgets(month: str | None = None) -> list[BudgetResponse]:
    return budget_responses(parse_month(month))


@router.put("/budgets", response_model=BudgetResponse)
def put_budget(request: BudgetRequest) -> BudgetResponse:
    stored = budgets.set_budget(request.month, request.category, request.limit)

    month = date.fromisoformat(stored.month)
    for item in budget_responses(month):
        if item.code == stored.code:
            return item

    raise HTTPException(status_code=500, detail="Budget stored but not readable.")


@router.delete("/budgets/{code}")
def remove_budget(code: str) -> dict[str, str]:
    removed = budgets.delete_budget(code)

    return {"code": removed.code or code, "category": removed.category}


def goal_response(goal: budgets.Goal | None) -> GoalResponse | None:
    if goal is None:
        return None

    return GoalResponse(
        code=goal.code,
        month=goal.month,
        target_income=(
            money(goal.target_income_minor)
            if goal.target_income_minor is not None
            else None
        ),
        target_savings=(
            money(goal.target_savings_minor)
            if goal.target_savings_minor is not None
            else None
        ),
        notes=goal.notes,
    )


@router.get("/goals", response_model=GoalResponse | None)
def get_goal(month: str | None = None) -> GoalResponse | None:
    return goal_response(budgets.get_goal(parse_month(month)))


@router.put("/goals", response_model=GoalResponse)
def put_goal(request: GoalRequest) -> GoalResponse:
    supplied = request.model_dump(exclude_unset=True)

    stored = budgets.set_goal(
        request.month,
        target_income=supplied.get("target_income"),
        target_savings=supplied.get("target_savings"),
        **({"notes": supplied["notes"]} if "notes" in supplied else {}),
    )

    response = goal_response(stored)
    assert response is not None

    return response
