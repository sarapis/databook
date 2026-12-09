"""Review priority: which City contracts are worth a closer look, and why. ONE owner.

Owner decision 2026-10-19 (the Procurement Integrity project): a PUBLIC list of contracts,
rated and sorted so the ones that most deserve scrutiny come first, each with a plain
explanation. The whole project points to things WORTH REVIEWING. It never calls or
implies wrongdoing: a rating is where attention could go, computed from public City data.
`test_review_priority.py` keeps accusatory words out of every surface that shows it.

THE RATING (0-100). Each indicator that fires on a contract gives
    points = weight x severity            (severity 1-3, from the indicator's own rule)
summed over its indicators, times a dollar factor so a large contract outranks a small
one without swamping the rest:
    dollar_factor = clamp(1 + log10(dollars / $100,000), 0.5, 3)
then scaled so the most any contract can reach is 100 (SCALE). A contract no indicator
fires on is 0, which is most of them.

WEIGHTS come from hand-checks of each indicator (docs/integrity/WFA-ASSESSMENT-2026-10.md
§5): how often a sampled case was worth a reviewer's time once data errors were removed.
Only indicators that passed their hand-checks feed the public rating.

Dependency-free on purpose, so tests load it by path.
"""
from __future__ import annotations

import math
import re
from datetime import date

# ---- the M/WBE small purchase limit, by date ---------------------------------------
# The limit the STATUTE allowed, from the day it allowed it (generous on purpose: a
# purchase the law already permitted is never flagged). Researched 2026-10-19:
#   $500,000    until 2022-10-06
#   $1,000,000  from 2022-10-06  NYS Chapter 569 of 2022 (Executive Order 26 told agencies
#                                to use it 2023-02-16; the PPB rule followed 2023-06-03)
#   $1,500,000  from 2023-12-08  NYS S7563 (signed 8 Dec per LegiScan, 18 Dec per the
#                                Senate; the PPB rule followed in January 2024)
# Measured: of 5,021 registered M/WBE small purchases, no AWARD exceeds the limit in
# force under this schedule, and awards above $500k start only after 2022-10-06.
MWBE_LIMITS = ((date(2022, 10, 6), 500_000), (date(2023, 12, 8), 1_000_000), (None, 1_500_000))


def mwbe_limit(d: date | None) -> int:
    """The M/WBE small purchase limit in force on `d` (the highest when undated)."""
    for until, limit in MWBE_LIMITS:
        if until is None or (d is not None and d < until):
            return limit
    return MWBE_LIMITS[-1][1]


