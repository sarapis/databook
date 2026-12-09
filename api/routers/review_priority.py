"""Review priority: City contracts rated by where a closer look could go. PUBLIC.

Owner decision 2026-10-19: a public, sorted list of contracts worth reviewing, each with a
plain explanation, computed weekly from the City's own records by build_review_priority.py
(the rules: modules/reviewpriority.py). It points to things worth reviewing and never
calls or implies wrongdoing; test_review_priority.py keeps accusatory words out of it.

    GET /oce/review-priority                       the list, highest rating first
    GET /oce/review-priority/contract/{contract_id}  one contract's rating (0 if unrated)
"""
import logging

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from postgrex import PostgresModelAsync
from modules import reviewpriority as rp
from modules import mentions as mn
from modules.errfmt import exc_str

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/oce/review-priority", tags=["Review priority"])

PER_PAGE_MAX = 200


def method() -> dict:
    """The rule, as data: what the page prints under "How the rating works"."""
    return {
        "scale": "100 = one full-weight indicator at its top severity on a contract of $10 million or more",
        "dollar_factor": "1 + log10(dollars / $100,000), kept between 0.5 and 3",
        "indicators": [{"key": k, **v} for k, v in rp.INDICATORS.items()],
        "limits": [{"until": u.isoformat() if u else None, "limit": lim} for u, lim in rp.MWBE_LIMITS],
    }


async def _loaded():
    rows = await PostgresModelAsync.select_safe(
        "SELECT to_regclass('public.review_priority') IS NOT NULL "
        "AND to_regclass('public.review_priority_flag') IS NOT NULL AS ok")
    if not (rows and rows[0].get("ok")):
        return None
    meta = await PostgresModelAsync.select_safe(
        "SELECT computed_at::text AS computed_at, rules_version, contracts_considered, contracts_flagged, "
        "flags::text AS flags FROM review_priority_meta")
    return (meta or [{}])[0]


async def _context(ids: list) -> dict:
    """Accepted context on these contracts (modules/annotate: target `review`, field
    `note`): {contract_id: [{role, body, source_url, reviewed_at}]}. Only what a reviewer
    ACCEPTED; a pending contribution is never read here. No names, only the role."""
    if not ids:
        return {}
    ok = await PostgresModelAsync.select_safe(
        "SELECT to_regclass('public.annotation_overlay') IS NOT NULL AS ok")
    if not (ok and ok[0].get("ok")):
        return {}
    rows = await PostgresModelAsync.select_safe(
        "SELECT target_id, value->>'role' AS role, body, source_url, decided_at::date::text AS reviewed_at "
        "FROM annotation_overlay WHERE target_kind = 'review' AND field = 'note' "
        "AND superseded_at IS NULL AND target_id = ANY($1) ORDER BY decided_at", [ids])
    out: dict = {}
    for r in rows or []:
        out.setdefault(r["target_id"], []).append(
            {"role": r["role"], "body": r["body"], "source_url": r["source_url"], "reviewed_at": r["reviewed_at"]})
    return out


def _mdy(s):
    from datetime import datetime
    try:
        return datetime.strptime(s, "%m/%d/%Y").date() if s else None
    except (TypeError, ValueError):
        return None


async def _mentions(rows: list) -> dict:
    """rows: dicts with contract_id, procurement_method, registration_date, epin.
    {contract_id: [mention...]}: the seed's sources (modules/mentions) and the City Record's
    award notices for each contract's own solicitation number, newest first."""
    out = {r["contract_id"]: mn.for_contract(r["contract_id"], r.get("procurement_method"),
                                             _mdy(r.get("registration_date"))) for r in rows}
    epins = sorted({(r.get("epin") or "").strip() for r in rows if r.get("epin")})
    if epins:
        notices = await PostgresModelAsync.select_safe(
            'SELECT trim("PIN") AS pin, "RequestID", "ShortTitle", start_date_parsed, "TypeOfNoticeDescription" '
            'FROM crol WHERE trim("PIN") = ANY($1) AND "SectionName" = \'Procurement\' '
            'ORDER BY start_date_parsed DESC NULLS LAST', [epins]) or []
        by_pin: dict = {}
        for n in notices:
            by_pin.setdefault(n["pin"], []).append(mn.city_record_entry(n))
        for r in rows:
            out[r["contract_id"]] += by_pin.get((r.get("epin") or "").strip(), [])[:3]
    return out


def _flag_out(f: dict) -> dict:
    info = rp.INDICATORS.get(f["indicator"], {})
    return {"indicator": f["indicator"], "label": info.get("label", f["indicator"]),
            "severity": f["severity"], "reason": f["reason"], "group_id": f.get("group_id")}


