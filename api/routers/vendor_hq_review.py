"""Where a Digital Services vendor is headquartered: the review queue's API.

A person holding the `vendor-review` grant (or admin) decides, at
/admin/vendor-hq, where a vendor the research job was unsure about is
headquartered. The decision is LIVE: it is a row in `vendor_hq_review`, which
`/oce/digital-reform/vendor-locations` reads on every call (modules/vendorhq
.resolve puts it first), so no CSV edit and no deploy.

THE QUEUE (owner, 2026-10-02): a vendor whose research row is grounded AND has a
reason in `vendorhq.flag_reasons` (low/medium confidence, or a state or country
that differs from PASSPort's), AND has no decision yet. Two more sections: the
vendors the hand-edit CSV already corrects (a decision then wins over the CSV),
and the vendors already decided (editable).

THE DECISIONS: `research` and `passport` FREEZE the values resolved at decision
time, so a later research run cannot silently change what a person decided;
`custom` takes the reviewer's own location (validated server-side, the map's
vocabulary); `undetermined` takes the vendor out of the queue and keeps today's
best guess. Every change is appended to `vendor_hq_review_log`, which is never
updated or deleted.

⚠ AUTH mirrors /admin/orgs exactly (routers/org_admin.gate): the machine
credential (the app's service token, or the X-API-Key header, never a query
parameter), then the signed-in person's grant. ⚠ The prefix is /admin/, NEVER
/oce/: main.py's Cache-Control middleware marks every /oce/ GET public for 600s
and Cloudflare caches it, which would publish the evidence and serve a stale
queue.
"""
from __future__ import annotations

import json
import os
import sys

from fastapi import APIRouter, Body, HTTPException, Request

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'modules'))

try:
    import dbcreds
    import vendorhq
except ImportError:                                     # pragma: no cover
    from modules import dbcreds
    from modules import vendorhq

from routers.org_admin import actor_of, gate

import asyncpg

from config import Config

router = APIRouter(prefix="/admin/vendor-hq", tags=["Vendor HQ review (admin)"])

ROLE = "vendor-review"

# Fields a client may send. Anything else is a 400, never a silent no-op
# (org_admin's invariant 5).
FIELDS = ("decision", "company_city", "company_state", "company_country",
          "parent_country", "note", "source_url", "actor")

DDL = f"""
CREATE TABLE IF NOT EXISTS vendor_hq_review (
    key             TEXT        PRIMARY KEY,
    vendor_name     TEXT        NOT NULL,
    decision        TEXT        NOT NULL CHECK (decision IN ({", ".join("'" + d + "'" for d in vendorhq.DECISIONS)})),
    company_city    TEXT,
    company_state   TEXT,
    company_country TEXT,
    parent_country  TEXT,
    note            TEXT,
    source_url      TEXT,
    decided_by      TEXT        NOT NULL,
    decided_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS vendor_hq_review_log (
    id                BIGSERIAL   PRIMARY KEY,
    key               TEXT        NOT NULL,
    vendor_name       TEXT        NOT NULL,
    decision          TEXT        NOT NULL,
    company_city      TEXT,
    company_state     TEXT,
    company_country   TEXT,
    parent_country    TEXT,
    note              TEXT,
    source_url        TEXT,
    previous_decision TEXT,
    decided_by        TEXT        NOT NULL,
    decided_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS vendor_hq_review_log_key_idx ON vendor_hq_review_log (key, decided_at DESC)
"""

_READY = False


async def _gate(request: Request):
    """org_admin.gate with the vendor-review role, and NO query-string key.

    ⚠ `modules.apikey` still accepts `?api_key=` from legacy callers (with a
    warning), but uvicorn logs the request line, so that form writes the secret to
    the container log. These routes are new and have no legacy caller: refuse it
    outright, before the key is even compared.
    """
    if "api_key" in request.query_params:
        raise HTTPException(400, "send the machine key in the X-API-Key header, never in the query string")
    return await gate(request, ROLE)


async def _conn():
    return await asyncpg.connect(**dbcreds.settings(Config.db))