# ---- indicators --------------------------------------------------------------------
INDICATORS = {
    "mwbe_grew_past_award_limit": {
        "label": "Grew past the limit it was bought under",
        "weight": 0.5,
        "rule": ("A purchase made without competition under the M/WBE small purchase method grew by amendment "
                 "past the limit that applied when it was awarded. The limit has since risen ($1 million in "
                 "October 2022, $1.5 million in December 2023), and the rules let a purchase grow up to the limit "
                 "in force when it is changed, so this is usually allowed. It is listed because a purchase that "
                 "grew several times over was never competed at its final size."),
        "explanations": ("growth approved under the higher limit, for work that turned out larger than first "
                         "planned; or a record in which an amendment is filed against the wrong contract."),
        "checked": ("Judged against the limit on each amendment's own date, 1 of 123 such purchases went past it "
                    "(by 6%); the rest grew after the limit rose. Weighted at half for that reason."),
    },
    "split_purchase": {
        "label": "Several small purchases that may be one need",
        "weight": 1.0,
        "rule": ("Several M/WBE small purchases from the same vendor to the same agency, close together and "
                 "for the same or similar work, together exceed the method's limit. The rules say one need "
                 "should not be divided to fit under the limit."),
        "explanations": ("genuinely separate needs that share a vendor, such as different sites, or "
                         "different consultant roles bought for different teams."),
        "checked": "4 of 6 sampled groups looked like one need divided; one was different consultant roles, one turned on the limit's date.",
    },
    "emergency_beyond": {
        "label": "An emergency contract that ran long or grew",
        "weight": 0.8,
        "rule": ("A contract awarded by emergency procurement, which skips competition, ran more than a year "
                 "or was amended to more than twice its award. The Comptroller has asked for competition "
                 "where emergency contracts run long."),
        "explanations": ("an emergency the City declared continuing, such as the 2022-24 asylum-seeker "
                         "response, where the City chose to extend rather than rebid."),
        "checked": "5 of 5 sampled cases were real and matched their amendments; all five were asylum-response contracts the Comptroller has reported on.",
    },
    "extended_without_rebid": {
        "label": "Extended without competition, year after year",
        "weight": 0.6,
        "rule": ("The same service from the same vendor to the same agency was extended by negotiated "
                 "acquisition, which skips competition, in three or more fiscal years. An extension is meant "
                 "to keep a service running while a new procurement is prepared; a service extended year after "
                 "year has not been competed in that time."),
        "explanations": ("a new solicitation that took longer than planned, or a service the City must keep "
                         "running while it re-procures a whole program area."),
        "checked": ("6 of 6 sampled chains were one service extended three or more years (a youth program, a "
                    "home-care contract at the same amount each year, a business-outreach contract by "
                    "borough). Whether a new procurement was under way is not in the data, so it is weighted "
                    "at 0.6."),
    },
}
MAX_SEVERITY = 3
MAX_DOLLAR_FACTOR = 3.0
# 100 = one full-weight indicator at its top severity on a contract of $10 million or more.
# Two indicators can fire on one M/WBE purchase, so a score can exceed that and is capped.
SCALE = max(i["weight"] for i in INDICATORS.values()) * MAX_SEVERITY * MAX_DOLLAR_FACTOR

# Words that call or imply wrongdoing. No surface showing the rating may use them
# (test_review_priority.py scans this module, its router, its job and its views).
BANNED_WORDS = ("fraud", "corrupt", "suspicious", "suspect", "kickback", "rigged", "rigging",
                "scheme", "illegal", "abuse", "waste", "steal", "theft", "crooked", "criminal")


def dollar_factor(dollars) -> float:
    d = max(float(dollars or 0), 1.0)
    return min(MAX_DOLLAR_FACTOR, max(0.5, 1 + math.log10(d / 100_000)))


def score(flags) -> int:
    """flags: iterable of (indicator, severity, dollars). The rating, 0-100."""
    raw = sum(INDICATORS[i]["weight"] * min(MAX_SEVERITY, s) * dollar_factor(d) for i, s, d in flags if s > 0)
    return min(100, round(100 * raw / SCALE))


def money(v) -> str:
    return f"${float(v or 0):,.0f}"


# ---- severity rules ----------------------------------------------------------------

def over_limit_severity(value, limit) -> int:
    """How far past the limit: 1 up to 25% over, 2 up to double, 3 beyond."""
    if not limit or not value or value <= limit:
        return 0
    r = value / limit
    return 3 if r > 2 else 2 if r > 1.25 else 1


def emergency_severity(term_days, award, value) -> int:
    """1 for a term over a year, 2 over two years; one more if amendments more than doubled it."""
    s = 2 if (term_days or 0) > 730 else 1 if (term_days or 0) > 365 else 0
    if award and value and value > 2 * award:
        s += 1
    return min(MAX_SEVERITY, s)


# ---- titles, for the split rule ----------------------------------------------------

def title_stem(t) -> str:
    """A title with numbers, '#', punctuation and case removed: 'IT AUTO SR DEVOPS ENG #3' and
    '... #5, SP3' share one stem, so numbered identical roles read as one need."""
    t = re.sub(r"\b\d[\w-]*\b|#", " ", (t or "").lower())
    return " ".join(re.sub(r"[^a-z ]", " ", t).split())


