"""
Public v1 REST/JSON API for external consumers (e.g. Cloudflare Workers).

Plain HTTPS JSON, server-fetchable, NO OAuth. Public by default; if the env var
DATABOOK_PUBLIC_API_KEY is set, callers must send it in the `X-API-Key` header.
Permissive CORS (Access-Control-Allow-Origin: *) + a 1h response cache, since the
underlying data refreshes daily.

Backed by the same Postgres tables the procurement MCP tools query:
wegov_orgs, contracts, solicitations, expensebudgetonnycopendata.
"""
import os
import re
import time
import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Response, Header
from postgrex import PostgresModelAsync  # ONE pool per process: test_one_postgres_pool.py
from modules import orgfilter, contractgrain, contractkind
from modules import agencyalias  # the ONE owner of "which organisation is this agency string"
from modules import solicitationscope  # "Release Date" is M/D/YYYY TEXT: sort the parsed date

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["Public API v1"])

PUBLIC_BASE = "https://databook.nyc"
# If set, requests must send this value as the `X-API-Key` header; otherwise public.
_API_KEY = os.environ.get("DATABOOK_PUBLIC_API_KEY") or None

_cache: dict = {}
_CACHE_TTL = 3600          # 1 hour (data refreshes daily)
_CACHE_MAX = 2000


def _slugify(name: str) -> str:
    """Match the frontend's Str::slug for /o/{id}-{slug} links."""
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")


def _require_key(x_api_key: Optional[str]):
    if _API_KEY and x_api_key != _API_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")


def _finalize(resp: Response):
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Cache-Control"] = "public, max-age=3600"


def _cache_get(key):
    e = _cache.get(key)
    return e["data"] if e and (time.time() - e["ts"]) < _CACHE_TTL else None


def _cache_put(key, data):
    if len(_cache) >= _CACHE_MAX:
        del _cache[min(_cache, key=lambda k: _cache[k]["ts"])]
    _cache[key] = {"data": data, "ts": time.time()}


def _org_url(agency_id: str, slug: str) -> str:
    return f"{PUBLIC_BASE}/o/{agency_id}-{slug}"


def _like_escape(s: str) -> str:
    """A caller's text as a LITERAL inside an ILIKE pattern (Postgres's escape character is `\\`)."""
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# {org id: [every stored agency string naming it]}, from contracts and solicitations, rebuilt hourly.
_spellings: dict = {"ts": 0.0, "map": {}}


async def _agency_spellings(org_id: int, name: str) -> list:
    """Every `contracts.agency` / `solicitations."Agency"` string that names this organisation,
    upper-cased and trimmed, resolved through `agencyalias.resolve_many` (the one owner).

    ⚠⚠ BY IDENTITY, NEVER THE ORG'S NAME (CLAUDE.md; review 2026-11-14 M15). The summary matched
    `LOWER(TRIM(agency)) = LOWER(TRIM(<org name>))`, and for the agencies PASSPort files under
    another string (OTI's contracts sit under "DEPARTMENT OF INFORMATION TECHNOLOGY AND
    TELECOMMUNICATIONS") that answered `count: 0, committed: 0` for an hour. An organisation no
    stored string resolves to keeps its own name, as before."""
    if time.time() - _spellings["ts"] > _CACHE_TTL:
        rows = await PostgresModelAsync.select_safe(
            "SELECT DISTINCT TRIM(agency) AS a FROM contracts WHERE agency IS NOT NULL AND TRIM(agency) <> '' "
            "UNION SELECT DISTINCT TRIM(\"Agency\") FROM solicitations "
            "WHERE \"Agency\" IS NOT NULL AND TRIM(\"Agency\") <> ''", [])
        stored = [r["a"] for r in rows or [] if r.get("a")]
        omap = await agencyalias.resolve_many(PostgresModelAsync, stored, logger)
        by_org: dict = {}
        for s in stored:
            oid = omap.get(s.strip())
            if oid is not None:
                by_org.setdefault(int(oid), set()).add(s.strip().upper())
        _spellings.update(ts=time.time(), map={k: sorted(v) for k, v in by_org.items()})
    return _spellings["map"].get(int(org_id)) or [(name or "").strip().upper()]


