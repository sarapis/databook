"""OMB's Expense Budget, read ONE PUBLICATION AT A TIME: the budget explorer's one owner.

⚠⚠ THE TRAP (2026-10-12, mcp_server.py). `expensebudgetonnycopendata` (NYC Open Data
mwzb-yiwb) holds every PUBLICATION of the City's expense budget, each a full snapshot
of the plan: for one fiscal year, a Preliminary (January or February), an Executive
(April or May) and an Adopted (June). Summing a fiscal year over its publications made
every agency about three times too big (DSNY "FY2027 Total Adopted $5,963,890,968"
against Checkbook's $2,136,988,620), and the MCP budget tools were moved off the
table for it. Read here, a figure is always ONE publication's.

⚠ THE COLUMN. In a publication, the stage figure for its own `Fiscal Year` is
`Financial Plan Amount` (and `Financial Plan Position`). `Adopted Budget Amount` and
`Current Modified Budget Amount` in the same rows are the PREVIOUS year's adopted
and modified budget. Measured 2026-10-27 against Checkbook, which reconciles:
citywide FY2026, June 2025 publication, PS $60.01B + OTPS $57.78B = $117.79B =
Checkbook's FY2026 adopted; EEPC $1,519,493 + $86,555 = $1,606,048, to the dollar.

The tables `build_budget_stages.py` writes, and `routers/budget_stages.py` reads,
are this module's: no other code reads the raw table for a total
(test_omb_budget.py).
"""

import csv
import os
import re
from typing import Optional

TABLE = "expensebudgetonnycopendata"

# A publication's stage, from its month. OMB publishes the Preliminary budget in
# January (February in 2018 and 2022), the Executive in April (May in 2025 and 2026)
# and the Adopted in June: measured over all 32 publications, 2016-04 to 2026-06.
STAGE_BY_MONTH = {1: "Preliminary", 2: "Preliminary", 3: "Preliminary",
                  4: "Executive", 5: "Executive", 6: "Adopted"}
STAGES = ("Preliminary", "Executive", "Adopted")


# A year's MODIFIED budget is OMB's figure in the NEXT year's Adopted publication:
# `Current Modified Budget Amount` there is the year just closing, as modified by June.
# It reaches budget codes, which Checkbook's modified does not split the same way.
# Measured 2026-10-29: EEPC FY2026 $1,393,927 in both to the dollar; citywide $129.23B
# against Checkbook's $129.36B (0.1%: Checkbook closes later). The newest year has no
# next Adopted publication yet, so it has no OMB modified figure.
MODIFIED_RULE = "the next fiscal year's Adopted publication, Current Modified Budget Amount"


def modified_year(fiscal_year: int) -> int:
    """The fiscal year whose Adopted publication carries `fiscal_year`'s modified budget."""
    return int(fiscal_year) + 1


def stage_of(publication_date):
    """'20250630' -> 'Adopted'. A publication in any other month (none yet) is not
    one of the three stages and is left out rather than guessed."""
    s = str(publication_date or "")
    if len(s) < 6 or not s[:6].isdigit():
        return None
    return STAGE_BY_MONTH.get(int(s[4:6]))


# A financial PLAN, from its publication month: the three stages, plus OMB's November
# plan, the one plan update that is not an Expense Budget publication (T8,
# build_budget_plans.py). The January plan IS the Preliminary publication.
PLANS = ("November", "Preliminary", "Executive", "Adopted")


def plan_of(publication_date):
    """'20251117' -> 'November'; any stage month -> its stage (stage_of)."""
    s = str(publication_date or "")
    if len(s) >= 6 and s[:6].isdigit() and int(s[4:6]) in (10, 11, 12):
        return "November"
    return stage_of(publication_date)


def num(col: str) -> str:
    """A text amount as numeric; a value that is not a number counts as NULL."""
    return f"CASE WHEN pg_input_is_valid({col}::text, 'numeric') THEN {col}::text::numeric END"


def stage_sql(col: str = '"Publication Date"') -> str:
    """The stage as SQL, the same rule as stage_of()."""
    m = f"substr({col}::text, 5, 2)"
    return (f"CASE WHEN {m} IN ('01','02','03') THEN 'Preliminary' "
            f"WHEN {m} IN ('04','05') THEN 'Executive' WHEN {m} = '06' THEN 'Adopted' END")


