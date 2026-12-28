"""Routes for choosing how each foreign currency is converted."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from src.finance.fx import (
    ExchangeRateSetting,
    get_exchange_rate_setting,
    list_exchange_rate_settings,
    set_exchange_rate_setting,
)

router = APIRouter()


class ExchangeRateResponse(BaseModel):
    currency: str
    mode: str
    manual_rate: str | None
    updated_at: str


class ExchangeRateRequest(BaseModel):
    mode: str = Field(pattern="^(auto|manual)$")
    manual_rate: str | None = None


def _exchange_rate_response(setting: ExchangeRateSetting) -> ExchangeRateResponse:
    return ExchangeRateResponse(
        currency=setting.currency,
        mode=setting.mode,
        manual_rate=str(setting.manual_rate) if setting.manual_rate else None,
        updated_at=setting.updated_at,
    )


@router.get("/exchange-rate-settings", response_model=list[ExchangeRateResponse])
def get_exchange_rates() -> list[ExchangeRateResponse]:
    return [
        _exchange_rate_response(item)
        for item in list_exchange_rate_settings()
    ]


@router.put(
    "/exchange-rate-settings/{currency}", response_model=ExchangeRateResponse
)
def put_exchange_rate(
    currency: str, request: ExchangeRateRequest
) -> ExchangeRateResponse:
    set_exchange_rate_setting(
        currency, request.mode, manual_rate=request.manual_rate
    )

    stored = get_exchange_rate_setting(currency)
    if stored is None:
        raise HTTPException(status_code=500, detail="Setting stored but not readable.")

    return _exchange_rate_response(stored)
