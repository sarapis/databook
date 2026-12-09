"""Data Health (/pipeline/health) hid every error on a dataset that was ever ingested, as "stale".
Two errors are recorded independently of an ingest and cleared only by their own success, so an
ingest never makes them stale: a failed metadata poll and post-ingest hooks still owed (review
2026-11-14 M5). They stay an error; anything else ingested since still reads as resolved."""
import asyncio
import os
import re
from datetime import datetime, timedelta, timezone

import pytest

from routers import data_pipeline as dp

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_the_markers_are_the_schedulers_own_words():
    src = open(os.path.join(API, "data_scheduler.py"), encoding="utf-8").read()
    poll = re.search(r'^METADATA_POLL_FAILED = "([^"]+)"', src, re.M).group(1)
    hooks = re.search(r'^HOOKS_PENDING = "([^"]+)"', src, re.M).group(1)
    assert dp.LIVE_ERROR_MARKERS == (poll, hooks)


def _status(monkeypatch, last_error):
    now = datetime.now(timezone.utc)
    row = {"table_name": "t", "display_name": "T", "source_type": "socrata", "is_active": True,
           "last_ingested_at": (now - timedelta(hours=2)).isoformat(), "log_last_ingested": None,
           "last_checked_at": now.isoformat(), "last_source_updated_at": (now - timedelta(days=3)).isoformat(),
           "actual_row_count": 10, "estimated_rows": 10, "last_status": "success", "last_error": last_error,
           "s3_key": None, "category": "x", "refresh_frequency": "daily", "ingestion_mode": "replace"}
    calls = []

    async def _select(sql, *a, **k):
        calls.append(sql)
        return {"rows": [dict(row)] if len(calls) == 1 else []}
    monkeypatch.setattr(dp, "_select", _select)
    out = asyncio.run(dp.data_health())
    body = out if isinstance(out, dict) else __import__("json").loads(out.body)
    rows = [r for k in ("datasets", "rows", "registry") for r in (body.get(k) or [])
            if isinstance(r, dict) and r.get("table_name") == "t"]
    assert rows, sorted(body)
    return rows[0]["status"]


@pytest.mark.parametrize("err", [
    "metadata poll failed: Socrata metadata for abcd-1234 gave no update time",
    "post-ingest hooks failed: x (re-run next cycle)",
])
def test_a_poll_failure_or_owed_hooks_stay_an_error_after_an_ingest(monkeypatch, err):
    assert _status(monkeypatch, err) == "error"


def test_any_other_error_is_still_stale_once_data_was_ingested(monkeypatch):
    assert _status(monkeypatch, "Download failed: HTTP 503") != "error"
