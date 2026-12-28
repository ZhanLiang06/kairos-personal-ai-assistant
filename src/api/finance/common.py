"""What every finance route shares: money on the wire, and errors as status codes."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import InvalidOperation

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict

from src.core import clock
from src.finance.budgets import normalize_month
from src.finance.codes import InvalidCodeError
from src.finance.errors import (
    FinanceError,
    UnknownAccountError,
    UnknownCategoryError,
    UnknownSubcategoryError,
)
from src.finance.fx import BASE_CURRENCY, FxRateUnavailableError
from src.finance.money import format_minor_units, from_minor_units

# An amount as typed by a person: digits with an optional decimal part.
# Kept as a string all the way into `money.py`, which parses it with
# Decimal.
AMOUNT_PATTERN = r"^-?\d{1,12}(\.\d{1,4})?$"


class RecordResponse(BaseModel):
    """A response read straight from a stored record: `X.model_validate(record)`."""

    model_config = ConfigDict(from_attributes=True)


class MoneyResponse(BaseModel):
    """
    One money value, sent three ways.

    `minor` is authoritative. `decimal` is a string so no client can
    parse it into a float by accident, and `display` is ready to render.
    """

    minor: int
    decimal: str
    display: str
    currency: str = BASE_CURRENCY


def money(minor_units: int, currency: str = BASE_CURRENCY) -> MoneyResponse:
    return MoneyResponse(
        minor=minor_units,
        decimal=str(from_minor_units(minor_units)),
        display=format_minor_units(minor_units),
        currency=currency,
    )


def translate_errors() -> Iterator[None]:
    """
    Turn an error from the finance module into a status code, for every route.

    The messages already list the valid options, so they are passed on as
    they are rather than replaced with something vaguer.
    """
    try:
        yield
    except InvalidCodeError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except (UnknownAccountError, UnknownCategoryError, UnknownSubcategoryError) as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except FxRateUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except (FinanceError, ValueError, InvalidOperation) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


def parse_month(month: str | None) -> date:
    """Resolve a `YYYY-MM` query parameter, defaulting to the current month."""
    if month is None:
        return clock.local_now().date().replace(day=1)
    return date.fromisoformat(normalize_month(month))
