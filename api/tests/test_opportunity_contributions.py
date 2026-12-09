""""Add to this entry" (docs/OPPORTUNITIES-PLAN.md §4.2, §5 step 4): any signed-in person,
moderated unless trusted, every contribution with its source, author and date.

Site-wide guards (each mutation-checked in its PR):
  1. NOTHING UNMODERATED RENDERS PUBLICLY. No public reader (an `/oce` router, the MCP
     server) reads a store of waiting contributions (`annotation_submission`,
     `task_answer`) or an unmoderated candidate tier; annotate's public readers read the
     overlay (accepted) only; the candidate reader can never be asked for 'suggested'.
  2. A SUGGESTED REPLACEMENT NEVER LANDS ON A PUBLISHER WITH MORE THAN ONE LINE. One
     writer (assessmentunit.suggest_candidate, which refuses), one caller, which takes the
     unit from the list's entry, never from input.
  3. CONTRIBUTOR NAMES FOLLOW THE PUBLIC-CREDIT SETTING. Every read of a person's
     display name also reads `public_attribution`, except the allowlisted staff-only pages;
     context carries a role and never a name.
  4. COUNTS: the weekly site_consistency compares the rendered list with /oce/opportunities
     (which the check before it compares with the Workspace's own sources).
"""
import asyncio
import importlib.util
import io
import os
import re

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
API = os.path.join(ROOT, 'api')


def _read(rel):
    return io.open(os.path.join(ROOT, rel), encoding='utf-8').read()


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


au = _load('assessmentunit_contrib', 'modules/assessmentunit.py')


def _py_files(*dirs):
    for d in dirs:
        for base, _dirs, names in os.walk(os.path.join(ROOT, d)):
            for n in names:
                if n.endswith('.py'):
                    yield os.path.relpath(os.path.join(base, n), ROOT)


# ── 1. nothing unmoderated renders publicly ───────────────────────────────────

WAITING = re.compile(r"\b(?:FROM|JOIN)\s+(annotation_submission|task_answer)\b|tier\s*(?:=|IN\s*\()\s*'(?:suggested|rejected)'",
                     re.I)


def _public_readers(read=_read):
    """Files that serve the PUBLIC: every router whose prefix is /oce (edge-cached, no
    person), and the MCP server."""
    out = ['api/mcp_server.py']
    for rel in _py_files('api/routers'):
        if re.search(r'APIRouter\(\s*prefix="/oce', read(rel)):
            out.append(rel)
    return out


def _waiting_reads(read=_read):
    return [f"{rel}: {m.group(0)}" for rel in _public_readers(read) for m in WAITING.finditer(read(rel))]


def test_no_public_reader_reads_a_store_of_waiting_contributions():
    assert len(_public_readers()) >= 10, 'non-vacuity: the /oce routers were found'
    assert 'api/routers/opportunities.py' in _public_readers()
    assert not _waiting_reads(), _waiting_reads()


def test_the_scan_catches_a_public_reader_of_pending_contributions():
    fake = {'api/routers/opportunities.py': 'router = APIRouter(prefix="/oce")\nSELECT body FROM annotation_submission'}
    assert _waiting_reads(lambda rel: fake.get(rel) or _read(rel)) == [
        'api/routers/opportunities.py: FROM annotation_submission']


def test_annotates_public_readers_read_only_what_a_reviewer_accepted():
    src = _read('api/modules/annotate.py')
    readers = re.findall(r'(async def for_\w+\(.*?)(?=\nasync def |\ndef |\Z)', src, re.S)
    assert {re.match(r'async def (\w+)', r).group(1) for r in readers} >= {
        'for_contracts', 'for_review', 'for_opportunity', 'for_solicitation'}
    for r in readers:
        for m in re.finditer(r'FROM annotation_submission(.*?)GROUP BY', r, re.S):
            # the one exception: opinion TOTALS, public once MIN_RATERS have given one
            assert "status = 'counted'" in m.group(1), r[:60]
        assert r.count('FROM annotation_submission') <= 1 and 'annotation_overlay' in r


def test_the_candidate_reader_can_never_be_asked_for_an_unmoderated_row():
    assert set(au.READ_TIERS) == {'curated', 'auto'}
    assert au._tier_where(('suggested', 'curated')) == "a.tier IN ('curated')"
    src = _read('api/modules/assessmentunit.py')
    f = src[src.index('async def candidates_for('):src.index('READ_TIERS = (')]
    assert 'tiers = tuple(t for t in tiers if t in READ_TIERS)' in f


# ── 2. a suggested replacement never lands on a multi-line publisher ────────────

