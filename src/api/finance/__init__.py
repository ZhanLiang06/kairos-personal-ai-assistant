"""
Finance HTTP endpoints for the dashboard.

Every route delegates to `src.finance` and issues no SQL of its own, so the
browser and the agent cannot drift apart on validation, FX resolution, or
money arithmetic.

Money crosses this boundary as integer minor units plus a preformatted
display string, never as a JSON number. A JSON number is an IEEE double
by the time most clients see it, and 0.1 + 0.2 is exactly the class of
bug the whole finance module is built to avoid. Amounts arriving from
the browser are strings for the same reason.
"""

from fastapi import APIRouter, Depends

from src.api.finance import auto_debits, budgets, categories, exchange_rates, overview, transactions
from src.api.finance.common import translate_errors
from src.finance import auto_debit
from src.live import notify


def _record_due_auto_debits() -> None:
    if auto_debit.post_due():
        # This may be a GET, which the change middleware does not announce.
        notify("finance")


# Every route first records the auto debits that have come due, so whatever it
# returns already includes them.
router = APIRouter(
    prefix="/api/finance",
    tags=["finance"],
    dependencies=[Depends(translate_errors), Depends(_record_due_auto_debits)],
)
router.include_router(categories.router)
router.include_router(transactions.router)
router.include_router(budgets.router)
router.include_router(auto_debits.router)
router.include_router(exchange_rates.router)
router.include_router(overview.router)