PS_FLAG = '"Personal Service/Other Than Personal Service Indicator"'


def ps_otps(rows: list) -> dict:
    """{ps, otps, positions, total} from a stage's rows ({ps_flag, amount, positions})."""
    out = {"ps": 0.0, "otps": 0.0, "positions": 0.0}
    for r in rows:
        flag = (r.get("ps_flag") or "").strip().upper()
        amt = float(r.get("amount") or 0)
        if flag == "P":
            out["ps"] += amt
        else:
            out["otps"] += amt
        out["positions"] += float(r.get("positions") or 0)
    out["total"] = out["ps"] + out["otps"]
    return out


# Budget units that are not an agency's budget: Pension Contributions (095),
# Miscellaneous (098), Debt Service (099) and the citywide lines numbered 99 plus a
# letter (99C Citywide Savings Initiatives, 99D Prior Year Payables, 99P Energy and
# 99S Lease Adjustment). Measured over the FY2017-FY2027 publications, 2026-10-28.
# OMB pads the number in some years ('98' in FY2017, '098' later), so the rule reads
# its leading digits.
NOT_AGENCY_NUMBERS = (95, 98, 99)


def _lead(number) -> Optional[int]:
    m = re.match(r"\s*(\d+)", str(number or ""))
    return int(m.group(1)) if m else None


def kind(agency_numbers, agency_name) -> str:
    """'agency', 'community_board' or 'not_agency' for one budget unit (its
    comma-separated OMB agency numbers and its name). The pages list each kind
    apart, and peers are only ever agencies."""
    nums = [_lead(n) for n in str(agency_numbers or "").split(",") if n.strip()]
    if nums and all(n in NOT_AGENCY_NUMBERS for n in nums):
        return "not_agency"
    if re.search(r"\bCOMMUNITY BOARD\b", str(agency_name or "").upper()):
        return "community_board"
    return "agency"


def name_key(name) -> str:
    """The folding both budget sources' names are compared on: upper case, inner
    whitespace collapsed. Nothing fuzzier (agencyalias's rule)."""
    return " ".join(str(name or "").split()).upper()


def join_to_omb(rows: list, omb_names: dict, sum_keys: list, label_key: str) -> list:
    """Checkbook's agency rows, each on the organisation OMB names in the SAME year.

    ⚠ WHY (2026-10-28). agencyalias resolves Checkbook's strings against the
    register, and the register's names differ from the City's budget books: 64 of
    Checkbook's FY2026 rows ("Manhattan Community Board #6", "OFFICE OF RACIAL
    EQUITY") resolved to nothing, and one ("Public Administrator-Kings County")
    to a different id from OMB's. The Budget page then listed 65 organisations twice,
    once from each source. OMB's Expense Budget names the same units in the same
    words, so a row whose org is not one of OMB's that year takes the org of the OMB
    unit with the same name. Exact after `name_key`, never fuzzy; a row that matches
    nothing keeps what it had.

    `omb_names` is {name_key(OMB agency name): org id} for that year. Rows that land
    on one org are merged (sum_keys summed, spellings joined): New York Research
    Libraries and New York Public Library are OMB's 035 and 037, one org.
    """
    omb_orgs = {str(v) for v in omb_names.values()}
    out, by_org = [], {}
    for r in rows:
        r = dict(r)
        if str(r.get("org_id") or "") not in omb_orgs:
            for sp in (r.get("spellings") or [r.get("agency")]):
                hit = omb_names.get(name_key(sp))
                if hit is not None:
                    r["org_id"], r["org_from"] = hit, "omb_name"
                    break
        oid = str(r["org_id"]) if r.get("org_id") is not None else None
        g = by_org.get(oid) if oid else None
        if g is None:
            out.append(r)
            if oid:
                by_org[oid] = r
            continue
        keep = r if float(r.get(label_key) or 0) > float(g.get(label_key) or 0) else g
        for k in sum_keys:
            g[k] = float(g.get(k) or 0) + float(r.get(k) or 0)
        g["spellings"] = list(dict.fromkeys((g.get("spellings") or [g.get("agency")])
                                            + (r.get("spellings") or [r.get("agency")])))
        g["agency"] = keep.get("agency")
    return out


