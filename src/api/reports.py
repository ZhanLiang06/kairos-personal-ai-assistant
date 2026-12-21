"""
The signed-in user's scheduled finance report settings, and a test send.

Mounted under `/api/finance/reports`. Unlike other finance writes these do
not announce the `finance` live-sync topic (see `src/api/live.py`): they are
not ledger data, and the skin sync writes them on every theme switch.
"""

from __future__ import annotations

import threading
import time
from datetime import date

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from src.auth.context import current_user
from src.finance import report_store
from src.finance.report_runner import send_report
from src.finance.reports import latest_period
from src.notify import mailer
from src.userspace import current_scope

router = APIRouter(prefix="/api/finance/reports", tags=["reports"])

TEST_COOLDOWN_SECONDS = 30
_last_test: dict[str, float] = {}
_test_lock = threading.Lock()


class DeliveryResponse(BaseModel):
    period_start: str
    period_end: str
    status: str
    error: str | None
    attempted_at: str
    sent_at: str | None


class ReportSettingsResponse(BaseModel):
    weekly_enabled: bool
    monthly_enabled: bool
    email_enabled: bool
    skin: str
    mode: str
    email_to: str
    email_available: bool
    last: dict[str, DeliveryResponse]


class ReportSettingsRequest(BaseModel):
    weekly_enabled: bool | None = None
    monthly_enabled: bool | None = None
    email_enabled: bool | None = None
    skin: str | None = None
    mode: str | None = None


class TestSendResponse(BaseModel):
    sent_to: str
    period_start: str
    period_end: str


def _response() -> ReportSettingsResponse:
    settings = report_store.get_settings()
    last = report_store.latest_deliveries()
    return ReportSettingsResponse(
        weekly_enabled=settings.weekly_enabled,
        monthly_enabled=settings.monthly_enabled,
        email_enabled=settings.email_enabled,
        skin=settings.skin,
        mode=settings.mode,
        email_to=current_user().email,
        email_available=mailer.email_available(),
        last={
            kind: DeliveryResponse(
                period_start=item.period_start,
                period_end=item.period_end,
                status=item.status,
                error=item.error,
                attempted_at=item.attempted_at,
                sent_at=item.sent_at,
            )
            for kind, item in last.items()
        },
    )


@router.get("", response_model=ReportSettingsResponse)
def get_report_settings() -> ReportSettingsResponse:
    return _response()


@router.put("", response_model=ReportSettingsResponse)
def put_report_settings(request: ReportSettingsRequest) -> ReportSettingsResponse:
    try:
        report_store.update_settings(**request.model_dump(exclude_unset=True))
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return _response()


@router.post("/test", response_model=TestSendResponse)
def send_test_report() -> TestSendResponse:
    """Email the latest weekly report to the signed-in user now, marked as a test."""
    user = current_user()

    if not mailer.email_available():
        raise HTTPException(status_code=503, detail="Email is not set up on the server yet.")

    with _test_lock:
        now = time.monotonic()
        last = _last_test.get(user.id)
        if last is not None and now - last < TEST_COOLDOWN_SECONDS:
            wait = int(TEST_COOLDOWN_SECONDS - (now - last)) + 1
            raise HTTPException(status_code=429, detail=f"Wait {wait}s before sending another test.")
        _last_test[user.id] = now

    period = latest_period("weekly", date.today())
    try:
        send_report(user, "weekly", period, db_path=current_scope().finance_db, test=True)
    except Exception as error:
        raise HTTPException(status_code=502, detail=mailer.describe_error(error)) from error

    return TestSendResponse(sent_to=user.email, period_start=period[0].isoformat(), period_end=period[1].isoformat())
