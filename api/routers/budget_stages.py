"""The budget explorer: OMB's Expense Budget at each stage, citywide and per agency.

Reads the tables build_budget_stages.py writes from `expensebudgetonnycopendata`
(one publication per figure: modules/ombbudget), plus OMB's financial plan
(`expenseplan`) and headcount (`fteheadcount`) for one agency. Every response
carries `available`; before the build has run (or with a table missing) it is
False with the empty shape, never a 500.

Who it is for (docs/FINANCES-SECTION-PLAN.md §0): an agency user who argues at each
stage, Preliminary, Executive and Adopted, with personal services (PS) and
other-than-personal services (OTPS) seen apart, absolute values over ratios,
budgeted positions beside them, over time and against peers and the citywide trend.
"""
from __future__ import annotations

import copy
import logging
from cachetools import TTLCache
import time
from typing import Optional

import asyncpg
from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from postgrex import PostgresModelAsync
from modules import agencyalias, ombbudget
from modules.errfmt import exc_str
# The "latest full year" rule, ONE owner: the budget and revenue pages default to
# the same year as this explorer.
from routers.budget_revenue import _latest_full_fy

logger = logging.getLogger("routers.budget_stages")
router = APIRouter(prefix="/oce/budget/stages", tags=["budget-revenue"])

_TTL = 6 * 3600
# ⚠ BOUNDED (review 2026-11-14 M7): the key carries a caller's fiscal_year and vs= list, so a plain
# dict grew one full agency payload per variant until the container was OOM-killed.
_CACHE: TTLCache = TTLCache(maxsize=512, ttl=_TTL)
SOURCE = "NYC Office of Management and Budget, Expense Budget (NYC Open Data mwzb-yiwb)"


def _empty(**extra) -> dict:
    return {"available": False, "source": SOURCE, **extra}


def _failed(**extra) -> JSONResponse:
    """⚠ A query that FAILED is a 503 with `no-store`, never the 200 "not built" shape: /oce/ is
    edge-cached for 600s on any 200 (main.add_read_api_cache_control), so an outage was kept as "no
    budget". The body is the same `_empty(error="unavailable")` the app already reads (review
    2026-11-14 M4). A missing table is still `_empty()`, a 200: that is "not built yet"."""
    return JSONResponse(status_code=503, content=_empty(error="unavailable", **extra),
                        headers={"Cache-Control": "no-store"})


async def _rows(sql: str, params=()):
    return await PostgresModelAsync.select_safe(sql, list(params))


async def _memo(key: str, fn):
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < _TTL:
        return hit[1]
    val = await fn()
    if val.get("available"):
        _CACHE[key] = (time.time(), val)
    return val


def _f(v) -> float:
    return float(v or 0)


def _stage(r) -> dict:
    """One stage's figures. `ps_per_position` is computed HERE, once, for the page's
    "per budgeted position" view: PS divided by the positions budgeted in the same
    rows (OMB budgets fringe benefits centrally, so this is salaries, not full cost)."""
    ps, otps, pos = _f(r.get("ps")), _f(r.get("otps")), _f(r.get("positions"))
    return {"publication_date": r.get("publication_date"), "ps": ps, "otps": otps,
            "total": ps + otps, "positions": pos,
            "ps_per_position": (ps / pos) if pos else None}


def _by_year(rows) -> dict:
    """{fiscal_year: {stage: {...}}} from rows already totalled per publication."""
    out: dict = {}
    for r in rows:
        out.setdefault(int(r["fiscal_year"]), {})[r["stage"]] = _stage(r)
    return out


async def _years():
    """(fiscal years with a publication, the default year): the latest FULL year,
    clamped to the newest year that has an Adopted publication."""
    rows = await _rows("SELECT fiscal_year, bool_or(stage = 'Adopted') AS adopted "
                       "FROM budget_stage_agency GROUP BY fiscal_year ORDER BY fiscal_year")
    years = [int(r["fiscal_year"]) for r in rows]
    adopted = [int(r["fiscal_year"]) for r in rows if r["adopted"]]
    return years, (_latest_full_fy(max(adopted)) if adopted else None)


# ── citywide ─────────────────────────────────────────────────────────────────

async def _citywide(fiscal_year: Optional[int]) -> dict:
    years, default = await _years()
    if not years:
        return _empty()
    fy = fiscal_year if fiscal_year in years else default
    city = await _rows(
        "SELECT fiscal_year, stage, publication_date, sum(ps) ps, sum(otps) otps, sum(positions) positions "
        "FROM budget_stage_agency GROUP BY fiscal_year, stage, publication_date ORDER BY fiscal_year, publication_date")
    agencies = await _rows(
        "SELECT coalesce(org_id, 'n:' || agency_number) AS ident, org_id, max(agency_name) AS agency_name, "
        "string_agg(DISTINCT agency_number, ',') AS agency_numbers, stage, publication_date, "
        "sum(ps) ps, sum(otps) otps, sum(positions) positions "
        "FROM budget_stage_agency WHERE fiscal_year = $1 "
        "GROUP BY ident, org_id, stage, publication_date", [fy])
    ag: dict = {}
    for r in agencies:
        a = ag.setdefault(r["ident"], {"org_id": r["org_id"], "agency_name": r["agency_name"],
                                       "agency_numbers": r["agency_numbers"], "stages": {}})
        a["stages"][r["stage"]] = _stage(r)
    names = await _org_names([a["org_id"] for a in ag.values()])
    boards: dict = {}
    for a in ag.values():
        a["kind"] = ombbudget.kind(a["agency_numbers"], a["agency_name"])
        a["name"] = names.get(str(a["org_id"])) if a["org_id"] else None
        # Nothing at any stage this year: listed apart, never as an agency with $0.
        a["empty"] = not any(s["total"] or s["positions"] for s in a["stages"].values())
        if a["kind"] == "community_board":
            for st, v in a["stages"].items():
                b = boards.setdefault(st, {"total": 0.0, "positions": 0.0})
                b["total"] += v["total"]
                b["positions"] += v["positions"]
    rows = sorted(ag.values(), key=lambda a: (-(a["stages"].get("Adopted") or {}).get("total", 0),
                                              a["agency_name"] or ""))
    by = _by_year(city)
    return {"available": True, "source": SOURCE, "fiscal_year": fy, "latest_year": default,
            "years": years, "stages": by.get(fy, {}),
            "by_year": [{"fiscal_year": y, "stages": by[y]} for y in sorted(by)],
            "agencies": rows,
            # The 59 boards fold into one row on the Budget page; these are its figures.
            "community_boards": {"count": sum(1 for a in rows if a["kind"] == "community_board"),
                                 "stages": boards}}


