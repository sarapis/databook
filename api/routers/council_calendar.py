"""The Council's hearings as a calendar to subscribe to (docs/FOLLOWING-EXPANSION-PLAN.md §8.4, Phase 6).

GET /get/council/hearings.ics            every hearing
GET /get/council/hearings.ics?committee=Committee on Housing and Buildings
GET /get/council/hearings.ics?bill=Int 0994-2024    the hearings with that bill on the agenda

Read from `council_hearings` (modules/councilhearings, loaded with the bills four times a day): upcoming hearings
and those held in the last ICS_BEHIND_DAYS. Public business, public calendar: no person, no token. A deferred
hearing stays in, marked STATUS:CANCELLED, so a subscriber's copy updates. An internal failure is a 503
`no-store`, never an empty calendar a calendar app would keep (CLAUDE.md, API code rules).
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse, Response

from modules import councilhearings as ch
from modules import datetext
from modules.errfmt import exc_str
from postgrex import PostgresModelAsync  # ONE pool per process: test_one_postgres_pool.py

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/get/council", tags=["Council"])

_COMMITTEE = re.compile(r"^(Committee|Subcommittee) on [A-Za-z ,'&()/.-]{2,120}$|^City Council$")
_BILL = re.compile(r"^\s*int\.?\s*(?:no\.?\s*)?(\d{1,4})\s*-\s*(\d{4})\s*$", re.I)
ROWS_SQL = ("SELECT event_id, body_name, starts_at, location, status, comment, legistar_url, matters, last_modified "
            "FROM council_hearings WHERE starts_at >= $1")
SYNC_SQL = "SELECT mirror_synced_at FROM council_legislation_sync ORDER BY id DESC LIMIT 1"


def _site() -> str:
    return (os.environ.get("SITE_PUBLIC_BASE") or ch.SITE).rstrip("/")


@router.get("/hearings.ics", summary="NYC Council hearings as an iCalendar feed: all, one committee's, or one bill's")
async def hearings_ics(committee: str = Query("", max_length=140), bill: str = Query("", max_length=40)):
    committee = re.sub(r"\s+", " ", committee).strip()
    sql, args, name, fname = ROWS_SQL, [dt.datetime.now(ch.NY) - dt.timedelta(days=ch.ICS_BEHIND_DAYS)], "NYC Council hearings", "nyc-council-hearings"
    if committee:
        if not _COMMITTEE.match(committee):
            return JSONResponse({"error": "Unknown committee."}, status_code=404)
        sql += " AND body_name = $2"
        args.append(committee)
        name, fname = f"NYC Council: {committee}", "nyc-council-" + re.sub(r"[^a-z0-9]+", "-", committee.lower()).strip("-")
    elif bill:
        m = _BILL.match(bill)
        if not m:
            return JSONResponse({"error": "That is not a Council bill number (for example Int 0994-2024)."}, status_code=404)
        file = f"Int {int(m.group(1)):04d}-{m.group(2)}"
        sql += " AND matters @> $2::jsonb"
        args.append(json.dumps([{"file": file}]))
        name, fname = f"NYC Council hearings on {file}", "nyc-council-" + file.lower().replace(" ", "-")
    try:
        out = await PostgresModelAsync.select(sql + " ORDER BY starts_at", args)
        rows = out.get("rows", []) if isinstance(out, dict) else (out or [])
        sync = await PostgresModelAsync.select(SYNC_SQL, [])
        srows = sync.get("rows", []) if isinstance(sync, dict) else (sync or [])
    except Exception as exc:  # noqa: BLE001
        logger.error("[council calendar] unreadable: %s", exc_str(exc))
        return JSONResponse({"error": "The Council calendar could not be read just now."}, status_code=503,
                            headers={"Cache-Control": "no-store"})
    if committee and not rows:
        return JSONResponse({"error": "No hearing of that committee in the last 90 days or ahead."}, status_code=404)
    hearings = []
    for r in rows:
        r = {k: r[k] for k in r.keys()}
        if isinstance(r["matters"], str):
            r["matters"] = json.loads(r["matters"])
        hearings.append(r)
    synced = ch.as_datetime(srows[0]["mirror_synced_at"]) if srows and srows[0]["mirror_synced_at"] else None
    # a reader's date (the calendar entry's description): datetext's one format, New York time (owner, 2026-12-04)
    synced_text = (datetext.date_time(synced if synced.tzinfo else synced.replace(tzinfo=dt.timezone.utc)) + " New York"
                   if isinstance(synced, dt.datetime) else None)
    body = ch.calendar(hearings, name=name, stamp=dt.datetime.now(dt.timezone.utc), page_url=f"{_site()}/council",
                       synced=synced_text)
    return Response(body, media_type="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": f'inline; filename="{fname}.ics"', "Cache-Control": "public, max-age=1800"})
