"""GET /get/exams/now: the home page's civil-service band (owner, 2026-10-27): the windows
open today, closing soonest first, and the next to open, from /get/exams' own windows."""
import datetime as dt
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest


def _w(key, start, end):
    return {"exam_key": key, "application_period_start": start + "T00:00:00.000",
            "application_period_end_date": end + "T00:00:00.000"}


@pytest.mark.asyncio
async def test_open_windows_close_soonest_first_and_the_next_ones_follow(client):
    # The endpoint's today is New York's (main._ny_today); the runner's UTC date differs
    # every evening from 20:00 to midnight New York time.
    today = dt.datetime.now(ZoneInfo("America/New_York")).date()
    d = lambda n: (today + dt.timedelta(days=n)).isoformat()    # noqa: E731
    rows = [_w("A", d(-10), d(30)), _w("B", d(-1), d(5)), _w("C", d(-60), d(-1)),
            _w("D", d(20), d(50)), _w("E", d(3), d(40)), _w("F", d(0), d(0))]

    async def windows():
        return {"rows": rows, "as_of": "2026-07-22", "source": "test"}

    with patch("main.get_exam_windows", windows):
        r = await client.get("/get/exams/now?ahead=1")
    data = r.json()
    assert [w["exam_key"] for w in data["open"]] == ["F", "B", "A"], "today counts as open; soonest closing first"
    assert [w["exam_key"] for w in data["ahead"]] == ["E"] and data["ahead_total"] == 2