async def _org_names(ids) -> dict:
    """{org id as text: the name its own page titles itself with} (agencyalias.org_names),
    so every Finances page names an organisation the same way."""
    ids = [int(i) for i in ids if i and str(i).isdigit()]
    if not ids:
        return {}
    try:
        got = await agencyalias.org_names(PostgresModelAsync, ids, logger)
    except Exception as e:                       # names are a label: never fail the payload
        logger.warning(f"[budget stages] org names failed: {exc_str(e)}")
        return {}
    return {str(k): v for k, v in got.items()}


@router.get("", summary="OMB's expense budget at each stage, citywide and by agency")
async def stages(fiscal_year: Optional[int] = None):
    try:
        return await _memo(f"city:{fiscal_year}", lambda: _citywide(fiscal_year))
    except asyncpg.exceptions.UndefinedTableError:
        return _empty()
    except Exception as e:
        logger.error(f"[budget stages] citywide failed: {exc_str(e)}")
        return _failed()


# ── one agency ───────────────────────────────────────────────────────────────

async def _org_years(org_id: str):
    rows = await _rows(
        "SELECT fiscal_year, stage, publication_date, max(agency_name) agency_name, "
        "string_agg(DISTINCT agency_number, ',') agency_numbers, sum(ps) ps, sum(otps) otps, sum(positions) positions "
        "FROM budget_stage_agency WHERE org_id = $1 GROUP BY fiscal_year, stage, publication_date "
        "ORDER BY fiscal_year, publication_date", [org_id])
    return rows


async def _adopted_by_org(fy: int) -> dict:
    rows = await _rows("SELECT org_id, max(agency_name) agency_name, string_agg(DISTINCT agency_number, ',') agency_numbers, "
                       "sum(ps) ps, sum(otps) otps, "
                       "sum(positions) positions FROM budget_stage_agency "
                       "WHERE fiscal_year = $1 AND stage = 'Adopted' AND org_id IS NOT NULL GROUP BY org_id", [fy])
    return {r["org_id"]: r for r in rows}


async def _citywide_adopted(fy: int) -> dict:
    """The Citywide row's Adopted figures for one year: EVERY unit of appropriation, the same set as
    `citywide_adopted` (the trend). ⚠ It summed `_adopted_by_org`, which leaves out units with no org
    id, so the row and the trend could differ by those units (review 2026-11-14 L25; measured $0 on
    the local copy, 2026-11-14)."""
    rows = await _rows("SELECT sum(ps) ps, sum(otps) otps, sum(positions) positions FROM budget_stage_agency "
                       "WHERE fiscal_year = $1 AND stage = 'Adopted'", [fy])
    r = rows[0] if rows else {}
    return _stage({"ps": r.get("ps"), "otps": r.get("otps"), "positions": r.get("positions")})


async def _plan(org_id: str) -> dict:
    """The newest financial plan for the agency, as OMB publishes it ($ thousands)."""
    try:
        rows = await _rows(
            'SELECT "Publication Date" AS publication_date, "Line Number" AS line, '
            '"Line Number Description" AS description, "Fiscal Year 1" AS fy1, '
            '"Prior Year Actual" AS prior_actual, "Year 1 Executive Bud" AS executive, '
            '"Year 1 Forecast" AS forecast, "Year 2 Estimate" AS y2, "Year 3 Estimate" AS y3, '
            '"Year 4 Estimate" AS y4, "Year 5 Estimate" AS y5 '
            'FROM expenseplan WHERE "wegov-org-id" = $1', [org_id])
    except asyncpg.exceptions.UndefinedTableError:
        return {"available": False}
    if not rows:
        return {"available": False}

    def pub_key(r):
        d = str(r["publication_date"] or "")
        # Two spellings in the table: '20260512' and '05/12/2026'.
        if "/" in d and len(d) >= 10:
            return d[6:10] + d[0:2] + d[3:5]
        return d

    newest = max(pub_key(r) for r in rows)
    mine = [r for r in rows if pub_key(r) == newest]

    def n(v):
        # OMB publishes the plan in THOUSANDS; served in dollars, so every money figure
        # on the page is in one unit.
        try:
            return float(str(v).replace(",", "")) * 1000 if v not in (None, "") else None
        except ValueError:
            return None
    lines = []
    for r in sorted(mine, key=lambda r: (str(r["line"] or "").zfill(6))):
        desc = (r["description"] or "").strip()
        lines.append({"line": r["line"], "description": " ".join(desc.split()[1:]) if desc[:3].isdigit() else desc,
                      "indent": (r["description"] or "").startswith(("   ", "\t")) or desc.endswith("Funds")
                      or desc in ("State", "Other Categorical", "Capital Funds-I.F.A.", "Intra-City Other")
                      or desc.startswith("Federal"),
                      "prior_actual": n(r["prior_actual"]), "executive": n(r["executive"]),
                      "forecast": n(r["forecast"]), "out_years": [n(r["y2"]), n(r["y3"]), n(r["y4"]), n(r["y5"])]})
    fy1 = int(float(mine[0]["fy1"])) if mine[0]["fy1"] not in (None, "") else None
    return {"available": True, "publication_date": newest, "fiscal_year_1": fy1, "unit": "dollars (published in thousands)",
            "source": "NYC OMB, Expense Financial Plan (NYC Open Data)", "lines": lines}


