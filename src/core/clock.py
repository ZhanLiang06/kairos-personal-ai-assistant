"""The time in Malaysia, where Kairos and its users are."""

from datetime import UTC, datetime, timedelta, timezone

DEFAULT_TIMEZONE = "Asia/Kuala_Lumpur"

# A fixed offset, because Windows ships no timezone database and Malaysia has
# no daylight saving.
LOCAL_ZONE = timezone(timedelta(hours=8))


def utc_now() -> str:
    """The current UTC time as an ISO 8601 string."""
    return datetime.now(UTC).isoformat()


def local_now() -> datetime:
    """
    The current Malaysia wall-clock time, without a timezone.

    Naive on purpose: the ledger stores times the way a receipt shows them.
    """
    return to_local(datetime.now(LOCAL_ZONE))


def to_local(moment: datetime) -> datetime:
    """`moment` as Malaysia wall-clock time. One without a timezone already is."""
    if moment.tzinfo is not None:
        moment = moment.astimezone(LOCAL_ZONE).replace(tzinfo=None)
    return moment.replace(microsecond=0)
