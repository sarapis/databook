"""`/oce/opportunities`: one list of contracts up for renewal and upcoming technology
solicitations (docs/OPPORTUNITIES-PLAN.md §5 step 2). modules/opportunities.py owns
every rule; this router only gathers the inputs from their owners and caches the result.

- Renewals: the Renewal Review Queue's rows, from `oce.get_digital_reform_all` (the very
  call the contract page and the Workspace make, so it shares their cached computation).
- Upcoming: `oce.get_upcoming_tech_solicitations("tech")`.
- Links: READ from `opportunity_link`, which build_opportunity_links.py writes daily.
  ⚠ Never computed here (test_opportunities.py): a link is a judgement with evidence,
  stored so it can be reviewed, and matching 46 × 1,229 on a request is no place for one.

Edge-cached like every /oce endpoint (main.py's Cache-Control). In process, the built
entry list is cached ONCE (keyed on the day and the scope modes, never on a filter),
so a crawler varying parameters cannot multiply the work: filters and sorts run over
the cached list.
"""
from __future__ import annotations

import asyncio
import datetime
import json
import logging
import time

from fastapi import APIRouter

import asyncpg

from modules import opportunities as opp
from modules import agencyalias, assessmentunit, dbcreds, digitalscope, licenseclass, procmethod
from modules.errfmt import exc_str
from postgrex import PostgresModelAsync
from config import Config

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/oce", tags=["Procurement (OCE)"])

CACHE_TTL_S = 1800
QUEUE_PAGE = 1000
_cache: dict = {}
_task: dict = {}


async def renewal_rows() -> tuple:
    """(rows, count): every row of the Renewal Review Queue at its default filters."""
    from routers import oce
    rows, page = [], 1
    while True:
        payload = await oce.get_digital_reform_all(expiring_page=page, expiring_limit=QUEUE_PAGE,
                                                   contract_limit=1, vendor_limit=1)
        q = (payload or {}).get("expiring") or {}
        got = q.get("contracts") or []
        rows += got
        count = (q.get("summary") or {}).get("count")
        if not got or len(rows) >= int(q.get("total") or 0):
            return rows, count
        page += 1


async def _rows(sql, params=None, what=""):
    try:
        return await PostgresModelAsync.select_safe(sql, params or []) or []
    except Exception as exc:  # noqa: BLE001
        # One part of the entries degrades (no product lines, candidates or links); the
        # list still serves, and `parts` in the payload says which part is missing.
        logger.warning(f"[opportunities] {what} unavailable: {exc_str(exc)}")
        return None


async def _assessments(keys, families) -> dict:
    """Each entry's open-source candidates and AI-coding assessment AT ITS UNIT (owner
    ruling 5), read once per distinct (product line, publisher) through
    modules/assessmentunit's two readers — never from the tables here."""
    out = {"candidates": {}, "ai_coding": {}, "units": {}, "ok": False}
    if not keys:
        out["ok"] = families is not None
        return out
    try:
        conn = await asyncpg.connect(**dbcreds.settings(Config.db))
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[opportunities] assessments unavailable: {exc_str(exc)}")
        return out
    try:
        lines = assessmentunit.lines_of(families)
        for k in sorted(keys):
            line, pub = k
            c = await assessmentunit.candidates_for(conn, line, pub, tiers=opp.CANDIDATE_TIERS, lines=lines)
            a = await assessmentunit.ai_coding_for(conn, line, pub, lines=lines)
            out["candidates"][k] = opp.shape_candidates(c["candidates"])
            out["ai_coding"][k] = opp.shape_ai_coding(a)
            out["units"][k] = {"unit": c["unit"], "line_known": c["line_known"]}
        out["ok"] = True
    except Exception as exc:  # noqa: BLE001
        # The list still serves without assessments; `parts` says they are missing.
        logger.warning(f"[opportunities] assessments unavailable: {exc_str(exc)}")
        out = {"candidates": {}, "ai_coding": {}, "units": {}, "ok": False}
    finally:
        await conn.close()
    return out


