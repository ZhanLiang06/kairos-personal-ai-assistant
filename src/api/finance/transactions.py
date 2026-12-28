"""Routes for listing, recording, editing, deleting and restoring transactions."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from src.api.finance.common import AMOUNT_PATTERN, MoneyResponse, money
from src.finance import accounts, transactions
from src.finance.fx import BASE_CURRENCY
from src.finance.money import unscale_rate

router = APIRouter()


class TransactionResponse(BaseModel):
    code: str | None
    occurred_at: str
    account: str
    category: str
    subcategory: str | None
    note: str | None
    description: str | None
    direction: str
    amount: MoneyResponse
    base_amount: MoneyResponse
    fx_rate: str
    source: str


def to_transaction_response(
    transaction: transactions.Transaction,
) -> TransactionResponse:
    return TransactionResponse(
        code=transaction.code,
        occurred_at=transaction.occurred_at,
        account=transaction.account,
        category=transaction.category,
        subcategory=transaction.subcategory,
        note=transaction.note,
        description=transaction.description,
        direction=transaction.direction,
        amount=money(transaction.amount_minor, transaction.currency),
        base_amount=money(transaction.base_amount_minor, transaction.base_currency),
        fx_rate=str(unscale_rate(transaction.fx_rate_scaled)),
        source=transaction.source,
    )


class TransactionPageResponse(BaseModel):
    transactions: list[TransactionResponse]
    total: int
    limit: int
    offset: int
    has_more: bool


class TransactionCreateRequest(BaseModel):
    amount: str = Field(pattern=AMOUNT_PATTERN, description="Major units, e.g. 12.34")
    category: str = Field(min_length=1)
    currency: str = Field(default=BASE_CURRENCY, min_length=3, max_length=3)
    direction: str = Field(default="expense")
    account: str = Field(default=accounts.DEFAULT_ACCOUNT, min_length=1)
    subcategory: str | None = None
    occurred_at: str | None = Field(
        default=None,
        description="Naive local time, e.g. 2026-08-13T21:02:21. Defaults to now.",
    )
    note: str | None = None
    description: str | None = None


class TransactionUpdateRequest(BaseModel):
    """
    Every field is optional. Omitting one leaves it alone; sending null
    for a nullable field clears it.
    """

    amount: str | None = Field(default=None, pattern=AMOUNT_PATTERN)
    category: str | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    direction: str | None = None
    account: str | None = None
    subcategory: str | None = None
    occurred_at: str | None = None
    note: str | None = None
    description: str | None = None


def _parse_moment(value: str | None) -> datetime | None:
    if value is None:
        return None

    try:
        return datetime.fromisoformat(value)
    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=f"{value!r} is not an ISO 8601 date-time.",
        ) from error


@router.get("/transactions", response_model=TransactionPageResponse)
def get_transactions(
    start: date | None = None,
    end: date | None = None,
    category: str | None = None,
    account: str | None = None,
    search: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> TransactionPageResponse:
    page = transactions.list_transactions(
        period_start=start,
        period_end=end,
        category=category,
        account=account,
        search=search,
        limit=limit,
        offset=offset,
    )

    return TransactionPageResponse(
        transactions=[to_transaction_response(item) for item in page.transactions],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        has_more=page.has_more,
    )


@router.post("/transactions", response_model=TransactionResponse, status_code=201)
def create_transaction(request: TransactionCreateRequest) -> TransactionResponse:
    created = transactions.record_transaction(
        amount=request.amount,
        category=request.category,
        currency=request.currency,
        direction=request.direction,
        account=request.account,
        subcategory=request.subcategory,
        occurred_at=_parse_moment(request.occurred_at),
        note=request.note,
        description=request.description,
        source="manual",
    )

    return to_transaction_response(created)


@router.get("/transactions/deleted", response_model=list[TransactionResponse])
def get_deleted_transactions(
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[TransactionResponse]:
    """
    Recently deleted transactions, newest removal first.

    Declared before /transactions/{code} so the literal path wins the match:
    otherwise "deleted" would be read as a transaction code.
    """
    return [to_transaction_response(item) for item in transactions.list_deleted_transactions(limit)]


@router.post("/transactions/{code}/restore", response_model=TransactionResponse)
def restore_one_transaction(code: str) -> TransactionResponse:
    """Undo a soft delete. Returns the transaction as it is once restored."""
    restored = transactions.restore_transaction(code)

    return to_transaction_response(restored)


@router.get("/transactions/{code}", response_model=TransactionResponse)
def get_one_transaction(code: str) -> TransactionResponse:
    found = transactions.get_transaction_by_code(code)

    if found is None:
        raise HTTPException(status_code=404, detail=f"No transaction {code}.")

    return to_transaction_response(found)


@router.patch("/transactions/{code}", response_model=TransactionResponse)
def edit_transaction(
    code: str,
    request: TransactionUpdateRequest,
) -> TransactionResponse:
    # Distinguishing "absent" from "explicitly null" is the whole reason
    # this goes through model_fields_set rather than reading attributes.
    supplied = request.model_dump(exclude_unset=True)
    optional: dict[str, Any] = {}

    for field in ("subcategory", "note", "description"):
        if field in supplied:
            optional[field] = supplied[field]

    updated = transactions.update_transaction(
        code,
        amount=supplied.get("amount"),
        currency=supplied.get("currency"),
        category=supplied.get("category"),
        account=supplied.get("account"),
        direction=supplied.get("direction"),
        occurred_at=_parse_moment(supplied.get("occurred_at")),
        **optional,
    )

    return to_transaction_response(updated)


@router.delete("/transactions/{code}", response_model=TransactionResponse)
def remove_transaction(code: str) -> TransactionResponse:
    """Soft delete. Returns the transaction as it was, so the UI can confirm."""
    removed = transactions.delete_transaction(code)

    return to_transaction_response(removed)
