"""Routes for expenses that record themselves on a schedule."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from src.api.finance.common import AMOUNT_PATTERN, MoneyResponse, money
from src.finance import accounts, auto_debit
from src.finance.fx import BASE_CURRENCY

router = APIRouter()


class AutoDebitResponse(BaseModel):
    """`next_due_on` is null once the deadline (`end_on`) has passed."""

    code: str
    name: str
    amount: MoneyResponse
    account: str
    category: str
    category_emoji: str | None
    subcategory: str | None
    frequency: str
    start_on: str
    end_on: str | None
    next_due_on: str | None
    is_ended: bool
    last_error: str | None


class AutoDebitCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    amount: str = Field(pattern=AMOUNT_PATTERN)
    category: str = Field(min_length=1)
    frequency: Literal["weekly", "monthly", "yearly"]
    start_on: str | None = Field(default=None, description="YYYY-MM-DD. Defaults to today.")
    end_on: str | None = Field(
        default=None, description="Deadline, inclusive. Null runs until removed."
    )
    currency: str = Field(default=BASE_CURRENCY, min_length=3, max_length=3)
    account: str = Field(default=accounts.DEFAULT_ACCOUNT, min_length=1)
    subcategory: str | None = None


class AutoDebitUpdateRequest(BaseModel):
    """
    Omit a field to leave it alone. An explicit null removes the deadline or
    clears the subcategory.
    """

    name: str | None = Field(default=None, min_length=1, max_length=80)
    amount: str | None = Field(default=None, pattern=AMOUNT_PATTERN)
    category: str | None = None
    frequency: Literal["weekly", "monthly", "yearly"] | None = None
    start_on: str | None = None
    end_on: str | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    account: str | None = None
    subcategory: str | None = None


def auto_debit_response(item: auto_debit.AutoDebit) -> AutoDebitResponse:
    return AutoDebitResponse(
        code=item.code,
        name=item.name,
        amount=money(item.amount_minor, item.currency),
        account=item.account,
        category=item.category,
        category_emoji=item.category_emoji,
        subcategory=item.subcategory,
        frequency=item.frequency,
        start_on=item.start_on,
        end_on=item.end_on,
        next_due_on=item.next_due_on,
        is_ended=item.is_ended,
        last_error=item.last_error,
    )


@router.get("/auto-debits", response_model=list[AutoDebitResponse])
def get_auto_debits() -> list[AutoDebitResponse]:
    return [auto_debit_response(item) for item in auto_debit.list_auto_debits()]


@router.post("/auto-debits", response_model=AutoDebitResponse, status_code=201)
def create_auto_debit(request: AutoDebitCreateRequest) -> AutoDebitResponse:
    created = auto_debit.create_auto_debit(**request.model_dump())

    return auto_debit_response(created)


@router.patch("/auto-debits/{code}", response_model=AutoDebitResponse)
def edit_auto_debit(code: str, request: AutoDebitUpdateRequest) -> AutoDebitResponse:
    """Applies from the next debit on; recorded transactions do not change."""
    updated = auto_debit.update_auto_debit(
        code, **request.model_dump(exclude_unset=True)
    )

    return auto_debit_response(updated)


@router.delete("/auto-debits/{code}", response_model=AutoDebitResponse)
def remove_auto_debit(code: str) -> AutoDebitResponse:
    """Stops future debits. Recorded transactions stay, and it can be restored."""
    removed = auto_debit.delete_auto_debit(code)

    return auto_debit_response(removed)


@router.post("/auto-debits/{code}/restore", response_model=AutoDebitResponse)
def restore_one_auto_debit(code: str) -> AutoDebitResponse:
    restored = auto_debit.restore_auto_debit(code)

    return auto_debit_response(restored)