async def _build() -> dict:
    from routers import oce
    t0 = time.time()
    today = datetime.date.today()
    (renewals, rcount), sols = await asyncio.gather(renewal_rows(), oce.get_upcoming_tech_solicitations("tech"))
    t_sources = time.time() - t0
    solicitations = (sols.get("rows") or []) if sols.get("available") else []
    families = await _rows("SELECT product_raw, product_norm, family, product_line, slug, is_generic "
                           "FROM license_family", what="license_family")
    links = await _rows("SELECT epin, contract_id, rank, confidence, matched_on, reviewed, rule_version, "
                        "computed_at FROM opportunity_link", what="opportunity_link")
    fam_classes = {c["family"]: dict(c) for c in (await _rows(
        "SELECT family, class, lever, why, tier FROM license_family_class", what="license_family_class") or [])}
    prod_classes = {p["product_norm"]: dict(p) for p in (await _rows(
        "SELECT product_norm, class, lever, why, tier FROM license_product_class", what="license_product_class") or [])}
    idents = await agencyalias.identities(
        PostgresModelAsync, [r.get("agency") for r in renewals] + [s.get("agency") for s in solicitations], logger)

    def classify(prod):
        if prod["status"] == "none":
            return ""
        return licenseclass.resolve(prod["product"], prod["publisher"] or prod["product"], prod_classes,
                                    fam_classes, line=prod["product_line"]).get("class") or ""

    for l in links or []:
        if isinstance(l.get("matched_on"), str):
            l["matched_on"] = json.loads(l["matched_on"] or "{}")
    fidx = opp.family_index(families or [])
    keys = set()
    for row, product in [(r, r.get("license_product")) for r in renewals] + \
                        [(s_, s_.get("license_product")) for s_ in solicitations]:
        if product:
            p = opp.resolve_product(product, fidx)
            k = opp.oss_key(p["product_line"], p["publisher"])
            if k:
                keys.add(k)
    units = await _assessments(keys, families or [])
    ctx = {"families": fidx, "candidates": units["candidates"], "ai_coding": units["ai_coding"],
           "units": units["units"], "idents": idents, "route": procmethod.route, "classify": classify}
    entries = opp.build(renewals, solicitations, links or [], ctx, today)
    computed = max((l["computed_at"] for l in (links or []) if l.get("computed_at")), default=None)
    return {"entries": entries, "today": today.isoformat(),
            "sources": {"renewal_queue_count": rcount, "solicitations_technology":
                        int((sols.get("counts") or {}).get("technology") or 0) if sols.get("available") else None},
            "parts": {"product_lines": families is not None, "oss_candidates": units["ok"],
                      "ai_coding": units["ok"], "links": links is not None},
            "links": {"computed_at": computed.isoformat() if computed else None,
                      "rule_version": (links[0].get("rule_version") if links else None),
                      "stored": len(links or []), "threshold": opp.LINK_THRESHOLD},
            "timing_s": {"sources": round(t_sources, 2), "total": round(time.time() - t0, 2)}}


async def entries() -> dict:
    """The built list: cached once per day and scope mode, one build in flight at a time."""
    key = f"{datetime.date.today()}:{digitalscope.mode()}:{digitalscope.queue_mode()}"
    hit = _cache.get(key)
    if hit and time.time() - hit["ts"] < CACHE_TTL_S:
        return hit["data"]
    task = _task.get(key)
    if task is None or task.done():
        task = _task[key] = asyncio.ensure_future(_build())
    data = await asyncio.shield(task)
    _cache.clear()
    _cache[key] = {"ts": time.time(), "data": data}
    _task.pop(key, None)
    return data