@router.get("/orgs/search", summary="Resolve an agency name/acronym to Databook ids")
async def orgs_search(
    response: Response,
    q: str = Query(..., min_length=1, description="Agency name or acronym, e.g. 'FDNY'"),
    limit: int = Query(20, ge=1, le=50),
    x_api_key: Optional[str] = Header(None),
):
    _require_key(x_api_key)
    _finalize(response)
    # ⚠ ONE normalised term for the cache key AND the query (review 2026-11-14 L16): the key was
    # stripped and the query was not, so `?q=%20fdny` stored [] under the key `?q=FDNY` reads.
    q = q.strip()
    if not q:
        return []
    ck = f"search|{q.lower()}|{limit}"
    cached = _cache_get(ck)
    if cached is not None:
        return cached
    esc = _like_escape(q)   # a LITERAL in the patterns (review 2026-11-14 L28)

    # Match full name OR acronym (alternate_name, e.g. FDNY/DOT/HPD). Rank exact
    # acronym matches, then name prefix, then shortest name.
    # Retired orgs are merged-away duplicates; serving one is a bug (see
    # modules/orgfilter.py).
    live = await orgfilter.live_clause(
        lambda sql: PostgresModelAsync.select_safe(sql, []))
    rows = await PostgresModelAsync.select_safe(
        f"""
        SELECT id, name, type, alternate_name
        FROM wegov_orgs
        WHERE (name ILIKE $1 OR alternate_name ILIKE $1){live}
        ORDER BY (UPPER(COALESCE(alternate_name, '')) = UPPER($3)) DESC,
                 (name ILIKE $2) DESC,
                 length(name) ASC, id
        LIMIT $4
        """,
        [f"%{esc}%", f"{esc}%", q, limit],
    )
    out = []
    for r in rows or []:
        aid, slug = str(r["id"]), _slugify(r["name"])
        out.append({
            "agency_id": aid,
            "slug": slug,
            "name": r["name"],
            "type": r.get("type"),
            "url": _org_url(aid, slug),
        })
    _cache_put(ck, out)
    return out


