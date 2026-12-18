"""One clock for all business logic (rule R24).

now_ist() returns, in order of priority:
1. a runtime override (tests, demo controls "fake time"),
2. FAKE_NOW from .env,
3. the real time in Asia/Kolkata.
"""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.config import settings

IST = ZoneInfo("Asia/Kolkata")

_override: datetime | None = None


def _as_ist(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=IST)
    return value.astimezone(IST)


def set_fake_now(value: datetime | None) -> None:
    """Set or clear the runtime fake time."""
    global _override
    _override = _as_ist(value) if value is not None else None


def fake_now_active() -> bool:
    return _override is not None or bool(settings.FAKE_NOW)


def now_ist() -> datetime:
    if _override is not None:
        return _override
    if settings.FAKE_NOW:
        return _as_ist(datetime.fromisoformat(settings.FAKE_NOW))
    return datetime.now(IST)


def today_ist() -> date:
    return now_ist().date()