# Agencies of similar size are those within TWICE this one's adopted budget either way:
# the agency user's answer to the Civil Service Reform site's Q27 (2026-10-31, task T12),
# narrower than the 3x the explorer first used.
PEER_WITHIN = 2.0


def suggest_peers(adopted_by_org: dict, org_id, n: int = 7, within: float = PEER_WITHIN,
                  agencies: Optional[set] = None) -> tuple:
    """(peer org ids, basis): the explorer's suggested comparisons (any agency can
    still be added). `adopted_by_org` is {org_id: adopted total} for one fiscal year;
    `agencies`, when given, is the org ids that are agencies (kind()), so Debt
    Service, Pension Contributions and Miscellaneous are never anyone's peer.

    basis 'similar': agencies within `within` (PEER_WITHIN) times this one's budget,
    nearest by ratio. basis 'nearest': fewer than three are that close (the Department of
    Education, 2026-10-28), so the `n` nearest by size, and the page says so."""
    mine = adopted_by_org.get(org_id)
    if not mine or mine <= 0:
        return [], None
    near = []
    for oid, v in adopted_by_org.items():
        if oid == org_id or not v or v <= 0:
            continue
        if agencies is not None and str(oid) not in agencies:
            continue
        near.append((max(v, mine) / min(v, mine), str(oid)))
    near.sort()
    close = [oid for r, oid in near if r <= within][:n]
    if len(close) >= 3:
        return close, "similar"
    return [oid for _, oid in near[:n]], "nearest"


# ── seeds: mission groups (T12) and price indexes (T10) ─────────────────────────

_SEED_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "seed")
MISSION_SEED = os.path.join(_SEED_DIR, "budget_mission_groups.csv")
PRICE_SEED = os.path.join(_SEED_DIR, "price_indexes.csv")
_seeds: dict = {}


def _read_seed(path: str) -> list:
    """A seed's rows, its `#` comment header skipped (agencyalias._load's rule)."""
    if path not in _seeds:
        with open(path, newline="", encoding="utf-8") as fh:
            _seeds[path] = list(csv.DictReader(l for l in fh if not l.lstrip().startswith("#")))
    return _seeds[path]


def agency_key(number) -> str:
    """OMB's agency number as the seeds key it: three digits ('98' and '098' are one)."""
    n = _lead(number)
    return f"{n:03d}" if n is not None else ""


def mission_groups() -> dict:
    """{group: [agency numbers]} in the seed's order (api/seed/budget_mission_groups.csv)."""
    out: dict = {}
    for r in _read_seed(MISSION_SEED):
        out.setdefault(r["group"].strip(), []).append(agency_key(r["agency_number"]))
    return out


def group_of(agency_numbers) -> Optional[str]:
    """The mission group of a budget unit (its comma-separated agency numbers), or None."""
    mine = {agency_key(n) for n in str(agency_numbers or "").split(",") if n.strip()}
    for g, members in mission_groups().items():
        if mine & set(members):
            return g
    return None


# The three inflation options (T10): key -> how the page names it. The values are
# fiscal-year means written by refresh_price_indexes.py.
INDEXES = {"nyc_cpi": "NYC-area CPI", "us_cpi": "U.S. CPI", "sl_deflator": "State and local government deflator"}


def price_indexes() -> dict:
    """{series: {fiscal year: index}}."""
    out: dict = {}
    for r in _read_seed(PRICE_SEED):
        out.setdefault(r["series"], {})[int(r["fiscal_year"])] = float(r["value"])
    return out


def real_factor(series: str, fiscal_year: int) -> tuple:
    """(factor, base year): multiply a fiscal year's dollars by `factor` for the base
    year's dollars, the newest year the index has. A year after it (an adopted budget
    for a year still under way, the plan's out-years) carries the base year's index:
    it is not deflated by a forecast. None for a year before the index starts."""
    idx = price_indexes().get(series) or {}
    if not idx:
        return None, None
    base = max(idx)
    v = idx.get(int(fiscal_year)) if int(fiscal_year) <= base else idx[base]
    return ((idx[base] / v) if v else None), base