async def _ensure_tables(conn):
    """Create both tables on first use: idempotent inline DDL, the
    wegov_orgs_audit precedent (org_admin._ensure_audit_table). Neither is a
    pipeline table, so nothing DROP+RENAMEs them and their index lives here."""
    global _READY
    if _READY:
        return
    for stmt in [s.strip() for s in DDL.split(";") if s.strip()]:
        await conn.execute(stmt)
    _READY = True


async def _rows():
    """The page's own vendors, with the evidence (routers/oce owns the resolution)."""
    from routers import oce
    return await oce._vendor_location_rows(evidence=True)


def _sources(v):
    s = v
    if isinstance(s, str):
        try:
            s = json.loads(s)
        except ValueError:
            return []
    return [{"title": (x.get("title") or "")[:200], "uri": x.get("uri") or ""}
            for x in (s or []) if isinstance(x, dict) and (x.get("uri") or "").startswith(("http://", "https://"))]


def _item(v) -> dict:
    """One vendor as the review page shows it: the resolved location and every input."""
    r = v.get("research")
    research = None
    if r:
        research = {k: r.get(k) for k in (
            "company_city", "company_state", "company_country", "is_subsidiary", "parent_name",
            "parent_city", "parent_country", "confidence", "note", "passport_city",
            "passport_state", "passport_country", "model")}
        research["sources"] = _sources(r.get("sources"))
        research["checked_at"] = str(r.get("checked_at") or "") or None
    rv = v.get("review")
    review = None
    if rv:
        review = {k: rv.get(k) for k in (
            "decision", "company_city", "company_state", "company_country", "parent_country",
            "note", "source_url", "decided_by")}
        review["decided_at"] = str(rv.get("decided_at") or "") or None
    return {
        "key": v["key"], "vendor_id": v.get("vendor_id"), "vendor_name": v["vendor_name"],
        "contracts": v["contracts"], "committed": v["committed"], "ceiling": v["ceiling"],
        "resolved": {k: v.get(k) for k in ("source", "city", "state", "country", "parent_country")},
        "flags": vendorhq.flag_reasons(r),
        "research": research,
        "passport": vendorhq.passport_location(v.get("passport")),
        "passport_raw": {k: (v.get("passport") or {}).get(k) for k in ("city", "state", "country")}
        if v.get("passport") else None,
        "curated": v.get("curated"),
        "review": review,
    }


def sections(rows) -> dict:
    """Split the page's vendors into the queue, the CSV-corrected and the decided.

    The queue: grounded research with a flag reason, no decision, no hand edit.
    Largest committed money first, so the decisions that move the map most come first.
    """
    queue, curated, decided = [], [], []
    for v in rows:
        it = _item(v)
        if it["review"]:
            decided.append(it)
        elif it["curated"]:
            curated.append(it)
        elif it["research"] and it["flags"]:
            queue.append(it)
    order = lambda it: (-(it["committed"] + it["ceiling"]), it["vendor_name"])
    queue.sort(key=order)
    curated.sort(key=order)
    decided.sort(key=lambda it: it["review"].get("decided_at") or "", reverse=True)
    return {"queue": queue, "curated": curated, "decided": decided}


# =============================================================================
# read
# =============================================================================

@router.get("", summary="The vendor HQ review queue, with its evidence")
async def get_queue(request: Request):
    await _gate(request)
    rows = await _rows()
    if rows is None:
        return {"available": False, "queue": [], "curated": [], "decided": []}
    out = sections(rows)
    return {
        "available": True,
        **out,
        "counts": {k: len(v) for k, v in out.items()},
        "vendors": len(rows),
        "vocabulary": {"states": sorted(vendorhq.MAP_STATES), "countries": list(vendorhq.COUNTRIES),
                       "decisions": list(vendorhq.DECISIONS)},
    }


@router.get("/{key}/log", summary="Every decision ever made on one vendor")
async def get_log(key: str, request: Request):
    await _gate(request)
    if not vendorhq.valid_key(key):
        raise HTTPException(400, "key is a PASSPort supplier id or name:<A-Z0-9>")
    conn = await _conn()
    try:
        await _ensure_tables(conn)
        rows = await conn.fetch(
            "SELECT decision, company_city, company_state, company_country, parent_country, note, "
            "source_url, previous_decision, decided_by, decided_at FROM vendor_hq_review_log "
            "WHERE key = $1 ORDER BY decided_at DESC, id DESC LIMIT 200", key)
    finally:
        await conn.close()
    return {"key": key, "log": [{**dict(r), "decided_at": str(r["decided_at"])} for r in rows]}


