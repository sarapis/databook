"""Full civil-service title names, where the City's titles dataset cuts them off.

The titles dataset (NYC Open Data nzjr-3966, table `nyccivilservicetitles`) stores each
name in a 30-character field: "POLICE OFFICER (RECURRING NIGH", "GENERAL SUPERINTENDENT
(SANITA". On 2026-10-27, 1,392 of its 2,629 codes had a name of exactly 30 characters,
and the most-read pages on the site (the title pages, by Google Analytics) showed them.

Other City datasets carry the full name. The rule, the ONE place it is written:
  - only a name of exactly CUT characters is completed (a shorter one is whole);
  - a candidate must be LONGER and must BEGIN with the published name, ignoring case,
    so it can only be that name continued, never another title's;
  - sources in order: the CURATED file `api/seed/title_full_names.csv` (a researcher's
    row, with the page it came from; still held to the rule above), the provisionals
    report and the Position Schedule (both keyed by title code, upper case), the exam
    schedule (by code; its own capitalisation, so upper-cased), the title SPECS (by code;
    an extracted spec title carries its agency or occupational-group header in front,
    "FIRE DEPARTMENT (057) CONFIDENTIAL STENOGRAPHER (...)", so there the published name
    may start after a word boundary, once, and the name runs from there), then Citywide
    Payroll (no code: accepted only when exactly ONE payroll name begins with the cut one).
  - punctuation the sources LOST compares as one character: the Position Schedule writes the
    apostrophe and the dash as a control character (\x1a, "MAYOR\x1aS OFFICE"), provisionals as
    mojibake ("MAYORâ€™S"), the titles dataset as "’". Inside the cut part the published name's
    own character stands. After it, a lost one is read from its context where only one
    reading exists: a letter, then it, then "S" and a word boundary is "’" (MAYOR\x1aS); one
    between spaces is "–" (DISCIPLINE \x1a BUILDINGS). Any other is unknown: refused.
Measured 2026-10-27 on Open Data: 965 of the 1,392 completed (provisionals 210, Position
Schedule 701, exam schedule 2, payroll 52); 7 ambiguous and 420 with no longer name stay
as published. 2026-10-28, on prod: 393 still cut; the specs complete 20 of them, and some of
the rest are whole names that are exactly 30 characters long ("COMPUTER SPECIALIST (SOFTWARE)").
2026-10-30, on Open Data: lost punctuation kept 4 cut names from completing (06893, 94584,
94586, 94588, all "MAYOR’S"); the Position Schedule completes them now.

build_title_rollups writes the result to `title_name` (one row per code that has a
published name) and uses it for `title_summary.title`. Readers that take a name from
`nyccivilservicetitles` directly (the title endpoints, search, MCP) map it through
`full_names()`, which falls back to the published name when the table is absent.

Dependency-free on purpose, so tests load it by path.
"""
import re
import time

CUT = 30

# (source, candidate column) by title code, in priority order.
CODED = ("curated", "provisionals", "positionschedule", "examschedule", "spec")
# Sources whose names carry a header in front of the title (see the rule above).
HEADED = ("spec",)


LOST = "\x1a"
# The only contexts that say which character was lost (see the rule above).
_DECODE = ((re.compile(r"(?<=[A-Z])\x1a(?=S\b)"), "\u2019"), (re.compile(r"(?<= )\x1a(?= )"), "\u2013"))
# Apostrophes and dashes, however a source spelled them, compare as LOST (see the rule above).
_PUNCT = str.maketrans({c: LOST for c in "'\u2018\u2019\u02bc\u2013\u2014"})
_MOJIBAKE = {"\u00e2\u20ac\u2122": "\u2019", "\u00e2\u20ac\u02dc": "\u2018",
             "\u00e2\u20ac\u201c": "\u2013", "\u00e2\u20ac\u201d": "\u2014"}


def _norm(s):
    return " ".join((s or "").split())


def _key(s):
    return s.translate(_PUNCT)


def _continued(name, head, headed=False):
    """`name` as the continuation of the cut `head` (upper case), or None. A headed name may
    start the title after a word boundary, if the head occurs in it exactly once."""
    n = (name or "").replace("\u00c2", " ")
    for bad, good in _MOJIBAKE.items():
        n = n.replace(bad, good)
    n = _norm(n).upper()
    k, hk = _key(n), _key(head)
    if headed:
        i = k.find(hk)
        if i < 0 or k.count(hk) != 1 or (i and k[i - 1] != " "):
            return None
        n, k = n[i:], k[i:]
    if len(n) <= CUT or not k.startswith(hk):
        return None
    tail = n[len(head):]
    for pattern, char in _DECODE:
        tail = pattern.sub(char, n[len(head) - 1:len(head)] + tail)[1:]
    return None if LOST in tail else head + tail


def complete(published, coded=None, payroll_names=None):
    """(name, source) for one title: the full name and where it came from, or the
    published name and "titles" when it is whole or cannot be completed.

    `coded`: {source: [names]} for this title's code; `payroll_names`: every payroll
    title name (no code), each longer than CUT."""
    pub = _norm(published)
    if len(pub) != CUT:
        return pub, "titles"
    head = pub.upper()
    for source in CODED:
        hits = sorted({c for c in (_continued(n, head, source in HEADED) for n in (coded or {}).get(source, ())) if c},
                      key=lambda n: (-len(n), n))
        if hits:
            return hits[0], source
    hits = {c for c in (_continued(n, head) for n in (payroll_names or ())) if c}
    if len(hits) == 1:
        return hits.pop(), "payroll"
    return pub, "titles"


def build(published, coded_by_code, payroll_names):
    """Rows for `title_name`: (title_code, published, full_name, source) for every code."""
    longer = [n for n in payroll_names if len(_norm(n)) > CUT]
    return [(code, _norm(pub), *complete(pub, coded_by_code.get(code), longer))
            for code, pub in sorted(published.items())]


DDL = """CREATE TABLE title_name_new (
    title_code text PRIMARY KEY, published text, full_name text, source text NOT NULL,
    built_at timestamptz NOT NULL DEFAULT now())"""

LOOKUP_SQL = "SELECT title_code, full_name FROM title_name WHERE source <> 'titles'"

_cache = {"at": 0.0, "names": {}}
TTL = 600


async def full_names(fetch):
    """{padded title code: full name} for the completed titles. `fetch(sql)` returns
    rows; any failure (the table not built yet) is {} and the published names stand.
    Cached ten minutes per process: a few hundred rows, read on every title page."""
    now = time.monotonic()
    if now - _cache["at"] < TTL:
        return _cache["names"]
    try:
        rows = await fetch(LOOKUP_SQL)
        names = {r["title_code"]: r["full_name"] for r in rows or [] if r.get("full_name")}
    except Exception:  # noqa: BLE001 - not built yet: published names stand
        names = {}
    _cache.update(at=now if names else now - TTL + 60, names=names)
    return names


def pad(code):
    """A title code as the rollups key it: lpad(trim(code), 5, '0')."""
    return (code or "").strip().rjust(5, "0")