async def _headcount(org_id: str) -> dict:
    """OMB's full-time and FTE headcount from its two newest publications."""
    try:
        rows = await _rows(
            'SELECT "Publication Date" AS publication_date, "Fiscal Year" AS fiscal_year, '
            '"Personnel Type" AS personnel_type, "City Funds" AS city, "Total Funds" AS total '
            'FROM fteheadcount WHERE "wegov-org-id" = $1', [org_id])
    except asyncpg.exceptions.UndefinedTableError:
        return {"available": False}
    if not rows:
        return {"available": False}
    newest = max(str(r["publication_date"]) for r in rows)
    out: dict = {}
    for r in rows:
        if str(r["publication_date"]) != newest:
            continue
        y = int(float(r["fiscal_year"]))
        o = out.setdefault(y, {"fiscal_year": y, "city": 0.0, "total": 0.0})
        o["city"] += _f(r["city"])
        o["total"] += _f(r["total"])
    return {"available": True, "publication_date": newest, "stage": ombbudget.stage_of(newest),
            "source": "NYC OMB, Full-Time and FTE Headcount (NYC Open Data)",
            "years": [out[y] for y in sorted(out)]}


# ── fringe (T9), funding (T13), inflation (T10), mission groups (T12) ──────────
# build_budget_plans.py writes budget_fringe and budget_stage_funding. Each block says
# `available`; a missing table costs that block, never the explorer.

FRINGE = "Fringe Benefits"
# OMB allocates fringe to the Preliminary and Executive budgets only: an Adopted budget
# is shown with its Executive allocation, and the page says so.
FRINGE_PLAN = {"Preliminary": "Preliminary", "Executive": "Executive", "Adopted": "Executive"}


async def _fringe_by_number(years: list) -> dict:
    """{(plan, fiscal year): {agency number: dollars}}, each from its newest publication."""
    try:
        rows = await _rows(
            "SELECT DISTINCT ON (plan, fiscal_year, agency_number) plan, fiscal_year, agency_number, total "
            "FROM budget_fringe WHERE category = $1 AND plan IN ('Preliminary', 'Executive') "
            "AND fiscal_year = ANY($2::int[]) ORDER BY plan, fiscal_year, agency_number, publication_date DESC",
            [FRINGE, [int(y) for y in years]])
    except asyncpg.exceptions.UndefinedTableError:
        return {}
    out: dict = {}
    for r in rows:
        out.setdefault((r["plan"], int(r["fiscal_year"])), {})[ombbudget.agency_key(r["agency_number"])] = _f(r["total"])
    return out


def _fringe_of(fr: dict, plan: str, fy: int, numbers) -> Optional[float]:
    got = fr.get((plan, int(fy)))
    if not got:
        return None
    keys = {ombbudget.agency_key(n) for n in str(numbers or "").split(",") if n.strip()}
    hits = [got[k] for k in keys if k in got]
    return sum(hits) if hits else None


async def _funding(org_numbers: list, fy: int, adopted_now: dict) -> dict:
    """Each stage's funds for this organisation, every year; and every agency's City
    share of its adopted budget in `fy`, for the comparison."""
    try:
        rows = await _rows(
            "SELECT fiscal_year, stage, ps_flag, sum(total) total, sum(city) city, sum(federal) federal, "
            "sum(state) state, sum(other) other FROM budget_stage_funding WHERE agency_number = ANY($1::text[]) "
            "GROUP BY fiscal_year, stage, ps_flag", [org_numbers])
        year = await _rows(
            "SELECT agency_number, sum(total) total, sum(city) city, sum(federal) federal, sum(state) state, "
            "sum(other) other FROM budget_stage_funding WHERE fiscal_year = $1 AND stage = 'Adopted' "
            "GROUP BY agency_number", [fy])
    except asyncpg.exceptions.UndefinedTableError:
        return {"available": False}
    if not rows:
        return {"available": False}
    keys = ("total", "city", "federal", "state", "other")
    by: dict = {}
    for r in rows:
        s = by.setdefault(int(r["fiscal_year"]), {}).setdefault(
            r["stage"], {**{k: 0.0 for k in keys}, "ps": {k: 0.0 for k in keys}, "otps": {k: 0.0 for k in keys}})
        part = s["ps"] if r["ps_flag"] == "P" else s["otps"]
        for k in keys:
            s[k] += _f(r[k])
            part[k] += _f(r[k])
    def shares(d):
        """Each fund's share of the total, computed here once (the page never divides)."""
        for k in ("city", "federal", "state", "other"):
            d[f"{k}_share"] = (d[k] / d["total"]) if d["total"] else None
        return d
    for st in (st for y in by.values() for st in y.values()):
        for part in (st, st["ps"], st["otps"]):
            shares(part)
    by_number = {ombbudget.agency_key(r["agency_number"]): r for r in year}
    orgs = {}
    for o, a in adopted_now.items():
        got = [by_number[k] for k in {ombbudget.agency_key(n) for n in str(a["agency_numbers"]).split(",")} if k in by_number]
        if got:
            orgs[str(o)] = shares({k: sum(_f(g[k]) for g in got) for k in keys})
    return {"available": True, "source": "NYC OMB, Expense Budget Funding - All Source (NYC Open Data 39g5-gbp3)",
            "stages": by.get(fy, {}),
            "by_year": [{"fiscal_year": y, "stages": by[y]} for y in sorted(by)],
            "orgs": orgs}


