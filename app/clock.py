"""One clock for all business logic (rule R24).

now_ist() returns, in order of priority:
1. a runtime override (tests: fixed; demo controls "fake time": runs on from the time set,
   so events keep their order on stage),
2. FAKE_NOW from .env,
3. the real time in Asia/Kolkata.
"""

import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.config import settings

IST = ZoneInfo("Asia/Kolkata")

_override: datetime | None = None
_ticking_since: float | None = None  # monotonic time when a ticking override was set


def _as_ist(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=IST)
    return value.astimezone(IST)


def set_fake_now(value: datetime | None, ticking: bool = False) -> None:
    """Set or clear the runtime fake time. ticking: the clock runs on from value."""
    global _override, _ticking_since
    _override = _as_ist(value) if value is not None else None
    _ticking_since = time.monotonic() if ticking and value is not None else None


def fake_now_active() -> bool:
    return _override is not None or bool(settings.FAKE_NOW)


def now_ist() -> datetime:
    if _override is not None:
        if _ticking_since is not None:
            return _override + timedelta(seconds=time.monotonic() - _ticking_since)
        return _override
    if settings.FAKE_NOW:
        return _as_ist(datetime.fromisoformat(settings.FAKE_NOW))
    return datetime.now(IST)


def today_ist() -> date:
    return now_ist().date()
