"""The City's day: today's date in New York.

The api image sets no TZ, so `date.today()` there is UTC's date, a day ahead of New York's from
about 7 pm (8 pm in winter): a window closing today left "open now" that evening (review 2026-11-20
L22). Every exam window, application deadline and Post Until is stated in New York's day, so code
comparing against them takes today from here. Dependency-free: tests load it by path.
"""
from __future__ import annotations

import datetime as _dt
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")


def today(now: _dt.datetime | None = None) -> _dt.date:
    """New York's date at `now` (an aware datetime; default: this instant)."""
    return (now or _dt.datetime.now(_dt.timezone.utc)).astimezone(NY).date()