def _inflation(adopted_by_year: dict, base_y: Optional[int], fy: int) -> dict:
    """The adopted budget's change from `base_y` to `fy`, in dollars of each year and
    in constant dollars under each of the three indexes, so the differences show (T10)."""
    if base_y is None or fy not in adopted_by_year or base_y not in adopted_by_year or fy == base_y:
        return {"available": False}
    a, b = adopted_by_year[fy], adopted_by_year[base_y]
    out = {"available": True, "from": base_y, "to": fy, "nominal": (a / b - 1) if b else None, "indexes": []}
    idx = ombbudget.price_indexes()
    for key, label in ombbudget.INDEXES.items():
        fa, base = ombbudget.real_factor(key, fy)
        fb, _ = ombbudget.real_factor(key, base_y)
        series = idx.get(key) or {}
        ia, ib = series.get(min(fy, base or fy)), series.get(base_y)
        out["indexes"].append({"key": key, "label": label, "base_year": base,
                               "inflation": (ia / ib - 1) if ia and ib else None,
                               "real": ((a * fa) / (b * fb) - 1) if fa and fb and b else None})
    return out


# ── plans (T8): every plan for one fiscal year, and one plan across years ────────
#
# A fiscal year X is planned eight times, all funds, each a publication of its own:
# the November plan before it (an out-year estimate), the Preliminary, Executive and
# Adopted budgets, then the in-year November, January, April and June plans. The three
# stages are budget_stage_agency's (whole dollars); the plans are OMB's financial plan
# files, budget_plan_forecast (published in thousands; build_budget_plans.py says why
# not the Expense Budget's lagging "Current Modified" column). What changed in each plan,
# by name (new needs, savings), is OMB's City-funds list, budget_plan_change.

PLAN_STEPS = (
    ("nov_before", "November plan", "the November before"),
    ("Preliminary", "Preliminary budget", "January"),
    ("Executive", "Executive budget", "April"),
    ("Adopted", "Adopted budget", "June"),
    ("November", "November plan", "in the year"),
    ("January", "January plan", "in the year"),
    ("April", "April plan", "in the year"),
    ("June", "June plan", "the year's final modified budget"),
)
# An in-year plan by the plan file publication it is (ombbudget.plan_of).
IN_YEAR = {"November": "November", "Preliminary": "January", "Executive": "April", "Adopted": "June"}
# Two figures closer than this, one of them published in thousands, are the same figure.
ROUNDING = 1000.0
# The plans the page offers (T8: the latest stage by default, November and January as options).
PLAN_CHOICES = ("Preliminary", "Executive", "Adopted", "November", "January")


async def _plans(numbers: list, by: dict, fy: int) -> dict:
    try:
        plan_rows = await _rows(
            "SELECT publication_date, plan, fiscal_year_1, fiscal_year, sum(total) total, sum(ps) ps, sum(otps) otps "
            "FROM budget_plan_forecast WHERE agency_number = ANY($1::text[]) AND fiscal_year - fiscal_year_1 IN (0, 1) "
            "GROUP BY publication_date, plan, fiscal_year_1, fiscal_year", [numbers])
        changes = await _rows(
            "SELECT publication_date, plan, fiscal_year_1, kind, init_group, name, description, savings_type, "
            "fy1, fy2, fy3, fy4, fy5 FROM budget_plan_change WHERE agency_number = ANY($1::text[]) "
            "AND kind NOT IN ('baseline', 'subtotal') AND fiscal_year_1 IN ($2, $2 - 1)", [numbers, fy])
    except asyncpg.exceptions.UndefinedTableError:
        return {"available": False}

    def point(total, pub, ps=None, otps=None, thousands=False):
        return {"total": _f(total), "ps": None if ps is None else _f(ps), "otps": None if otps is None else _f(otps),
                "publication_date": pub, "thousands": thousands}

    # {fiscal year: {step key: point}}
    years: dict = {}
    for y, st in by.items():
        for name, v in st.items():
            years.setdefault(y, {})[name] = point(v["total"], v["publication_date"], v["ps"], v["otps"])
    for r in plan_rows:
        y, y1 = int(r["fiscal_year"]), int(r["fiscal_year_1"])
        key = IN_YEAR.get(r["plan"]) if y == y1 else ("nov_before" if r["plan"] == "November" else None)
        if key:
            years.setdefault(y, {})[key] = point(r["total"], r["publication_date"], r["ps"], r["otps"], True)

    def step_changes(key: str, pub: Optional[str]) -> dict:
        """The plan's named City-funds changes for FY `fy`, by kind, largest first."""
        if not pub:
            return {}
        out: dict = {}
        for r in changes:
            if r["publication_date"] != pub:
                continue
            col = fy - int(r["fiscal_year_1"]) + 1
            if not 1 <= col <= 5:
                continue
            amt = _f(r[f"fy{col}"])
            if not amt:
                continue
            k = out.setdefault(r["kind"], {"total": 0.0, "items": []})
            k["total"] += amt
            k["items"].append({"name": r["name"] or r["init_group"], "group": r["init_group"],
                               "description": r["description"], "savings_type": r["savings_type"], "amount": amt})
        for k in out.values():
            k["items"].sort(key=lambda i: -abs(i["amount"]))
        return out

    mine = years.get(fy, {})
    seq, prev = [], None
    for key, label, when in PLAN_STEPS:
        pt = mine.get(key)
        if not pt:
            continue
        change = (pt["total"] - prev["total"]) if prev else None
        rounding = change is not None and abs(change) < ROUNDING and (pt["thousands"] or prev["thousands"])
        seq.append({"key": key, "label": label, "when": when, **pt,
                    "change": 0.0 if rounding else change, "within_rounding": rounding,
                    "changes": step_changes(key, pt["publication_date"])})
        prev = pt
    across = {}
    for key in PLAN_CHOICES:
        rows, last = [], None
        for y in sorted(years):
            pt = years[y].get(key)
            if not pt:
                continue
            rows.append({"fiscal_year": y, **pt,
                         "change": (pt["total"] / last["total"] - 1) if last and last["total"] and last["fiscal_year"] == y - 1 else None})
            last = {**pt, "fiscal_year": y}
        across[key] = rows
    stages_now = [k for k in ("Adopted", "Executive", "Preliminary") if k in mine]
    return {"available": bool(seq), "fiscal_year": fy, "steps": seq, "across": across,
            "choices": [{"key": k, "label": dict((a, b) for a, b, _ in PLAN_STEPS)[k],
                         "available": k in mine} for k in PLAN_CHOICES],
            "default": stages_now[0] if stages_now else None,
            "changes_source": "NYC OMB, Financial Plan Baseline & Initiatives By Funding (NYC Open Data e64w-ctmw), City funds",
            "kind_labels": {"new_need": "New needs and re-estimates", "savings": "Savings",
                            "council": "Council initiatives", "other": "Other adjustments"}}