@router.get("/opportunities")
async def get_opportunities(kind: str = "", agency: str = "", org: int = 0, purchase_kind: str = "",
                            has_oss: str = "", ai_coding: str = "", months_min: float = None, months_max: float = None,
                            value_min: float = 0, value_max: float = 0, sort: str = "soonest",
                            preset: str = "", page: int = 1, limit: int = 50, flag: str = "",
                            year: int = 0, product: str = "", license_only: str = "", when: str = ""):
    """Contracts up for renewal and upcoming technology solicitations, as one list.

    kind: renewal | upcoming (both when empty) · agency: a name or any published
    spelling · org: an org id · purchase_kind: a purchase class · has_oss=1: has an
    open-source candidate (reviewed or AI-suggested) · ai_coding=1: an AI-coding
    opportunity (strong or possible, AI or Reviewed) · months_min/months_max: decision
    window in months from today · value_min/value_max: dollars · sort: soonest (default)
    | score (the 1-10 `rating`, highest first; no rating last) | workspace (the Workspace's
    queue: the planning window first, then soonest) ·
    preset=planning_window: decision 6–12 months away, highest rating first · flag, year,
    product, license_only=1: the old Renewal Review Queue's filters (its links 301 here) ·
    when: ahead (a decision date today or later: the public list's default) | overdue (a
    renewal pending, a planned date passed) | planning_window (decision 6–12 months away);
    every entry when empty · sort=value: the value shown, largest first.
    When nothing matches, `relaxed` says how many match with each filter taken off.
    """
    data = await entries()
    page = max(1, page)
    limit = min(max(1, limit), 500)
    params = dict(kind=kind, agency=agency, org_id=org,
                  purchase_kind=purchase_kind, has_oss=has_oss in ("1", "true", "yes"),
                  ai_coding=ai_coding in ("1", "true", "yes"),
                  months_min=months_min, months_max=months_max, value_min=value_min,
                  value_max=value_max, sort=sort, preset=preset, flag=flag.strip(),
                  year=year, product=product.strip(),
                  license_only=license_only in ("1", "true", "yes"), when=when.strip())
    rows, applied = opp.select(data["entries"], **params)
    total = len(rows)
    out_rows = [{k: v for k, v in e.items() if k != "agency"} | {"agency": {
        k: e["agency"][k] for k in ("name", "org_id", "published_as")}}
        for e in rows[(page - 1) * limit:page * limit]]
    seen, agencies = set(), []
    for e in data["entries"]:
        g = e["agency"]["group"]
        if g not in seen:
            seen.add(g)
            agencies.append({"name": e["agency"]["name"], "org_id": e["agency"]["org_id"]})
    return {
        "available": True, "as_of": data["today"],
        "counts": opp.counts(data["entries"]), "sources": data["sources"], "parts": data["parts"],
        "filtered_total": total, "page": page, "limit": limit,
        "total_pages": (total + limit - 1) // limit if total else 0,
        "applied": applied, "rows": out_rows,
        # Only when nothing matches: each filter that is on, and the matches without it.
        "relaxed": opp.relaxed(data["entries"], params) if total == 0 else {},
        "options": {"agencies": sorted(agencies, key=lambda a: a["name"].upper()),
                    "purchase_kinds": sorted({e["purchase_kind"] for e in data["entries"] if e["purchase_kind"]}),
                    "kinds": list(opp.KINDS), "sorts": list(opp.SORTS), "presets": ["planning_window"],
                    "whens": list(opp.WHENS)},
        "links": data["links"],
        "rules": {"rule_version": opp.RULE_VERSION, "link_threshold": opp.LINK_THRESHOLD,
                  "planning_window_months": list(opp.PLANNING_WINDOW_MONTHS),
                  "rating": "a fixed 1-10 rating, Calculated: open source up to 3.5 points + AI coding up "
                            "to 3.5 + size up to 3 (committed money only), rounded and clamped to 1-10; "
                            "no rating when there is no opportunity (open source and AI coding both 0)",
                  "rating_part_max": opp.RATING_PART_MAX,
                  "oss_weights": opp.OSS_WEIGHT, "ai_suggested_factor": opp.AUTO_FACTOR,
                  "ai_coding_weights": opp.AI_CODING_WEIGHT,
                  "size_bands": [{"from": lo, "points": pts, "band": band} for lo, pts, band in opp.SIZE_BANDS],
                  "ai_coding": "the unit's assessment (product line, else publisher): strong 3.5 / possible "
                               "1.75 / no 0; the classifier's (AI, unreviewed) counts ai_suggested_factor (90%)",
                  "value": "renewal: committed money; a master agreement's registered amount is labelled "
                           "and adds no size points; upcoming: PASSPort publishes no estimate, so size uses "
                           "the committed value of the renewal it is shown to replace"},
        "timing_s": data["timing_s"],
    }


# ── one entry, for its public page (plan step 3) ──────────────────────────────

ENTRY_ID = r"^[A-Za-z0-9][A-Za-z0-9\-_/.]{2,63}$"


def _public(e: dict) -> dict:
    """An entry as the payload serves it: the agency without its internal group key."""
    return {k: v for k, v in e.items() if k != "agency"} | {"agency": {
        k: e["agency"][k] for k in ("name", "org_id", "published_as")}}


