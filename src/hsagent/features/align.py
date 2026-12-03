"""Map UTC timestamps to trading sessions (PROJECT_PLAN.md §7.2, ADR-008).

A timestamp belongs to session t if  close(t-1) <= ts < close(t).
Weekend/holiday posts roll forward to the next session. The calendar comes
from the daily price bars themselves, never hard-coded. Anything at or after
the last known close belongs to a session that has not closed yet and gets
``None``, so it can never feed features for a closed day.
"""

from bisect import bisect_right
from datetime import date, datetime

from hsagent.schemas import PriceBar


def session_calendar(daily: list[PriceBar]) -> list[tuple[date, datetime]]:
    """Sorted unique (session_date, close_utc) pairs from daily bars."""
    cal = {b.session_date: b.ts_utc for b in daily if b.interval == "1d"}
    return sorted(cal.items(), key=lambda x: x[1])


def assign_session(ts: datetime, calendar: list[tuple[date, datetime]]) -> date | None:
    """Session whose close is the first one strictly after ts (None if not closed yet)."""
    closes = [c for _, c in calendar]
    i = bisect_right(closes, ts)
    return calendar[i][0] if i < len(calendar) else None
