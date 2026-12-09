"""ONE owner of "has this contract ended?" — modules/licensewindow (audit 2026-10-20).

C9/P10: the Contracts tiles read 3,735 ended while the calendar beside them read
3,706 (the tile counted the 29 renewal-pending contracts as ended, the calendar gave
them their own bucket), and the Products page decided "ended" by YEAR
(`end_year < today_year`): 1,296 ended against 1,552 by date, and NICE read "2 of 4
end in a future year" with 3 already ended.

The rule now lives once: `licensewindow.sql_ended` (SQL) and `licensewindow.is_ended`
(Python) — a usable end date already past, and not renewal pending. This guard scans
every api router and module, the MCP server, the app's PHP and every view for code
that compares an END date or year with TODAY, and fails on any use that is not in
the commented allowlist below. A new "ended" test written by hand fails here.
"""
import importlib.util
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
API = os.path.join(ROOT, 'api')

_spec = importlib.util.spec_from_file_location('lw_owner', os.path.join(API, 'modules', 'licensewindow.py'))
lw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lw)

SCAN_DIRS = ('api/routers', 'api/modules', 'app/app', 'app/resources/views')
SCAN_FILES = ('api/mcp_server.py',)
OWNER = 'api/modules/licensewindow.py'

# An END date/year compared with today, in any of the languages the site is built in.
PATTERNS = [
    # SQL: TO_DATE(x.end_date, ...) <op> CURRENT_DATE, or a sql_date(...end_date...) one.
    re.compile(r"(?:TO_DATE|sql_date)\(\s*['\"]?[\w.]*end_date[^)]*\)\}?\s*(?:<|<=|>|>=)\s*CURRENT_DATE", re.I),
    re.compile(r"CURRENT_DATE\s*(?:<|<=|>|>=)\s*(?:TO_DATE|\{?\w*\.?sql_date)\(\s*['\"]?[\w.]*end_date", re.I),
    # Python: an end year against this year, or an end value against `today`.
    re.compile(r"\bend_year\b[^\n]*(?:<|>)|(?:<|>)[^\n]*\bend_year\b"),
    re.compile(r"\btoday_year\b"),
    re.compile(r"(?:<|>)=?\s*(?:int\()?time\.strftime\(['\"]%Y['\"]\)|strftime\(['\"]%Y['\"]\)\)?\s*(?:<|>)"),
    re.compile(r"\bend\w*\s*(?:<|<=|>|>=)\s*today\b|\btoday\s*(?:<|<=|>|>=)\s*\w*end\w*"),
    # PHP: an end date parsed against now.
    re.compile(r"strtotime\(\s*\$\w+\[['\"]end_date"),
    re.compile(r"end_?date[^;\n]*(?:\bnow\(\)|\btime\(\)|Carbon::today|Carbon::now)", re.I),
    # JS: an end date against the clock.
    re.compile(r"end_?[dD]ate[^;\n]*(?:new Date\(\)|Date\.now\(\))"),
]

# relpath -> (exact number of matches, why each is NOT an "ended" decision).
# ⚠ Exact counts: a new comparison in an allowlisted file fails too, so it has to be
# read and either moved onto licensewindow or added here with its reason.
ALLOWLIST = {
    'api/routers/oce.py': (8, "four legacy 'expiring in the next five years' windows "
                              "(>= CURRENT_DATE AND <= CURRENT_DATE + 5 years): a bounded FUTURE "
                              "window, not an ended test; the live pages read licensewindow"),
    'app/resources/views/procurement/partials/agency_body.blade.php':
        (1, "the agency profile's 'expiring within 12 months' tile: a future window, not ended"),
    # Not contracts at all: a council member's term and a civil-service filing period.
    'api/modules/councilmembers.py': (1, "a council member's term in office, not a contract"),
    'app/resources/views/jobs.blade.php': (1, "a comment on an exam filing period, not a contract"),
    'api/modules/follows.py': (1, "an eligible list's 90-day expiry notice (FOLLOWING-PLAN §5.3): a future window on a civil-service list, not a contract"),
}


def _read(rel):
    with io.open(os.path.join(ROOT, rel), encoding='utf-8') as fh:
        return fh.read()


def _files():
    for d in SCAN_DIRS:
        for base, _dirs, names in os.walk(os.path.join(ROOT, d)):
            for n in names:
                if n.endswith(('.py', '.php')):
                    yield os.path.relpath(os.path.join(base, n), ROOT)
    for f in SCAN_FILES:
        yield f


def _hits(text):
    out = []
    for p in PATTERNS:
        out += [m.group(0) for m in p.finditer(text)]
    return out


def _scan():
    found = {}
    for rel in _files():
        if rel == OWNER:
            continue
        h = _hits(_read(rel))
        if h:
            found[rel] = h
    return found


def test_no_code_decides_ended_except_licensewindow():
    found = _scan()
    assert found, 'non-vacuity: the allowlisted expiring windows must be found'
    bad = {rel: hits for rel, hits in found.items()
           if rel not in ALLOWLIST or len(hits) != ALLOWLIST[rel][0]}
    assert not bad, (
        "code compares an end date/year with today outside the one owner "
        "(licensewindow.sql_ended / is_ended). Use the owner, or add the use to ALLOWLIST "
        f"with why it is not an 'ended' decision: {bad}")
    stale = [rel for rel in ALLOWLIST if rel not in found]
    assert not stale, f'allowlisted but no longer present, remove: {stale}'


def test_the_patterns_catch_each_form_that_shipped():
    """The guard's own teeth, on the exact shapes the audit found."""
    for src in ("if y < today_year:",
                "ended = \"(c.end_date IS NOT NULL AND TO_DATE(c.end_date, 'MM/DD/YYYY') < CURRENT_DATE)\"",
                "AND {contractterm.sql_date('end_date')} >= CURRENT_DATE",
                "return bool(end_iso) and end_iso < today",
                "$ts = strtotime($c['end_date']);",
                "if (new Date(r.end_date) < new Date()) ended++;"):
        assert _hits(src), f'the guard misses: {src}'


def test_the_owner_is_by_date_and_keeps_renewal_pending_apart():
    today = '2026-10-20'
    assert lw.is_ended('03/31/2026', today), 'ended this year is ended (the year test said future)'
    assert not lw.is_ended('12/31/2026', today)
    assert not lw.is_ended('', today) and not lw.is_ended(None, today), 'unusable: not known to have ended'
    assert not lw.is_ended('06/30/2026', today, '06/30/2027'), 'renewal pending is its own bucket'
    assert lw.is_ended('06/30/2026', today, '06/30/2025'), 'a pending end already past changes nothing'
    sql = lw.sql_ended('c')
    assert "TO_DATE(c.end_date, 'MM/DD/YYYY') < CURRENT_DATE" in sql
    assert lw.sql_renewal_pending('c') in sql, 'the SQL twin excludes renewal pending the same way'


def test_every_ended_figure_reads_the_owner():
    """The surfaces C9/P10 named, by name: the stats tile, the calendar, the by-year
    chart, the composition, the search totals, the Products calendar and the MCP."""
    oce = _read('api/routers/oce.py')
    assert oce.count("licensewindow.sql_ended('c')") >= 5, 'oce.py ended figures left the owner'
    assert "licensewindow.sql_ended('g')" in oce, "the agency profile's active count"
    lic = _read('api/routers/licenses.py')
    assert 'd["ended"] = licensewindow.is_ended(' in lic and 'if r.get("ended"):' in lic
    assert 'licensewindow.is_ended(' in _read('api/mcp_server.py')
    assert 'def has_ended' not in _read('api/modules/contractterm.py'), 'a second owner came back'