def _groups(adopted_now: dict) -> list:
    """[{name, org_ids}]: each mission group's members that have an adopted budget this year."""
    by_number: dict = {}
    for o, a in adopted_now.items():
        for n in str(a["agency_numbers"] or "").split(","):
            by_number[ombbudget.agency_key(n)] = str(o)
    return [{"name": g, "org_ids": list(dict.fromkeys(by_number[n] for n in members if n in by_number))}
            for g, members in ombbudget.mission_groups().items()]


async def _agency(org_id: str, fiscal_year: Optional[int], vs: list, group: Optional[str] = None) -> dict:
    years_all, default = await _years()
    rows = await _org_years(org_id)
    if not rows:
        return _empty(org_id=org_id, reason="no OMB budget rows for this organisation")
    by = _by_year(rows)
    mine_years = sorted(by)
    fy = fiscal_year if fiscal_year in by else (default if default in by else mine_years[-1])
    city = await _rows("SELECT fiscal_year, sum(ps) + sum(otps) AS total FROM budget_stage_agency "
                       "WHERE stage = 'Adopted' GROUP BY fiscal_year ORDER BY fiscal_year")
    adopted_now = await _adopted_by_org(fy)
    adopted_prior = await _adopted_by_org(fy - 1)
    totals = {o: _f(r["ps"]) + _f(r["otps"]) for o, r in adopted_now.items()}
    agencies = {str(o) for o, r in adopted_now.items() if ombbudget.kind(r["agency_numbers"], r["agency_name"]) == "agency"}
    suggested, basis = ombbudget.suggest_peers(totals, org_id, agencies=agencies)
    groups = _groups(adopted_now)
    mine_group = ombbudget.group_of(rows[-1]["agency_numbers"])
    chosen = next((g for g in groups if g["name"] == group), None)
    peer_ids = [p for p in (vs or (chosen["org_ids"] if chosen else suggested)) if p != org_id and p in adopted_now][:12]
    names = await _org_names([org_id, *adopted_now.keys()])

    def change(a, b):
        return ((a / b) - 1) if b else None

    def peer(o):
        now, before = adopted_now.get(o), adopted_prior.get(o)
        a, b = _stage(now), (_stage(before) if before else None)
        return {"org_id": o, "agency_name": now["agency_name"], "name": names.get(str(o)),
                "adopted": a, "prior_adopted": b,
                # Each on its OWN prior year's adopted budget: a peer's change, never a gap between agencies.
                "change": {k: change(a[k], b[k]) for k in ("ps", "otps", "total", "positions")} if b else None}

    # Against the citywide trend: each indexed to its first year with an Adopted stage = 100.
    mine_adopted = {y: by[y]["Adopted"]["total"] for y in mine_years if "Adopted" in by[y]}
    city_adopted = {int(r["fiscal_year"]): _f(r["total"]) for r in city}
    base_y = min(mine_adopted) if mine_adopted else None
    trend = [{"fiscal_year": y,
              "agency": (mine_adopted[y] / mine_adopted[base_y] * 100) if mine_adopted.get(base_y) else None,
              "citywide": (city_adopted[y] / city_adopted[base_y] * 100) if city_adopted.get(base_y) and y in city_adopted else None}
             for y in sorted(mine_adopted)]
    units = await _rows(
        "SELECT u.unit_number, max(u.unit_name) unit_name, sum(u.ps) ps, sum(u.otps) otps, sum(u.positions) positions "
        "FROM budget_stage_uoa u WHERE u.fiscal_year = $1 AND u.stage = 'Adopted' AND u.agency_number IN "
        "(SELECT DISTINCT agency_number FROM budget_stage_agency WHERE org_id = $2) "
        "GROUP BY u.unit_number ORDER BY sum(u.ps) + sum(u.otps) DESC", [fy, org_id])
    numbers = await _agency_numbers(org_id)
    fr = await _fringe_by_number([*mine_years, fy - 1])
    fringe = {"available": bool(fr), "plan_for_adopted": FRINGE_PLAN["Adopted"],
              "source": "NYC OMB, Additional Costs Allocation (NYC Open Data u42g-qjaj)",
              "by_year": {str(y): {st: _fringe_of(fr, FRINGE_PLAN[st], y, ",".join(numbers)) for st in by[y]}
                          for y in mine_years},
              "orgs": {str(o): {"now": _fringe_of(fr, "Executive", fy, a["agency_numbers"]),
                                "prior": _fringe_of(fr, "Executive", fy - 1, (adopted_prior.get(o) or {}).get("agency_numbers"))}
                       for o, a in adopted_now.items()}}
    objects = await _rows(
        "SELECT o.oc_name, max(o.ps_flag) ps_flag, sum(o.amount) amount FROM budget_stage_object o "
        "WHERE o.fiscal_year = $1 AND o.stage = 'Adopted' AND o.agency_number IN "
        "(SELECT DISTINCT agency_number FROM budget_stage_agency WHERE org_id = $2) "
        "GROUP BY o.oc_name ORDER BY sum(o.amount) DESC", [fy, org_id])
    return {
        "available": True, "source": SOURCE, "org_id": org_id,
        "agency_name": rows[-1]["agency_name"], "name": names.get(str(org_id)),
        "agency_numbers": rows[-1]["agency_numbers"],
        "fiscal_year": fy, "latest_year": default, "years": mine_years,
        "stages": by.get(fy, {}),
        "by_year": [{"fiscal_year": y, "stages": by[y]} for y in mine_years],
        "citywide_adopted": [{"fiscal_year": int(r["fiscal_year"]), "total": _f(r["total"])} for r in city],
        "trend": trend, "trend_base_year": base_y,
        "suggested_peers": suggested, "suggested_basis": basis, "peer_within": ombbudget.PEER_WITHIN,
        "groups": groups, "mission_group": mine_group, "group": chosen["name"] if chosen else None,
        "peers": [peer(o) for o in peer_ids],
        "self": peer(org_id) if org_id in adopted_now else None,
        "citywide": {"adopted": await _citywide_adopted(fy)},
        "units": [{"unit_number": u["unit_number"], "unit_name": u["unit_name"], "ps": _f(u["ps"]),
                   "otps": _f(u["otps"]), "positions": _f(u["positions"])} for u in units],
        "object_classes": [{"name": o["oc_name"], "ps": (o["ps_flag"] or "") == "P", "amount": _f(o["amount"])}
                           for o in objects],
        "financial_plan": await _plan(org_id),
        "headcount": await _headcount(org_id),
        "fringe": fringe,
        "plans": await _plans(numbers, by, fy),
        "funding": await _funding(numbers, fy, adopted_now),
        "inflation": _inflation(mine_adopted, base_y, fy),
        "indexes": [{"key": k, "label": v} for k, v in ombbudget.INDEXES.items()],
    }