def _trigrams(s: str) -> set:
    out = set()
    for w in re.sub(r"[^a-z0-9 ]", " ", (s or "").lower()).split():
        w = f"  {w} "
        out.update(w[i:i + 3] for i in range(len(w) - 2))
    return out


def similarity(a, b) -> float:
    """pg_trgm's similarity(): shared trigrams over all trigrams."""
    ta, tb = _trigrams(a), _trigrams(b)
    return len(ta & tb) / len(ta | tb) if ta and tb else 0.0


SPLIT_WINDOW_DAYS = 30
SPLIT_SIMILARITY = 0.5


def split_groups(rows) -> list:
    """rows: dicts with contract_id, agency_id, vendor_id, d (date), value, title.
    Returns groups of 2+ purchases from one vendor to one agency, linked by start dates within
    SPLIT_WINDOW_DAYS and alike titles (same stem, or similarity >= SPLIT_SIMILARITY), whose
    total exceeds the limit in force at the group's latest date. Each group:
        {members: [contract_id...], total, limit, first, last, severity}
    severity 3: one stem, all on one day; 2: one stem; 1: alike titles."""
    by_pair: dict = {}
    for r in rows:
        if r.get("vendor_id") and r.get("agency_id") and r.get("d"):
            by_pair.setdefault((r["agency_id"], r["vendor_id"]), []).append(r)
    groups = []
    for items in by_pair.values():
        if len(items) < 2:
            continue
        items.sort(key=lambda r: (r["d"], r["contract_id"]))
        parent = list(range(len(items)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        for i, a in enumerate(items):
            for j in range(i + 1, len(items)):
                b = items[j]
                if (b["d"] - a["d"]).days > SPLIT_WINDOW_DAYS:
                    break
                if title_stem(a["title"]) == title_stem(b["title"]) or similarity(a["title"], b["title"]) >= SPLIT_SIMILARITY:
                    parent[find(j)] = find(i)
        comps: dict = {}
        for i in range(len(items)):
            comps.setdefault(find(i), []).append(items[i])
        for members in comps.values():
            if len(members) < 2:
                continue
            last = max(m["d"] for m in members)
            total = sum(float(m["value"] or 0) for m in members)
            limit = mwbe_limit(last)
            if total <= limit:
                continue
            one_stem = len({title_stem(m["title"]) for m in members}) == 1
            one_day = len({m["d"] for m in members}) == 1
            groups.append({"members": [m["contract_id"] for m in members], "total": total, "limit": limit,
                           "first": min(m["d"] for m in members), "last": last,
                           "severity": 3 if one_stem and one_day else 2 if one_stem else 1})
    return groups


# ---- extensions of one service, for the never-rebid rule -----------------------------
# A negotiated acquisition extension gets a NEW solicitation number every year, so the
# number cannot thread a service. What does (measured 2026-10-19 on 2,511 extensions):
# a program code the title starts with ("99331B Beacon" -> "99331C Beacon"), the same title
# once fiscal years and boilerplate are removed, or the same amount year after year.
_EXT_STOP = re.compile(r"\b(fy'?\s?\d{2,4}|nae|naq|negotiated|acquisition|extension|with|allowance|renewal|"
                       r"amendment|and|the|of|for|program|services?|contract|req|\d{1,2}/\d{1,2}/\d{2,4})\b")


def fiscal_year(d: date) -> int:
    return d.year + (1 if d.month >= 7 else 0)


def program_code(t) -> str | None:
    m = re.match(r"\s*(\d{5,6})[A-Za-z]?\b", t or "")
    return m.group(1) if m else None


def extension_stem(t) -> str:
    t = (t or "").lower()
    t = re.sub(r"\b\d{5,6}[a-z]?\b|\b\d{3}\d{2}[a-z]\d{4}[a-z0-9]*\b", " ", t)   # program codes, solicitation numbers
    t = _EXT_STOP.sub(" ", t)
    return " ".join(re.sub(r"[^a-z ]", " ", t).split())


def same_service(a: dict, b: dict) -> bool:
    if program_code(a["title"]) and program_code(a["title"]) == program_code(b["title"]):
        return True
    if a.get("value") and b.get("value") and abs(a["value"] - b["value"]) <= 0.01 * a["value"]:
        return True
    sa, sb = extension_stem(a["title"]), extension_stem(b["title"])
    return bool(sa and sb) and (sa == sb or similarity(sa, sb) >= 0.5)


def extension_chains(rows, min_years: int = 3) -> list:
    """rows: dicts with contract_id, agency_id, vendor_id, d (start date), value, title, all
    negotiated acquisition extensions. Links two from one vendor to one agency that start one or
    two fiscal years apart and are the same service (same_service); returns each chain covering
    `min_years` or more fiscal years: {members, years, total, severity} (severity 1 for three
    years, 2 for four, 3 for five or more)."""
    by: dict = {}
    for r in rows:
        if r.get("vendor_id") and r.get("agency_id") and r.get("d"):
            by.setdefault((r["agency_id"], r["vendor_id"]), []).append(dict(r, fy=fiscal_year(r["d"])))
    out = []
    for items in by.values():
        if len(items) < min_years:
            continue
        items.sort(key=lambda r: (r["d"], r["contract_id"]))
        parent = list(range(len(items)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        for i, a in enumerate(items):
            for j in range(i + 1, len(items)):
                b = items[j]
                if 1 <= b["fy"] - a["fy"] <= 2 and same_service(a, b):
                    parent[find(j)] = find(i)
        comps: dict = {}
        for i in range(len(items)):
            comps.setdefault(find(i), []).append(items[i])
        for members in comps.values():
            years = sorted({m["fy"] for m in members})
            if len(years) >= min_years:
                out.append({"members": [m["contract_id"] for m in members], "years": years,
                            "total": sum(float(m["value"] or 0) for m in members),
                            "severity": 3 if len(years) >= 5 else 2 if len(years) == 4 else 1})
    return out


# ---- the words shown -----------------------------------------------------------------

def reason(indicator: str, facts: dict) -> str:
    """One plain sentence or two of FACTS for a flag. No judgement words (BANNED_WORDS)."""
    if indicator == "mwbe_grew_past_award_limit":
        return (f"Awarded at {money(facts['award'])} as an M/WBE small purchase ({facts['awarded']}), when the "
                f"method's limit was {money(facts['award_limit'])}, and amended to {money(facts['value'])}. "
                + (f"The limit was {money(facts['limit_at_last_change'])} at its last change ({facts['last_change']})."
                   if facts.get("last_change") else ""))
    if indicator == "split_purchase":
        when = (f"all starting on {facts['first']}" if facts["first"] == facts["last"]
                else f"starting between {facts['first']} and {facts['last']}")
        return (f"One of {facts['count']} M/WBE small purchases from the same vendor to the same agency, {when}, "
                f"for {'the same work' if facts['severity'] >= 2 else 'similar work'}. Together they come to "
                f"{money(facts['total'])}, against a limit of {money(facts['limit'])} for one purchase.")
    if indicator == "extended_without_rebid":
        ys = [f"FY{y}" for y in facts["years"]]
        return (f"The same service from the same vendor to the same agency was extended without competition in "
                f"{', '.join(ys[:-1])} and {ys[-1]}: {facts['count']} extensions totalling {money(facts['total'])}.")
    if indicator == "emergency_beyond":
        parts = []
        if facts.get("term_days", 0) > 365:
            parts.append(f"runs {facts['term_days'] // 30} months")
        if facts.get("award") and facts.get("value", 0) > 2 * facts["award"]:
            parts.append(f"was amended from {money(facts['award'])} to {money(facts['value'])}")
        return "An emergency contract that " + " and ".join(parts) + "."
    raise KeyError(indicator)
