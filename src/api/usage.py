"""
Token usage across every user, for the owner's dashboard.

Owner only, and counts only: no chat text, thread titles or thread ids.
The page stays live by refetching whenever the `usage` topic is announced
(src/api/live.py).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from src.auth.context import current_user
from src.auth.users import list_users
from src.usage import store
from src.usage.pricing import PRICES
from src.usage.recorder import running_calls


def require_owner() -> None:
    if not current_user().is_owner:
        raise HTTPException(status_code=403, detail="owner_only")


router = APIRouter(prefix="/api/usage", tags=["usage"], dependencies=[Depends(require_owner)])


@router.get("")
def usage(
    range_: store.Range = Query(default="today", alias="range"),
    user: str | None = None,
    feature: Literal["chat", "image", "title", "finance"] | None = None,
    limit: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    """Everything the dashboard shows, in one snapshot."""
    calls = store.recent_calls(range_, user, feature, limit + 1)
    return {
        "as_of": datetime.now(UTC).isoformat(timespec="milliseconds"),
        "range": range_,
        **store.summary(range_, user, feature),
        "running": running_calls(),
        "calls": calls[:limit],
        "more_calls": len(calls) > limit,
        "users": [
            {"id": account.id, "name": account.display_name, "email": account.email}
            for account in list_users()
        ],
        # Nano-dollars per token is a thousandth of dollars per million tokens.
        "prices": {
            model: {
                "input": price.input / 1000,
                "cached": price.cached / 1000,
                "output": price.output / 1000,
            }
            for model, price in PRICES.items()
        },
    }