class _Conn:
    """The calls suggest_candidate makes: license_family's lines, the author's count in the
    last hour, and the upsert, which writes only a new key or the same author's row
    (`WHERE … source = EXCLUDED.source`)."""

    def __init__(self, fams, recent=0):
        self.fams, self.inserted, self.recent, self.rows = fams, [], recent, {}

    async def fetchval(self, sql, *a):
        if "count(*)" in sql:
            return self.recent
        if "INSERT INTO" in sql:
            assert "WHERE license_replacement_candidate.source = EXCLUDED.source" in sql and "RETURNING" in sql
            key = (a[0], a[7], a[1])
            if key in self.rows and self.rows[key][9] != a[9]:
                return None
            self.rows[key] = a
            self.inserted.append(a)
            return 1
        return True

    async def fetch(self, sql, *a):
        return self.fams


FAMS = [{"family": "Autodesk", "product_line": "AutoCAD", "is_generic": False},
        {"family": "Autodesk", "product_line": "Innovyze", "is_generic": False},
        {"family": "Figma", "product_line": "Figma", "is_generic": False}]


def _suggest(**kw):
    c = _Conn(FAMS)
    out = asyncio.run(au.suggest_candidate(c, candidate="LibreCAD", url="https://librecad.org", why="w",
                                           author="person:7", **kw))
    return out, c.inserted


def test_a_suggestion_for_a_publisher_with_several_lines_must_name_its_line():
    with pytest.raises(ValueError, match="2 product lines"):
        _suggest(publisher="Autodesk")
    out, ins = _suggest(publisher="Autodesk", product_line="AutoCAD")
    assert out["unit"] == "line" and ins[0][0] == "Autodesk" and ins[0][7] == "AutoCAD" and ins[0][8] == "line"
    out, ins = _suggest(publisher="Figma", product_line="Figma")
    assert out["unit"] == "publisher" and ins[0][9] == "person:7", "the author is kept as the source"


def test_a_suggestion_never_overwrites_another_persons_and_is_rate_limited_and_capped():
    c = _Conn(FAMS)
    kw = dict(candidate="LibreCAD", publisher="Autodesk", product_line="AutoCAD")
    asyncio.run(au.suggest_candidate(c, url="https://a.example", why="A's reason", author="person:1", **kw))
    with pytest.raises(ValueError, match="already suggested"):
        asyncio.run(au.suggest_candidate(c, url="https://b.example", why="B's reason", author="person:2", **kw))
    row = c.rows[("Autodesk", "AutoCAD", "LibreCAD")]
    assert row[5] == "https://a.example" and row[6] == "A's reason" and row[9] == "person:1", \
        "A's evidence and credit stay"
    asyncio.run(au.suggest_candidate(c, url="https://a2.example", why="A again", author="person:1", **kw))
    assert c.rows[("Autodesk", "AutoCAD", "LibreCAD")][5] == "https://a2.example", 'one may revise one\'s own'
    with pytest.raises(ValueError, match="an hour"):
        asyncio.run(au.suggest_candidate(_Conn(FAMS, recent=au.SUGGEST_RATE_PER_HOUR), url="https://a.example",
                                         why="w", author="person:1", **kw))
    for big in (dict(candidate="x" * (au.MAX_CANDIDATE + 1)), dict(why="x" * (au.MAX_WHY + 1)),
                dict(licence="x" * (au.MAX_LICENCE + 1)), dict(url="https://" + "x" * au.MAX_URL)):
        args = {**kw, "url": "https://a.example", "why": "w", **big}
        with pytest.raises(ValueError, match="longer than"):
            asyncio.run(au.suggest_candidate(_Conn(FAMS), author="person:1", **args))


def test_one_writer_and_one_caller_which_takes_the_unit_from_the_entry():
    callers = [rel for rel in _py_files('api/routers', 'api/modules')
               if re.search(r'\bsuggest_candidate\(', _read(rel)) and rel != 'api/modules/assessmentunit.py']
    assert callers == ['api/routers/opportunity_contribute.py'], callers
    src = _read('api/routers/opportunity_contribute.py')
    call = src[src.index('au.suggest_candidate('):]
    call = call[:call.index(')\n')]
    assert 'product_line=prod.get("product_line")' in call and 'publisher=prod.get("publisher")' in call, \
        'the unit comes from the list entry, never from the request'
    assert 'prod = e.get("product")' in src and 'if prod.get("status") != "line"' in src
    writers = [rel for rel in _py_files('api/routers', 'api/modules')
               if re.search(r"INSERT INTO\s+\{?\w*\}?[^;]*'\{?SUGGESTED\}?'|tier\s*=\s*'suggested'.*INSERT", _read(rel), re.S)
               and rel != 'api/modules/assessmentunit.py']
    assert not writers, f'only assessmentunit writes a suggestion: {writers}'