# ── inside one agency: its units and budget codes (docs/BUDGET-EXPLORER-PLAN.md §2.2) ──
#
# Both read `budget_stage_code`, one publication per figure. A unit is addressed by its
# number within the organisation (an org that OMB budgets under two agency numbers,
# NYPL's 035 and 037, reads both). OMB's savings lines are their own rows, flagged
# `savings`: they are inside every total, so no figure changes when they are shown.
# `modified` is OMB's (ombbudget.MODIFIED_RULE); Checkbook's committed and spent are
# not read here.

def _code_key(r) -> tuple:
    return (r["budget_code"], bool(r["savings"]))


async def _agency_numbers(org_id: str) -> list:
    rows = await _rows("SELECT DISTINCT agency_number FROM budget_stage_agency WHERE org_id = $1", [org_id])
    return [r["agency_number"] for r in rows]


async def _code_rows(numbers: list, unit: str, code: Optional[str] = None):
    """Per publication and code line, the stage figures; and per (fiscal year, code
    line) OMB's modified, read from the next year's Adopted publication."""
    where = "agency_number = ANY($1::text[]) AND unit_number = $2" + (" AND budget_code = $3" if code else "")
    params = [numbers, unit] + ([code] if code else [])
    stages = await _rows(
        "SELECT fiscal_year, stage, publication_date, unit_number, budget_code, max(budget_code_name) AS name, "
        "savings, sum(ps) ps, sum(otps) otps, sum(positions) positions FROM budget_stage_code "
        f"WHERE {where} GROUP BY fiscal_year, stage, publication_date, unit_number, budget_code, savings "
        "ORDER BY fiscal_year, publication_date", params)
    modified = await _rows(
        "SELECT fiscal_year - 1 AS fiscal_year, budget_code, savings, sum(prior_modified) total, "
        "sum(prior_modified_positions) positions FROM budget_stage_code "
        f"WHERE {where} AND stage = 'Adopted' GROUP BY fiscal_year, budget_code, savings", params)
    return stages, modified


def _year_rows(stages, modified) -> dict:
    """{fiscal_year: {"stages": {...}, "modified": {...} | None}} summed over the rows."""
    out: dict = {}
    for r in stages:
        y = out.setdefault(int(r["fiscal_year"]), {"stages": {}, "modified": None})
        s = y["stages"].setdefault(r["stage"], {"publication_date": r["publication_date"],
                                                "ps": 0.0, "otps": 0.0, "positions": 0.0})
        s["ps"] += _f(r["ps"])
        s["otps"] += _f(r["otps"])
        s["positions"] += _f(r["positions"])
    for y in out.values():
        y["stages"] = {k: _stage(v) for k, v in y["stages"].items()}
    for r in modified:
        y = out.get(int(r["fiscal_year"]))
        if y is None:
            continue
        m = y["modified"] or {"total": 0.0, "positions": 0.0}
        m["total"] += _f(r["total"])
        m["positions"] += _f(r["positions"])
        y["modified"] = m
    return out


