"""Build the budget explorer's plan tables from four more OMB datasets on NYC Open Data.

The explorer (/finances/budget/agency/{id}, routers/budget_stages.py) reads OMB's
Expense Budget one publication at a time (build_budget_stages.py). The Civil Service
Reform site's answers (tasks T8, T9, T13) asked for what that dataset does not carry:

- `budget_stage_funding` (T13): each publication's City, Federal, State and other
  funds per agency, PS and OTPS apart. "Expense Budget Funding - All Source"
  (39g5-gbp3) has the SAME publications as the Expense Budget and the same totals:
  FY2026 Adopted, $117,791,473,676 in both, to the dollar (2026-11-02).
- `budget_fringe` (T9): OMB's Additional Costs Allocation (u42g-qjaj), the fringe
  benefits OMB budgets centrally, allocated back to each agency. Published each
  spring for the coming year's Preliminary and Executive budgets, the current year's
  forecast and the last year's actual (FY2022 onward). There is no allocation of an
  ADOPTED budget; the page says the Executive's is used for it.
- `budget_plan_forecast` (T8): every financial plan's figure for the year under way and
  the years after, all funds: the November plan (Expense Financial Plan - Qtr1,
  sqmu-2ixd), the January and June plans (- Adpt\\Prel, e4p3-6ecr) and the April plan
  (- Exec, x5tk-fa54). ⚠ Not the Expense Budget's "Current Modified Budget Amount": in
  a publication it lags a plan behind. Measured 2026-11-02, EEPC's FY2026: OMB took
  $180K of savings in April; the April plan says $1,426K, the Executive publication's
  modified still $1,606,048. The June plan, $1,394K, is the June modified, $1,393,927.
  ⚠ The plan year is read from the PUBLICATION DATE (November of Y plans FY Y+1, January
  to June of Y plan FY Y), never the files' "Fiscal Year 1": three of the ten November
  publications (2018, 2019, 2021) label the year before.
- `budget_plan_change` (T8): each plan's City-funds changes against the plan before it
  (Financial Plan Baseline & Initiatives By Funding, e64w-ctmw): new needs and
  re-estimates, savings programs, Council initiatives, each named.

OMB publishes the fringe allocation, the November plan and the plan changes in
THOUSANDS; they are stored in dollars, so every money figure the explorer serves is
in one unit. Each fetch is hashed (modules/provenance) and archived (modules/rawarchive)
like every City fetch, and recorded against its table.

Registered on expensebudgetonnycopendata in data_scheduler.POST_INGEST_HOOKS (OMB
publishes these with the budget), and run monthly by cron for the November plan:
`docker compose run --rm --no-deps api python build_budget_plans.py --apply`.
Guarded by test_budget_plans.py.
"""
import argparse
import asyncio
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from modules import dbcreds, ombbudget, provenance, rawarchive
except ImportError:                                  # pragma: no cover
    import dbcreds, ombbudget, provenance, rawarchive  # noqa: E401
try:
    from config import Config
except ImportError:
    Config = None

UA = "Databook (databook.nyc; sarapis.org) budget explorer"
LIMIT = 200000
BASE = "https://data.cityofnewyork.us/resource/{id}.json?$limit=" + str(LIMIT) + "&$order=:id"

# source -> (dataset id, its name, the table it builds)
SOURCES = {
    "funding": ("39g5-gbp3", "Expense Budget Funding - All Source", "budget_stage_funding"),
    "fringe": ("u42g-qjaj", "Additional Costs Allocation", "budget_fringe"),
    "plan_november": ("sqmu-2ixd", "Expense Financial Plan - Qtr1", "budget_plan_forecast"),
    "plan_jan_june": ("e4p3-6ecr", "Expense Financial Plan - Adpt\\Prel", "budget_plan_forecast"),
    "plan_april": ("x5tk-fa54", "Expense Financial Plan - Exec", "budget_plan_forecast"),
    "plan_changes": ("e64w-ctmw", "Financial Plan Baseline & Initiatives By Funding", "budget_plan_change"),
}
TABLES = tuple(dict.fromkeys(v[2] for v in SOURCES.values()))