# =============================================================================
# write
# =============================================================================

def decision_values(v, payload) -> dict:
    """The row a decision stores, or ValueError. Pure, so the rules are testable."""
    decision = (payload.get("decision") or "").strip() if isinstance(payload.get("decision"), str) else ""
    if decision not in vendorhq.DECISIONS:
        raise ValueError(f"decision must be one of {list(vendorhq.DECISIONS)}")
    loc = {"company_city": None, "company_state": None, "company_country": None,
           "parent_country": None}
    if decision == "research":
        found = vendorhq.research_location(v.get("research"))
        if not found:
            raise ValueError("this vendor has no grounded research to accept")
        loc = found
    elif decision == "passport":
        found = vendorhq.passport_location(v.get("passport"))
        if not found:
            raise ValueError("this vendor has no PASSPort address with a country to accept")
        loc = found
    elif decision == "custom":
        loc = vendorhq.custom_location(payload)
    note, url = vendorhq.note_and_url(payload, note_required=decision in ("custom", "undetermined"))
    return {"decision": decision, **loc, "note": note, "source_url": url}


@router.post("/{key}/decision", summary="Decide where one vendor is headquartered")
async def decide(key: str, request: Request, payload: dict = Body(...)):
    user, person = await _gate(request)
    unknown = [k for k in payload if k not in FIELDS]
    if unknown:
        raise HTTPException(400, f"unknown field(s) {unknown}; accepted: {list(FIELDS)}")
    if not vendorhq.valid_key(key):
        raise HTTPException(400, "key is a PASSPort supplier id or name:<A-Z0-9>")
    actor = actor_of(user, person, payload)
    if not actor:
        raise HTTPException(400, "no actor on the request; refusing an unattributed decision")

    rows = await _rows()
    v = next((r for r in (rows or []) if r["key"] == key), None)
    if v is None:
        raise HTTPException(404, f"{key} is not a vendor on the Digital Services Vendors page")
    try:
        row = decision_values(v, payload)
    except ValueError as exc:
        raise HTTPException(400, str(exc))

    previous = (v.get("review") or {}).get("decision")
    cols = ("company_city", "company_state", "company_country", "parent_country", "note", "source_url")
    vals = [row[c] for c in cols]
    conn = await _conn()
    try:
        await _ensure_tables(conn)
        # ⚠ One transaction: the decision and its log line land together, or neither.
        async with conn.transaction():
            await conn.execute(
                "INSERT INTO vendor_hq_review (key, vendor_name, decision, company_city, company_state, "
                "company_country, parent_country, note, source_url, decided_by, decided_at) "
                "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10, now()) "
                "ON CONFLICT (key) DO UPDATE SET vendor_name=EXCLUDED.vendor_name, "
                "decision=EXCLUDED.decision, company_city=EXCLUDED.company_city, "
                "company_state=EXCLUDED.company_state, company_country=EXCLUDED.company_country, "
                "parent_country=EXCLUDED.parent_country, note=EXCLUDED.note, "
                "source_url=EXCLUDED.source_url, decided_by=EXCLUDED.decided_by, decided_at=now()",
                key, v["vendor_name"], row["decision"], *vals, actor)
            await conn.execute(
                "INSERT INTO vendor_hq_review_log (key, vendor_name, decision, company_city, "
                "company_state, company_country, parent_country, note, source_url, "
                "previous_decision, decided_by) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)",
                key, v["vendor_name"], row["decision"], *vals, previous, actor)
    finally:
        await conn.close()

    reviews = {key: row}
    resolved = vendorhq.resolve(key, vendorhq.norm_name(v["vendor_name"]), reviews,
                                {key: v["curated"]} if v.get("curated") else {},
                                {key: v["research"]} if v.get("research") else {},
                                {vendorhq.norm_name(v["vendor_name"]): v["passport"]} if v.get("passport") else {})
    return {"ok": True, "key": key, "decision": row["decision"], "previous": previous,
            "actor": actor, "resolved": resolved,
            "note": "live on the public map within about 10 minutes (Cloudflare holds /oce/* 600s)"}