def _lines(stages, modified, fy: int) -> list:
    """The year's code lines, largest Adopted first: each with its stages, OMB's
    modified, and the prior year's Adopted (`new` when the line had none)."""
    lines: dict = {}
    for r in stages:
        if int(r["fiscal_year"]) not in (fy, fy - 1):
            continue
        ln = lines.setdefault(_code_key(r), {"budget_code": r["budget_code"], "name": r["name"],
                                             "savings": bool(r["savings"]), "stages": {},
                                             "prior_adopted": None, "modified": None, "_now": False})
        if int(r["fiscal_year"]) == fy:
            ln["_now"] = True
            ln["name"] = r["name"] or ln["name"]
            ln["stages"][r["stage"]] = _stage(r)
        elif r["stage"] == "Adopted":
            ln["prior_adopted"] = _f(r["ps"]) + _f(r["otps"])
    for r in modified:
        ln = lines.get(_code_key(r))
        if ln is not None and int(r["fiscal_year"]) == fy:
            ln["modified"] = {"total": _f(r["total"]), "positions": _f(r["positions"])}
    out = [ln for ln in lines.values() if ln.pop("_now")]
    for ln in out:
        ln["new"] = ln["prior_adopted"] is None
    return sorted(out, key=lambda ln: (-(ln["stages"].get("Adopted") or {}).get("total", 0), ln["budget_code"]))


async def _unit(org_id: str, unit: str, fiscal_year: Optional[int], code: Optional[str] = None) -> dict:
    numbers = await _agency_numbers(org_id)
    if not numbers:
        return _empty(org_id=org_id, unit=unit, reason="no OMB budget rows for this organisation")
    stages, modified = await _code_rows(numbers, unit, code)
    if not stages:
        return _empty(org_id=org_id, unit=unit, budget_code=code,
                      reason="no OMB budget rows for this " + ("budget code" if code else "unit"))
    by = _year_rows(stages, modified)
    years = sorted(by)
    _, default = await _years()
    fy = fiscal_year if fiscal_year in by else (default if default in by else years[-1])
    unit_name = await _rows(
        "SELECT unit_name FROM budget_stage_uoa WHERE agency_number = ANY($1::text[]) AND unit_number = $2 "
        "ORDER BY publication_date DESC LIMIT 1", [numbers, unit])
    out = {"available": True, "source": SOURCE, "modified_rule": ombbudget.MODIFIED_RULE,
           "org_id": org_id, "unit_number": unit, "unit_name": unit_name[0]["unit_name"] if unit_name else None,
           "fiscal_year": fy, "latest_year": default, "years": years,
           "stages": by[fy]["stages"], "modified": by[fy]["modified"],
           "by_year": [{"fiscal_year": y, **by[y]} for y in years]}
    if code:
        out["budget_code"] = code
        # A code's savings line is a second row under the same number: listed apart.
        out["lines"] = _lines(stages, modified, fy)
        out["name"] = next((ln["name"] for ln in out["lines"] if not ln["savings"]), None) or \
            next((r["name"] for r in reversed(stages)), None)
    else:
        out["codes"] = _lines(stages, modified, fy)
    return out


@router.get("/org/{org_id}/unit/{unit}", summary="One unit of appropriation: its budget codes at each stage")
async def unit(org_id: str, unit: str, fiscal_year: Optional[int] = None):
    try:
        return await _memo(f"unit:{org_id}:{unit}:{fiscal_year}", lambda: _unit(org_id, unit, fiscal_year))
    except asyncpg.exceptions.UndefinedTableError:
        return _empty(org_id=org_id, unit=unit)
    except Exception as e:
        logger.error(f"[budget stages] unit {org_id}/{unit} failed: {exc_str(e)}")
        return _failed(org_id=org_id, unit=unit)


@router.get("/org/{org_id}/unit/{unit}/code/{code}", summary="One budget code at each stage, over the years")
async def budget_code(org_id: str, unit: str, code: str, fiscal_year: Optional[int] = None):
    try:
        return await _memo(f"code:{org_id}:{unit}:{code}:{fiscal_year}",
                           lambda: _unit(org_id, unit, fiscal_year, code))
    except asyncpg.exceptions.UndefinedTableError:
        return _empty(org_id=org_id, unit=unit, budget_code=code)
    except Exception as e:
        logger.error(f"[budget stages] code {org_id}/{unit}/{code} failed: {exc_str(e)}")
        return _failed(org_id=org_id, unit=unit, budget_code=code)


def _with(s: Optional[dict], fringe: Optional[float], factor: Optional[float], fringe_on: bool) -> Optional[dict]:
    """One stage's figures with OMB's fringe allocation added to PS (`fringe_on`) and in
    constant dollars (`factor`, ombbudget.real_factor). A stage with no allocation is
    marked `fringe_missing`, its PS left as salaries."""
    if s is None:
        return None
    s = dict(s)
    if fringe_on:
        if fringe is None:
            s["fringe"], s["fringe_missing"] = None, True
        else:
            s["fringe"] = fringe
            s["ps"] += fringe
            s["total"] += fringe
            s["ps_per_position"] = (s["ps"] / s["positions"]) if s["positions"] else None
    if factor:
        for k in ("ps", "otps", "total", "ps_per_position", "fringe"):
            if s.get(k) is not None:
                s[k] *= factor
    return s