# ── 3. contributor names follow the public-credit setting ──────────────────────

# Staff-only pages that name the PEOPLE WHO DECIDE or moderate, to other staff, behind a
# reviewer/moderator gate; never a public page, never a contributor's public credit.
STAFF_ONLY_NAMES = {
    'api/routers/annotations.py',     # /annotate/opinions: opinion moderators see who voted
    'api/routers/evals.py',           # Workspace eval pages: who judged or proposed
    'api/routers/project_sites.py',   # a site's moderators: who is suspended
    'api/modules/reviewqueue.py',     # moderation queues: a reviewer sees the contributor
    'api/routers/ask_usage.py',       # /admin/ask-usage: admins see who asked the chat
}
_NAME_READ = re.compile(r'SELECT[^"\']*display_name[^"\']*FROM person\b', re.I)


def _uncredited_name_reads(read=_read):
    bad = []
    for rel in _py_files('api/routers', 'api/modules'):
        if rel in STAFF_ONLY_NAMES or rel == 'api/modules/useridentity.py':
            continue
        for m in _NAME_READ.finditer(read(rel)):
            if 'public_attribution' not in m.group(0):
                bad.append(rel)
    return bad


def test_every_public_name_read_also_reads_the_public_credit_setting():
    assert any(_NAME_READ.search(_read(r)) for r in ('api/modules/annotate.py', 'api/routers/contract_review.py'))
    assert not _uncredited_name_reads(), _uncredited_name_reads()


def test_the_scan_catches_a_name_read_without_the_setting():
    fake = {'api/modules/annotate.py': 'rows = await acc.fetch("SELECT id, display_name FROM person WHERE id = 1")'}
    assert _uncredited_name_reads(lambda rel: fake.get(rel) or _read(rel)) == ['api/modules/annotate.py']


def test_credit_is_the_name_only_for_those_who_opted_in():
    ann = _read('api/modules/annotate.py')
    f = ann[ann.index('async def credits('):ann.index('async def for_contracts(')]
    assert 'r["display_name"] if r["public_attribution"] and r["display_name"]' in f and 'ANONYMOUS_CREDIT' in f
    g = ann[ann.index('async def for_opportunity('):ann.index('async def for_solicitation(')]
    assert 'k not in ("credit", "trusted")' in g, 'context never carries a name'


# ── the flow itself ─────────────────────────────────────────────────────────────

def test_any_signed_in_person_may_contribute_and_context_is_never_trusted():
    src = _read('api/routers/opportunity_contribute.py')
    assert 'await gate(request, "person")' in src and 'prefix="/opportunity-contribute"' in src
    assert 'trusted = action == "review" and annotate.trusted_for(person, target_kind)' in src
    assert '"context": False' in src
    for store in ('annotate.submit(', 'au.suggest_candidate(', 'ta.submit(', 'ta.count_directly('):
        assert store in src, f'{store} is one of the flow\'s stores'
    main = _read('api/main.py')
    assert 'app.include_router(opportunity_contribute_router)' in main


def test_an_accepted_current_contract_goes_into_the_stored_link_as_reviewed():
    ann = _read('api/modules/annotate.py')
    assert '_opportunities().store_reviewed_link(conn, sub["target_id"]' in ann
    assert '_opportunities().drop_reviewed_link(conn, sub["target_id"])' in ann
    opp = _read('api/modules/opportunities.py')
    f = opp[opp.index('async def store_reviewed_link('):opp.index('async def drop_reviewed_link(')]
    assert "VALUES ($1, $2, 1, 1, $3::jsonb, true, $4)" in f


def test_an_opportunity_contribution_is_moderated_in_its_project():
    import json
    wp = json.loads(_read('api/seed/workspace_projects.json'))
    ds = next(p for p in wp['projects'] if p['slug'] == 'digital-services')
    governs = {g for t in ds['tasks'] for g in t.get('governs', [])}
    assert 'contract-annotations#opportunity' in governs
    rq = _read('api/modules/reviewqueue.py')
    assert 'if r["target_kind"] == "opportunity":' in rq and 'def _opportunity_item(' in rq


def test_the_weekly_check_compares_the_rendered_counts_and_looks_for_unmoderated_words():
    s = _read('api/site_consistency.py')
    for name in ('the_opportunities_page_states_the_lists_counts', 'nothing_unmoderated_is_on_an_opportunity_page',
                 'no_suggested_replacement_sits_on_a_publisher_with_several_lines'):
        assert f'def {name}():' in s
