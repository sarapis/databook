"""A facility's page (docs/FOLLOWING-EXPANSION-PLAN.md §6d; owner 2026-11-30 "build them", Phase 5).

A facility is a row of City Planning's Facilities Database (`facilitydb`, ji82-xba5, yearly): a park, library,
day care, clinic, senior center, DSNY garage… 34,446 of them, each with an address, BIN, BBL, point, operator and
overseeing agency (`wegov-org-id`). Until now they had no page, only the City Facilities map's layer.

GET /get/facility/{uid}: the record, and the capital projects AT it: those whose mapped point (the capital spine's
`capital_project_geometry` centroid) lies within NEAR_MILES of the facility's point, current ones only (in the
current plan or the Dashboard). ⚠ A centroid stands for the whole project: a long project (a street, a greenway)
can pass a facility with its centroid far away, and a project with no geometry is not found; the page says
"mapped within about 120 m". ⚠ FacDB compiles ~50 sources: a facility that leaves it is "no longer listed",
never "closed".

Public data only; the page is public. An internal failure is a 503 `no-store`, never a cacheable "no data".
"""
from __future__ import annotations

import math
import re

from fastapi import APIRouter
from fastapi.responses import JSONResponse

import logging

from modules.errfmt import exc_str
from postgrex import PostgresModelAsync  # ONE pool per process: test_one_postgres_pool.py

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/get/facility", tags=["Facilities"])

UID = re.compile(r"^[0-9A-Za-z_-]{6,64}$")       # FacDB uids: 32 hex, or a short code (measured: all 34,446 fit)
NEAR_MILES = 0.075                                 # about 120 m
NEAR_MAX = 25
COLUMNS = ("uid, facname, facdomain, facgroup, facsubgrp, factype, address, city, boro, zipcode, latitude, "
           "longitude, bin, bbl, cd, council, schooldist, policeprct, capacity, captype, optype, opname, "
           "overlevel, overagency, overabbrev, datasource, \"wegov-org-id\" AS org_id, \"wegov-org-name\" AS org_name")
NEAR_SQL = (
    "SELECT p.agency_key, p.fms_id, p.description, p.agency_name, p.current_phase, p.forecast_completion, "
    "g.centroid_lat AS lat, g.centroid_lng AS lng FROM capital_project_geometry g "
    "JOIN capital_projects p ON p.agency_key = g.agency_key AND p.fms_id = g.fms_id "
    "WHERE g.centroid_lat BETWEEN $1 AND $2 AND g.centroid_lng BETWEEN $3 AND $4 "
    "AND (p.in_current_plan OR p.in_dashboard)")


def miles_between(lat1, lng1, lat2, lng2) -> float:
    r = 3958.8
    p1, p2 = math.radians(float(lat1)), math.radians(float(lat2))
    dp, dl = p2 - p1, math.radians(float(lng2) - float(lng1))
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def box(lat: float, lng: float, miles: float = NEAR_MILES) -> list:
    """[lat_min, lat_max, lng_min, lng_max] around a point: the index-friendly first cut."""
    dlat = miles / 69.0
    dlng = dlat / max(0.2, math.cos(math.radians(lat)))
    return [lat - dlat, lat + dlat, lng - dlng, lng + dlng]


def nearby(lat: float, lng: float, rows: list, miles: float = NEAR_MILES) -> list:
    """The rows within `miles` of the point, nearest first, each with its distance in metres; at most NEAR_MAX."""
    out = []
    for r in rows:
        if r.get("lat") is None or r.get("lng") is None:
            continue
        d = miles_between(lat, lng, r["lat"], r["lng"])
        if d <= miles:
            out.append({k: r[k] for k in r if k not in ("lat", "lng")} | {"metres": int(round(d * 1609.344))})
    out.sort(key=lambda r: (r["metres"], str(r.get("description") or "")))
    return out[:NEAR_MAX]


def _unavailable(reason: str):
    return JSONResponse({"available": False, "reason": reason}, status_code=503, headers={"Cache-Control": "no-store"})


@router.get("/{uid}", summary="One facility from City Planning's Facilities Database, and the capital projects mapped at it")
async def facility(uid: str):
    if not UID.match(uid or ""):
        return JSONResponse({"available": False, "reason": "Unknown facility."}, status_code=404)
    try:
        out = await PostgresModelAsync.select(f"SELECT {COLUMNS} FROM facilitydb WHERE uid = $1 LIMIT 1", [uid])
        rows = out.get("rows", []) if isinstance(out, dict) else (out or [])
    except Exception as exc:  # noqa: BLE001
        logger.error("[facility] %s unreadable: %s", uid, exc_str(exc))
        return _unavailable("This facility could not be read just now.")
    if not rows:
        return JSONResponse({"available": False, "reason": "Unknown facility."}, status_code=404)
    rec = {k: rows[0][k] for k in rows[0].keys()}
    projects = None
    try:
        lat, lng = float(rec["latitude"]), float(rec["longitude"])
    except (TypeError, ValueError):
        lat = lng = None
    if lat is not None:
        try:
            got = await PostgresModelAsync.select(NEAR_SQL, box(lat, lng))
            projects = nearby(lat, lng, got.get("rows", []) if isinstance(got, dict) else (got or []))
        except Exception as exc:  # noqa: BLE001
            logger.error("[facility] %s capital projects unreadable: %s", uid, exc_str(exc))
            projects = None                       # the page says they could not be read; the record still shows
    return {"available": True, "facility": rec, "capital": projects, "near_metres": int(round(NEAR_MILES * 1609.344))}