# What each kind of plan change is (e64w-ctmw `init_type`, measured 2026-11-02 over every
# publication since February 2018). BAS is the baseline: the previous plan's figure, the
# point a change is measured from, never a change itself. EIRS, SAVP and CIS are
# SUBTOTALS, one unnamed row per publication and agency equal to its named rows (EIR in
# 2,283 of 2,283 pairs, CI in 315 of 315, SAV in 175 of 176): counted with them, every
# new need and saving would count twice. PEG/PEGR and CSP/CSPR are not subtotals of
# each other (0 of 7 and 4 of 105 pairs equal), so both of each pair are changes.
CHANGE_KIND = {
    "BAS": "baseline", "EIRS": "subtotal", "SAVP": "subtotal", "CIS": "subtotal",
    "EIR": "new_need",                                # Expenditure Increases / Re-estimates
    "SAV": "savings", "PEG": "savings",               # Savings Program; Program to Eliminate the Gap
    "CI": "council", "CSP": "other", "CSPR": "other", "PEGR": "other",
}
KIND_LABEL = {"new_need": "New needs and re-estimates", "savings": "Savings",
              "council": "Council initiatives", "other": "Other adjustments"}


def fetch(source: str) -> tuple[list[dict], dict]:
    """(rows, provenance digest with the raw body) of one dataset. Raises on an empty
    or truncated answer."""
    sid = SOURCES[source][0]
    url = BASE.format(id=sid)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as resp:
        body = resp.read()
    src = provenance.digest(body, url)
    rows = json.loads(body)
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"{sid}: an empty or unreadable answer")
    if len(rows) >= LIMIT:
        raise RuntimeError(f"{sid}: {len(rows)} rows, the answer was truncated")
    return rows, {**src, "body": body}


def _n(v) -> float:
    try:
        return float(str(v).replace(",", "")) if v not in (None, "") else 0.0
    except ValueError:
        return 0.0


def _s(v) -> str:
    return " ".join(str(v or "").split())