async def _brief(kind: str, eid: str):
    """The AI brief, PUBLIC and marked AI (owner ruling 1): an upcoming solicitation's
    newest draft (solicitation_brief), or a renewal's newest AI-suggested research
    questions (review_question_ai). None when none was drafted yet."""
    try:
        if kind == "upcoming":
            rows = await PostgresModelAsync.select_safe(
                "SELECT draft, model, created_at FROM solicitation_brief WHERE epin = $1 "
                "ORDER BY created_at DESC LIMIT 1", [eid])
            if not rows:
                return None
            d = rows[0]["draft"] if isinstance(rows[0]["draft"], dict) else json.loads(rows[0]["draft"] or "{}")
            return {"kind": "solicitation", "provenance": "ai", "summary": d.get("summary") or "",
                    "checks": list(d.get("checks") or []), "questions": list(d.get("questions") or []),
                    "model": rows[0]["model"], "made_at": rows[0]["created_at"].date().isoformat()}
        rows = await PostgresModelAsync.select_safe(
            "SELECT questions, model, created_at FROM review_question_ai WHERE contract_id = $1 "
            "ORDER BY created_at DESC LIMIT 1", [eid])
        if not rows:
            return None
        qs = rows[0]["questions"] if isinstance(rows[0]["questions"], list) else json.loads(rows[0]["questions"] or "[]")
        return {"kind": "renewal_questions", "provenance": "ai", "summary": "",
                "checks": [], "questions": [q.get("text") if isinstance(q, dict) else str(q) for q in qs],
                "model": rows[0]["model"], "made_at": rows[0]["created_at"].date().isoformat()}
    except Exception as exc:  # noqa: BLE001 - the entry stands without its brief, and says so
        logger.warning(f"[opportunities] brief for {kind} {eid} unavailable: {exc_str(exc)}")
        return {"unavailable": True}


async def _contributions(kind: str, eid: str) -> dict:
    """What reviewers ACCEPTED (or a trusted contributor published) about this entry,
    through modules/annotate's public readers: evidence (sourced notes) and corrections
    on the contract or solicitation, each credited per the person's public-credit
    setting; and context on the entry, labelled by ROLE with no name (#881's pattern).
    Never a pending submission: those readers read the overlay only."""
    from modules import annotate, useridentity
    out = {"evidence": [], "corrections": [], "reviews": [], "context": [], "available": False}
    try:
        conn = await asyncpg.connect(**dbcreds.settings(Config.db))
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[opportunities] contributions for {kind} {eid} unavailable: {exc_str(exc)}")
        return out
    try:
        try:
            pool = await useridentity._accounts()
            async with pool.acquire() as acc:
                got = await _read_contributions(conn, acc, annotate, kind, eid)
        except (OSError, asyncpg.PostgresError):
            # No accounts database: everyone is credited "a Databook User" (the default).
            got = await _read_contributions(conn, None, annotate, kind, eid)
        out.update(got, available=True)
    except Exception as exc:  # noqa: BLE001
        logger.error(f"[opportunities] contributions for {kind} {eid} unavailable: {exc_str(exc)}")
    finally:
        await conn.close()
    return out


async def _read_contributions(conn, acc, annotate, kind, eid) -> dict:
    if kind == "upcoming":
        own = await annotate.for_solicitation(conn, eid, acc)
    else:
        own = (await annotate.for_contracts(conn, [eid], acc)).get(eid) or {"notes": []}
    entry = await annotate.for_opportunity(conn, opp.target_id(kind, eid), acc)
    return {"evidence": opp.evidence_items(own),
            "corrections": opp.correction_items(own),
            "reviews": [{**opp.credited(n), "body": n.get("body") or ""} for n in entry["reviews"]],
            "context": [opp.context_item(n) for n in entry["context"]]}


@router.get("/opportunities/{kind}/{eid}")
async def get_opportunity(kind: str, eid: str):
    """One entry of the list, for its public page: the entry as the list serves it,
    plus its AI brief (marked AI), the evidence and corrections reviewers accepted
    (credited per each person's public-credit setting), reviews, and context labelled
    by role. `found` is false when the entry is not in today's list."""
    import re as _re
    if kind not in opp.KINDS or not _re.fullmatch(ENTRY_ID, eid or ""):
        return {"available": True, "found": False}
    data = await entries()
    e = next((x for x in data["entries"] if x["kind"] == kind and x["id"] == eid), None)
    if e is None:
        return {"available": True, "found": False, "as_of": data["today"]}
    brief, contrib = await asyncio.gather(_brief(kind, eid), _contributions(kind, eid))
    credited = sorted({c["credit"] for part in ("evidence", "corrections", "reviews")
                       for c in contrib[part] if c.get("credit")})
    return {"available": True, "found": True, "as_of": data["today"], "entry": _public(e),
            "brief": brief, "contributions": contrib, "contributors": credited,
            "parts": data["parts"], "links": data["links"],
            "rules": {"rule_version": opp.RULE_VERSION, "link_threshold": opp.LINK_THRESHOLD,
                      "roles": opp.ROLE_LABELS, "oss_weights": opp.OSS_WEIGHT,
                      "ai_coding_weights": opp.AI_CODING_WEIGHT, "ai_suggested_factor": opp.AUTO_FACTOR}}