def _adjust(p: dict, fringe_on: bool, real: Optional[str]) -> dict:
    """The agency payload with fringe in PS (T9) and/or in constant dollars (T10). Pure:
    the cached payload is copied, never changed, and every figure is adjusted HERE, so
    the page formats and never computes."""
    if not p.get("available") or not (fringe_on or real):
        return p
    p = copy.deepcopy(p)
    fr = p.get("fringe") or {}
    fringe_on = bool(fringe_on and fr.get("available"))
    real = real if real in ombbudget.INDEXES else None
    fac = (lambda y: ombbudget.real_factor(real, y)[0]) if real else (lambda y: None)
    fy = p["fiscal_year"]
    for y in p["by_year"]:
        fy_ = y["fiscal_year"]
        y["stages"] = {st: _with(s, (fr.get("by_year", {}).get(str(fy_)) or {}).get(st), fac(fy_), fringe_on)
                       for st, s in y["stages"].items()}
    p["stages"] = next((y["stages"] for y in p["by_year"] if y["fiscal_year"] == fy), {})
    orgs = fr.get("orgs") or {}

    def row(r):
        if not r:
            return r
        o = orgs.get(str(r["org_id"])) or {}
        r["adopted"] = _with(r["adopted"], o.get("now"), fac(fy), fringe_on)
        r["prior_adopted"] = _with(r.get("prior_adopted"), o.get("prior"), fac(fy - 1), fringe_on)
        a, b = r["adopted"], r["prior_adopted"]
        if b:
            same = not fringe_on or (a.get("fringe_missing") == b.get("fringe_missing"))
            r["change"] = {k: ((a[k] / b[k] - 1) if b[k] and same else None) for k in ("ps", "otps", "total", "positions")}
            r["change"]["positions"] = (a["positions"] / b["positions"] - 1) if b["positions"] else None
        return r
    p["self"] = row(p.get("self"))
    p["peers"] = [row(r) for r in p.get("peers", [])]
    if p.get("citywide", {}).get("adopted"):
        fringe_all = sum(v["now"] for v in orgs.values() if v.get("now")) if fringe_on else None
        p["citywide"]["adopted"] = _with(p["citywide"]["adopted"], fringe_all, fac(fy), fringe_on)
    f = fac(fy)
    if f:
        for u in p.get("units", []):
            u["ps"], u["otps"] = u["ps"] * f, u["otps"] * f
        for o in p.get("object_classes", []):
            o["amount"] *= f
        for c in p.get("citywide_adopted", []):
            c["total"] *= fac(c["fiscal_year"]) or 1
        base = p.get("trend_base_year")
        if base:
            fb = fac(base)
            for t in p.get("trend", []):
                ratio = (fac(t["fiscal_year"]) or 1) / (fb or 1)
                t["agency"] = t["agency"] * ratio if t["agency"] is not None else None
                t["citywide"] = t["citywide"] * ratio if t["citywide"] is not None else None
        fund = p.get("funding") or {}
        for y in fund.get("by_year", []):
            fy_f = fac(y["fiscal_year"]) or 1
            for s in y["stages"].values():
                for part in (s, s["ps"], s["otps"]):
                    for k in ("total", "city", "federal", "state", "other"):
                        part[k] *= fy_f
        plans = p.get("plans") or {}
        for st in plans.get("steps", []):
            for k in ("total", "ps", "otps", "change"):
                if st.get(k) is not None:
                    st[k] *= f
            for kind in st.get("changes", {}).values():
                kind["total"] *= f
                for i in kind["items"]:
                    i["amount"] *= f
        for rows_ in plans.get("across", {}).values():
            last = None
            for r in rows_:
                fr_ = fac(r["fiscal_year"]) or 1
                for k in ("total", "ps", "otps"):
                    if r.get(k) is not None:
                        r[k] *= fr_
                r["change"] = (r["total"] / last["total"] - 1) if last and last["total"] and last["fiscal_year"] == r["fiscal_year"] - 1 else None
                last = r
        if fund.get("available"):
            fund["stages"] = next((y["stages"] for y in fund["by_year"] if y["fiscal_year"] == fy), {})
            for v in fund.get("orgs", {}).values():
                for k in ("total", "city", "federal", "state", "other"):
                    v[k] *= f
    p["adjusted"] = {"fringe": fringe_on, "real": real, "real_label": ombbudget.INDEXES.get(real),
                     "base_year": ombbudget.real_factor(real, fy)[1] if real else None}
    return p


@router.get("/org/{org_id}", summary="One agency's budget at each stage, with peers, plan and headcount")
async def agency(org_id: str, fiscal_year: Optional[int] = None,
                 vs: Optional[str] = Query(None, description="comma-separated org ids to compare with"),
                 group: Optional[str] = Query(None, description="a mission group to compare with (T12)"),
                 fringe: bool = Query(False, description="add OMB's fringe allocation to PS (T9)"),
                 real: Optional[str] = Query(None, description="constant dollars: nyc_cpi, us_cpi or sl_deflator (T10)")):
    peers = [p.strip() for p in (vs or "").split(",") if p.strip().isdigit()][:12]
    group = group if group in ombbudget.mission_groups() else None
    try:
        p = await _memo(f"org:{org_id}:{fiscal_year}:{','.join(peers)}:{group}",
                        lambda: _agency(org_id, fiscal_year, peers, group))
        return _adjust(p, fringe, real)
    except asyncpg.exceptions.UndefinedTableError:
        return _empty(org_id=org_id)
    except Exception as e:
        logger.error(f"[budget stages] agency {org_id} failed: {exc_str(e)}")
        return _failed(org_id=org_id)
