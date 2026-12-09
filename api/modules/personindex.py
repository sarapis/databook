"""Which person pages search engines may index (owner, 2026-12-04).

The pay records are public and other sites print them, so nothing is hidden on the page itself.
What this decides is only whether a person's page asks search engines to list it:

- a Green Book entry (the City's published directory of officials) is indexed;
- an elected official is indexed: a payroll or Civil List row whose title is one of the
  titles the City's title list files under the union "ELECTED OFFICIALS" (Mayor, Comptroller,
  Public Advocate, Borough President, District Attorney, Council Member, Speaker, Minority
  Leader; title_summary.union_description, read live, so a new elected title needs no edit);
- everyone else (payroll, Civil List, exam lists) is noindex.

Both rules read the data, so nobody is labelled by hand: a person becomes public by entering
the Green Book or an elected title (owner, 2026-12-04: "public people pages come from the Green
Book"; the hand-labelled list, empty when it was retired, is gone).

ONE owner: the person page reads `db-indexable` from /get/people/{pid}, which calls here.
The decision is per RECORD (perm-id), never per name: "ERIC ADAMS" on an exam list is not
the Mayor (test_personindex.py).
"""
import re
import time

ELECTED_UNION = 'ELECTED OFFICIALS'


def norm_title(t) -> str:
    """Upper case, single spaces, and a title list name's cut-off tail dropped: the list stores
    "SPEAKER/MAJORITY LEADER (CITY" where payroll prints "SPEAKER/MAJORITY LEADER"."""
    s = re.sub(r'\s+', ' ', str(t or '')).strip().upper()
    s = re.sub(r'\s*\([^)]*$', '', s)
    return s.strip()


def decide(tbl: str, row: dict, elected_codes: set, elected_names: set):
    """(indexable, why) for one person record. why is 'greenbook', 'elected' or ''."""
    if tbl == 'nycgreenbook':
        return True, 'greenbook'
    if tbl in ('payrolldata', 'civillist'):
        code = str(row.get('TITLE CODE') or '').strip().lstrip('0')
        if code and code in elected_codes:
            return True, 'elected'
        name = norm_title(row.get('Title Description') or row.get('TITLE DESCRIPTION')
                          or row.get('wegov-service-title-desc'))
        if name and name in elected_names:
            return True, 'elected'
    return False, ''


_cache = {'at': 0.0, 'codes': set(), 'names': set()}
_TTL = 6 * 3600


async def elected_titles(select) -> tuple:
    """(codes, names) of the elected titles, from title_summary; cached 6h. Raises if the
    query fails, so the caller decides (it serves noindex: never a page indexed by mistake)."""
    if _cache['names'] and time.time() - _cache['at'] < _TTL:
        return _cache['codes'], _cache['names']
    res = await select("SELECT title_code, title FROM title_summary WHERE upper(trim(union_description)) = $1",
                       (ELECTED_UNION,))
    rows = res.get('rows', res) if isinstance(res, dict) else res
    codes = {str(r['title_code']).strip().lstrip('0') for r in rows if r.get('title_code')}
    names = {norm_title(r['title']) for r in rows if r.get('title')}
    if names:
        _cache.update(at=time.time(), codes=codes, names=names)
    return codes, names