@router.get("/orgs/{agency_id}/summary", summary="Server-side budget + procurement aggregates")
async def org_summary(
    agency_id: str,
    response: Response,
    x_api_key: Optional[str] = Header(None),
):
    _require_key(x_api_key)
    _finalize(response)
    ck = f"summary|{agency_id}"
    cached = _cache_get(ck)
    if cached is not None:
        return cached

    org = await PostgresModelAsync.select_safe(
        "SELECT id, name, type FROM wegov_orgs WHERE id::text = $1", [agency_id]
    )
    if not org:
        raise HTTPException(status_code=404, detail="Agency not found")
    name = org[0]["name"]
    slug = _slugify(name)

    # ---- Budget (latest adopted fiscal year) -------------------------------
    # ⚠⚠ ONE PUBLICATION, by org id (modules/ombbudget; 2026-10-27). This summed
    # every publication of the newest year in `expensebudgetonnycopendata`, by an
    # ILIKE on the name: the Preliminary, Executive and Adopted snapshots added
    # together (about three times the budget), its "Adopted" column being the PRIOR
    # year's, and "Health" matching two agencies. Now the Adopted stage from
    # build_budget_stages.py's table, the same figure as Checkbook's adopted budget.
    # `total_modified` is no longer served from this table: a stage has no modified
    # figure (Checkbook's is on /oce/budget/agencies); null, never a wrong number.
    budget = {"latest_fy": None, "total_adopted": 0.0, "total_modified": None, "currency": "USD",
              "stage": "Adopted", "publication_date": None,
              "source": "NYC OMB Expense Budget (NYC Open Data mwzb-yiwb), Adopted stage"}
    try:
        brow = await PostgresModelAsync.select_safe(
            """
            SELECT fiscal_year AS fy, publication_date, sum(ps) + sum(otps) AS adopted
            FROM budget_stage_agency
            WHERE org_id = $1 AND stage = 'Adopted'
            GROUP BY fiscal_year, publication_date
            ORDER BY fiscal_year DESC LIMIT 1
            """,
            [str(agency_id)],
        )
        if brow:
            budget["latest_fy"] = brow[0]["fy"]
            budget["publication_date"] = brow[0]["publication_date"]
            budget["total_adopted"] = float(brow[0]["adopted"] or 0)
    except Exception as exc:  # noqa: BLE001
        # ⚠ A failed read is not "$0 adopted" (review 2026-11-14 M4): the figure is null with the
        # reason, and the answer is neither kept here nor cached by a reader (`no-store`).
        logger.warning(f"[public_v1] budget query failed for {name!r}: {exc}")
        budget["total_adopted"] = None
        budget["error"] = "unavailable"

    # ---- Contracts ---------------------------------------------------------
    # ⚠⚠ EACH CONTRACT ONCE; COMMITTED MONEY APART FROM REGISTERED AMOUNTS (audit B2,
    # 2026-10-20). This counted `contracts` rows (one per AMENDMENT) and summed every
    # row's current and award amounts, master agreements' registered amounts included,
    # so OTI's "total_current_amount" carried billions of registered amount and each
    # amendment again. Now over `contractgrain.current_sql()`, registered contracts
    # only (`money_columns`): `committed` is ordinary contracts' current value,
    # `registered_amount` the masters' figure, stated apart and never added to it.
    # `total_current_amount` stays as an alias of `committed` for existing callers;
    # `total_award_amount` (a sum of amendment rows' awards) is gone.
    cur = contractgrain.current_sql()
    master = contractkind.sql_is_master("contract_id")
    reg, val = contractgrain.REGISTERED, contractgrain.VALUE
    # Every spelling of this organisation (review 2026-11-14 M15), never its name alone.
    spellings = await _agency_spellings(org[0]["id"], name)
    agency_match = "UPPER(TRIM(agency)) = ANY($1::text[])"
    crow = await PostgresModelAsync.select_safe(
        f"SELECT {contractgrain.money_columns(master)} FROM ({cur}) c WHERE {agency_match}",
        [spellings],
    )
    top_vendors = await PostgresModelAsync.select_safe(
        f"""SELECT vendor_name AS name,
                   COALESCE(SUM({val}) FILTER (WHERE {reg} AND NOT {master}), 0) AS total
            FROM ({cur}) c
            WHERE {agency_match}
              AND vendor_name IS NOT NULL AND vendor_name <> ''
            GROUP BY vendor_name
            HAVING SUM({val}) FILTER (WHERE {reg} AND NOT {master}) > 0
            ORDER BY total DESC, vendor_name LIMIT 5""",
        [spellings],
    )
    # Committed money by the CALENDAR year each contract starts (the key's old name,
    # `fy`, is kept; it was never a fiscal year, and never spending).
    fy_spend = await PostgresModelAsync.select_safe(
        f"""SELECT EXTRACT(YEAR FROM TO_DATE(start_date, 'MM/DD/YYYY'))::INT AS fy,
                   COALESCE(SUM({val}) FILTER (WHERE {reg} AND NOT {master}), 0) AS total
            FROM ({cur}) c
            WHERE {agency_match}
              AND start_date ~ '^[0-9]{{2}}/[0-9]{{2}}/[0-9]{{4}}$'
            GROUP BY 1 ORDER BY fy""",
        [spellings],
    )
    c0 = crow[0] if crow else {}
    committed = float(c0.get("committed") or 0)
    contracts = {
        # Registered contracts, each once (masters included); the two money figures
        # below each name the set they cover.
        "count": int(c0.get("contract_count") or 0),
        "committed": committed,
        "committed_count": int(c0.get("contract_count") or 0) - int(c0.get("ceiling_count") or 0),
        "registered_amount": float(c0.get("ceiling") or 0),
        "registered_amount_count": int(c0.get("ceiling_count") or 0),
        "total_current_amount": committed,
        "top_vendors": [{"name": r["name"], "total": float(r["total"] or 0)} for r in (top_vendors or [])],
        "fy_spend": [{"fy": r["fy"], "total": float(r["total"] or 0)} for r in (fy_spend or []) if r.get("fy") and float(r["total"] or 0) > 0],
    }

    # ---- Solicitations -----------------------------------------------------
    open_row = await PostgresModelAsync.select_safe(
        """SELECT COUNT(*) AS c FROM solicitations
           WHERE UPPER(TRIM("Agency")) = ANY($1::text[]) AND "RFx Status" ILIKE 'Released'""",
        [spellings],
    )
    recent = await PostgresModelAsync.select_safe(
        f"""SELECT "EPIN" AS epin, "Procurement Name" AS procurement_name,
                  "Due Date" AS due_date, "RFx Status" AS rfx_status
           FROM solicitations WHERE UPPER(TRIM("Agency")) = ANY($1::text[])
           ORDER BY {solicitationscope.sql_date('"Release Date"')} DESC NULLS LAST, ctid LIMIT 5""",
        [spellings],
    )
    solicitations = {
        "open_count": (open_row[0]["c"] if open_row else 0),
        "recent": [{
            "epin": r["epin"],
            "procurement_name": r["procurement_name"],
            "due_date": r["due_date"],
            "rfx_status": r["rfx_status"],
            "url": f"{PUBLIC_BASE}/procurement/solicitation/{r['epin']}",
        } for r in (recent or [])],
    }

    result = {
        "agency_id": str(org[0]["id"]),
        "name": name,
        "slug": slug,
        "url": _org_url(str(org[0]["id"]), slug),
        # Canonical agency procurement section (orgSection uses the -highlights suffix).
        "procurement_url": f"{PUBLIC_BASE}/o/{org[0]['id']}-{slug}/procurement-highlights",
        "budget": budget,
        "contracts": contracts,
        "solicitations": solicitations,
    }
    if budget.get("error"):
        response.headers["Cache-Control"] = "no-store"     # a part failed: kept nowhere (M4)
        return result
    _cache_put(ck, result)
    return result