def _fy(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def funding_rows(raw: list[dict]) -> list[tuple]:
    """One row per (publication, fiscal year, agency, PS or OTPS): its funds, in dollars."""
    out: dict = {}
    for r in raw:
        pub, fy = _s(r.get("publication_date")), _fy(r.get("fiscal_year"))
        stage = ombbudget.stage_of(pub)
        if not stage or fy is None:
            continue
        ps = "P" if _s(r.get("personal_service_other_than_personal_service_indicator")).upper() == "P" else "O"
        k = (pub, stage, fy, _s(r.get("agency_number")), ps)
        o = out.setdefault(k, [_s(r.get("agency_name")), 0.0, 0.0, 0.0, 0.0, 0.0])
        total, city = _n(r.get("total_financial_plan_amount")), _n(r.get("city_funds_financial_plan_amount"))
        fed, state = _n(r.get("federal_funds_financial_plan_amount")), _n(r.get("state_funds_financial_plan_amount"))
        o[1] += total
        o[2] += city
        o[3] += fed
        o[4] += state
        # Everything else: inter-fund agreements (capital), intra-city sales, other
        # categorical and community development. Total minus the three, so the four add up.
        o[5] += total - city - fed - state
    return [(*k, *v) for k, v in out.items()]


def fringe_rows(raw: list[dict]) -> list[tuple]:
    """One row per (publication, plan, fiscal year, agency, category), in dollars."""
    out: dict = {}
    for r in raw:
        fy = _fy(r.get("fisc_yr"))
        if fy is None:
            continue
        k = (_s(r.get("pub_dt")), _s(r.get("act_pln")), fy, _s(r.get("agy_cd")), _s(r.get("cst_cat")))
        o = out.setdefault(k, [_s(r.get("agy_nm")), 0.0, 0.0])
        o[1] += _n(r.get("ttl_amt")) * 1000
        o[2] += _n(r.get("city_amt")) * 1000
    return [(*k, *v) for k, v in out.items()]


# A plan's agency lines that are totals (the same numbering in every publication of the
# three plan files since 2016): the department, its PS and its OTPS.
PLAN_LINES = {"704": "total", "707": "ps", "719": "otps"}
# The three files name their fields differently: (publication, agency, line, years 1-5).
PLAN_FIELDS = {
    "plan_november": ("publication_date", "agency_number", "line_number", "agency_name",
                      ("year_1_forecast", "year_2_estimate", "year_3_estimate", "year_4_estimate")),
    "plan_april": ("publication_date", "agency_number", "line_number", "agency_name",
                   ("year_1_forecast", "year_2_estimate", "year_3_estimate", "year_4_estimate", "year_5_estimate")),
    "plan_jan_june": ("pub_date", "agency_cd", "lineno", "agency_name",
                      ("year1_frcst", "year2_amt", "year3_amt", "year4_amt", "year5_amt")),
}


def pub_key(d) -> str:
    """'20251117' or '04/25/2019' (the April file, once) -> 'YYYYMMDD'."""
    d = _s(d)
    if "/" in d and len(d) >= 10:
        return d[6:10] + d[0:2] + d[3:5]
    return d[:8]


def plan_year(pub: str):
    """The fiscal year a plan publication is the year-1 plan of: November of Y plans
    FY Y+1, January to June of Y plan FY Y."""
    if len(pub) < 6 or not pub[:6].isdigit():
        return None
    y, m = int(pub[:4]), int(pub[4:6])
    return y + 1 if m >= 7 else y


def forecast_rows(source: str, raw: list[dict]) -> list[tuple]:
    """One row per (publication, agency, fiscal year): total, PS and OTPS, in dollars."""
    pf, af, lf, nf, years = PLAN_FIELDS[source]
    out: dict = {}
    for r in raw:
        what = PLAN_LINES.get(_s(r.get(lf)))
        pub = pub_key(r.get(pf))
        fy1 = plan_year(pub)
        plan = ombbudget.plan_of(pub)
        if not what or fy1 is None or not plan:
            continue
        o = out.setdefault((pub, plan, fy1, _s(r.get(af))), {"name": _s(r.get(nf))})
        o[what] = [(_n(r.get(c)) * 1000 if r.get(c) not in (None, "") else None) for c in years]
    rows = []
    for (pub, plan, fy1, ag), o in out.items():
        n = max(len(o.get(w) or []) for w in ("total", "ps", "otps"))
        for i in range(n):
            vals = [(o[w][i] if w in o and i < len(o[w]) else None) for w in ("total", "ps", "otps")]
            if vals[0] is None:
                continue
            rows.append((pub, plan, fy1, fy1 + i, ag, o["name"], *vals))
    return rows


def change_rows(raw: list[dict]) -> list[tuple]:
    """One row per plan change as OMB lists it, in dollars, with its kind."""
    rows = []
    for r in raw:
        fy1 = _fy(r.get("fiscal_year"))
        pub = _s(r.get("pub_date"))
        if fy1 is None or not pub:
            continue
        t = _s(r.get("init_type")).upper()
        rows.append((pub, ombbudget.plan_of(pub), fy1, _s(r.get("agency_cd")), _s(r.get("agency_name")),
                     t, CHANGE_KIND.get(t, "other"), _s(r.get("init_grp")), _s(r.get("record_id")) or None,
                     _s(r.get("init_nm")) or None, _s(r.get("init_desc")) or None, _s(r.get("init_sav_type")) or None,
                     _s(r.get("funding")) or None,
                     *(_n(r.get(f"fy{i}_amt")) * 1000 for i in range(1, 6))))
    return rows


DDL = {
    "budget_stage_funding": """CREATE TABLE budget_stage_funding_new (
        publication_date text, stage text, fiscal_year int, agency_number text, ps_flag text,
        agency_name text, total numeric, city numeric, federal numeric, state numeric, other numeric)""",
    "budget_fringe": """CREATE TABLE budget_fringe_new (
        publication_date text, plan text, fiscal_year int, agency_number text, category text,
        agency_name text, total numeric, city numeric)""",
    "budget_plan_forecast": """CREATE TABLE budget_plan_forecast_new (
        publication_date text, plan text, fiscal_year_1 int, fiscal_year int, agency_number text,
        agency_name text, total numeric, ps numeric, otps numeric)""",
    "budget_plan_change": """CREATE TABLE budget_plan_change_new (
        publication_date text, plan text, fiscal_year_1 int, agency_number text, agency_name text,
        init_type text, kind text, init_group text, record_id text, name text, description text,
        savings_type text, funding text, fy1 numeric, fy2 numeric, fy3 numeric, fy4 numeric, fy5 numeric)""",
}
def shape(raw: dict) -> dict:
    """{table: rows} from {source: its fetched rows}."""
    out = {t: [] for t in TABLES}
    for src, rows in raw.items():
        t = SOURCES[src][2]
        if src.startswith("plan_") and src != "plan_changes":
            out[t] += forecast_rows(src, rows)
        else:
            out[t] += {"funding": funding_rows, "fringe": fringe_rows, "plan_changes": change_rows}[src](rows)
    return out
INDEXES = (
    "CREATE INDEX ON budget_stage_funding_new (agency_number, fiscal_year)",
    "CREATE INDEX ON budget_fringe_new (agency_number, fiscal_year)",
    "CREATE INDEX ON budget_plan_forecast_new (agency_number, fiscal_year)",
    "CREATE INDEX ON budget_plan_change_new (agency_number, fiscal_year_1)",
)

# The funding split covers the same budget as the Expense Budget: a publication whose
# funds do not total the stage's figure (beyond rounding) is refused, never served beside it.
FUNDING_CHECK_SQL = """
SELECT count(*) FROM (
    SELECT f.publication_date, f.agency_number, sum(f.total) t
    FROM budget_stage_funding_new f GROUP BY 1, 2) f
JOIN (SELECT publication_date, agency_number, sum(ps) + sum(otps) t FROM budget_stage_agency GROUP BY 1, 2) a
  USING (publication_date, agency_number)
WHERE abs(f.t - a.t) > 1
"""


class _Rollback(Exception):
    def __init__(self, result):
        self.result = result


async def build(conn, apply: bool = False, raw=None, sources=None) -> dict:
    """Fetch, shape and swap the four tables in ONE transaction: a dry run, a refused
    build or an error rolls it all back (CLAUDE.md: dry runs touch nothing)."""
    if raw is None:
        raw, sources = {}, {}
        for src in SOURCES:
            raw[src], sources[src] = await asyncio.to_thread(fetch, src)
    shaped = shape(raw)
    counts = {t: len(v) for t, v in shaped.items()}
    out = None
    try:
        async with conn.transaction():
            for t in TABLES:
                await conn.execute(f"DROP TABLE IF EXISTS {t}_new")
                await conn.execute(DDL[t])
                cols = [c.split()[0] for c in DDL[t].split("(", 1)[1].rsplit(")", 1)[0].split(",")]
                await conn.copy_records_to_table(f"{t}_new", records=shaped[t], columns=cols)
            for sql in INDEXES:
                await conn.execute(sql)
            empty = [t for t, n in counts.items() if not n]
            if empty:
                raise _Rollback({"status": "fail", "error": f"built 0 rows: {', '.join(empty)}", "rows": counts})
            if await conn.fetchval("SELECT to_regclass('public.budget_stage_agency') IS NOT NULL"):
                off = await conn.fetchval(FUNDING_CHECK_SQL)
                if off:
                    raise _Rollback({"status": "fail", "rows": counts,
                                     "error": f"{off} publication-agencies' funds do not total the Expense Budget"})
            for t in TABLES:
                if await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", f"public.{t}"):
                    live = await conn.fetchval(f"SELECT count(*) FROM {t}")
                    if live and counts[t] < live * 0.5:
                        raise _Rollback({"status": "fail", "rows": counts,
                                         "error": f"refusing swap: {t} {counts[t]} vs {live} live"})
            if not apply:
                raise _Rollback({"status": "dry-run", "rows": counts})
            for t in TABLES:
                await conn.execute(f"DROP TABLE IF EXISTS {t}")
                await conn.execute(f"ALTER TABLE {t}_new RENAME TO {t}")
    except _Rollback as r:
        out = r.result
    if out is None:
        out = {"status": "ok", "rows": counts}
        for t in TABLES:
            await conn.execute(f"ANALYZE {t}")
    # With --apply, every City fetch is archived and recorded, whatever became of the
    # build (a failed load is evidence too). A dry run touches nothing, R2 included.
    for name, src in (sources or {}).items():
        body = src.pop("body", None)
        if not apply:
            continue
        t = SOURCES[name][2]
        if body is not None and rawarchive.configured():
            await rawarchive.archive_async(body, src["sha256"], table=t, source_url=src["url"])
        await provenance.record(conn, t, {"source": src, "status": "success" if out["status"] == "ok" else "fail",
                                          "rows": len(raw[name])})
    return out


async def rebuild_budget_plans_hook(conn):
    res = await build(conn, apply=True)
    print(f"[budget plans] {res['status']}: {res.get('rows')}")
    if res["status"] == "fail":
        raise RuntimeError(f"budget plans build failed: {res.get('error')}")
    return res


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="swap the new tables in (default: dry run)")
    args = ap.parse_args()
    import asyncpg
    cfg = getattr(Config, "db", {}) if Config else {}
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        res = await build(conn, apply=args.apply)
    finally:
        await conn.close()
    for k, v in res.items():
        print(f"{k:7s}: {v}")
    if res["status"] == "fail":
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