@router.get("", summary="Contracts rated by where a closer look could go, highest first")
async def review_priority_list(
    indicator: str = Query("", description="only contracts this indicator fired on"),
    agency_id: str = Query("", description="only this agency's contracts"),
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=PER_PAGE_MAX),
):
    try:
        meta = await _loaded()
        if meta is None:
            return JSONResponse({"available": False, "method": method()})
        where, params = [], []
        if indicator:
            if indicator not in rp.INDICATORS:
                return JSONResponse({"available": True, "error": "unknown indicator", "method": method()}, status_code=400)
            params.append(indicator)
            where.append(f"${len(params)} = ANY(indicators)")
        if agency_id:
            params.append(agency_id)
            where.append(f"agency_id = ${len(params)}")
        clause = ("WHERE " + " AND ".join(where)) if where else ""
        total = (await PostgresModelAsync.select_safe(f"SELECT count(*) AS n FROM review_priority {clause}", params)
                 or [{"n": 0}])[0]["n"]
        params_page = params + [per_page, (page - 1) * per_page]
        items = await PostgresModelAsync.select_safe(
            # ⚠ `*`, not a column list: `epin` and `registration_date` arrive with the job's
            # 2026-10-19 schema, and this router may be deployed before the job re-runs. A
            # missing column then reads as no mentions for the City Record, never a broken list.
            f"SELECT * FROM review_priority {clause} "
            f"ORDER BY score DESC, value DESC NULLS LAST, contract_id "
            f"LIMIT ${len(params) + 1} OFFSET ${len(params) + 2}", params_page) or []
        ids = [i["contract_id"] for i in items]
        flags = await PostgresModelAsync.select_safe(
            "SELECT contract_id, indicator, severity, reason, group_id FROM review_priority_flag "
            "WHERE contract_id = ANY($1) ORDER BY severity DESC", [ids]) if ids else []
        agencies = await PostgresModelAsync.select_safe(
            "SELECT agency_id, max(agency) AS agency, count(*) AS n FROM review_priority "
            "GROUP BY agency_id ORDER BY n DESC")
    except Exception as exc:  # noqa: BLE001 - the whole list is unavailable: an event
        logger.error(f"[review-priority] list failed: {exc_str(exc)}")
        return JSONResponse({"available": False, "method": method()})
    by_id: dict = {}
    for f in flags or []:
        by_id.setdefault(f["contract_id"], []).append(_flag_out(f))
    try:
        context = await _context(ids)
    except Exception as exc:  # noqa: BLE001 - the list stands without its context: a breadcrumb
        logger.warning(f"[review-priority] context unavailable: {exc_str(exc)}")
        context = {}
    try:
        mentions = await _mentions(items)
    except Exception as exc:  # noqa: BLE001 - the list stands without its mentions: a breadcrumb
        logger.warning(f"[review-priority] mentions unavailable: {exc_str(exc)}")
        mentions = {}
    for i in items:
        i["flags"] = by_id.get(i["contract_id"], [])
        i["context"] = context.get(i["contract_id"], [])
        i["mentions"] = mentions.get(i["contract_id"], [])
        i["value"] = float(i["value"]) if i.get("value") is not None else None
        for k in ("epin", "registration_date", "indicators", "computed_at"):
            i.pop(k, None)
    return {"available": True, "computed_at": meta.get("computed_at"), "rules_version": meta.get("rules_version"),
            "considered": meta.get("contracts_considered"), "flagged": meta.get("contracts_flagged"),
            "total": total, "page": page, "per_page": per_page, "items": items,
            "agencies": agencies or [], "method": method()}


@router.get("/contract/{contract_id}", summary="One contract's review priority (0 when nothing fired)")
async def review_priority_contract(contract_id: str):
    try:
        meta = await _loaded()
        if meta is None:
            return JSONResponse({"available": False})
        row = await PostgresModelAsync.select_safe(
            "SELECT contract_id, score FROM review_priority WHERE contract_id = $1", [contract_id])
        # Mentions on EVERY contract, listed or not: a report about it is worth showing
        # on its page whatever its rating.
        cur = await PostgresModelAsync.select_safe(
            "SELECT contract_id, procurement_method, registration_date, epin FROM contracts "
            "WHERE contract_id = $1 ORDER BY current_amount DESC NULLS LAST, award_amount DESC NULLS LAST LIMIT 1",
            [contract_id])
        flags = await PostgresModelAsync.select_safe(
            "SELECT contract_id, indicator, severity, reason, group_id FROM review_priority_flag "
            "WHERE contract_id = $1 ORDER BY severity DESC", [contract_id])
    except Exception as exc:  # noqa: BLE001 - one contract's panel: a breadcrumb, not an event
        logger.warning(f"[review-priority] contract {contract_id} failed: {exc_str(exc)}")
        return JSONResponse({"available": False})
    try:
        context = (await _context([contract_id])).get(contract_id, [])
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[review-priority] context for {contract_id} unavailable: {exc_str(exc)}")
        context = []
    try:
        mentions = (await _mentions(cur or [])).get(contract_id, [])
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[review-priority] mentions for {contract_id} unavailable: {exc_str(exc)}")
        mentions = []
    return {"available": True, "contract_id": contract_id, "score": (row or [{"score": 0}])[0]["score"],
            "flags": [_flag_out(f) for f in flags or []], "context": context, "mentions": mentions,
            "computed_at": meta.get("computed_at")}
