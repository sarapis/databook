"""Three gaps in the open MCP (2026-12-02): who leads an organization, the project sites'
public content, and the glossary as a resource.

- get_agency_leadership prints what the org page shows (the Green Book-derived head) and the
  org's Green Book entries, each linked by modules/personid, the ONE perm-id scheme: a link it
  mints is the id search_people mints and get_person resolves.
- list_project_sites / read_project_site read /project-sites and /project-sites/{slug}/parts
  (routers/site_connector.public_site): exactly what a signed-out reader is served. A private
  site is the same 404 as no site; members-only documents and questions never appear.
- resource://databook/glossary reads the app's /glossary.md, which renders App\\Custom\\Glossary:
  no copy of the wording lives in the MCP server.

Runs the real tools with the api stubbed. Needs the `mcp` package: skipped without it, run in
CI's api job with REQUIRE_MCP=1.
"""
import asyncio
import os
import re
import shutil
import subprocess
import sys

import pytest
from fastapi import HTTPException

if os.environ.get('REQUIRE_MCP') != '1':
    pytest.importorskip('mcp')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
ROOT = os.path.dirname(API)
sys.path.insert(0, API)
import main  # noqa: E402
import mcp_server  # noqa: E402
import routers.project_sites as psr  # noqa: E402
import routers.site_connector as sconn  # noqa: E402

MCP_SRC = open(os.path.join(API, 'mcp_server.py'), encoding='utf-8').read()
GLOSSARY_PHP = os.path.join(ROOT, 'app', 'app', 'Custom', 'Glossary.php')


def _run(c):
    return asyncio.run(c)


# ── Leadership ───────────────────────────────────────────────────────────────

ORG = 'Department of Sanitation'
GB = [
    {'First Name': 'Jimmy', 'Last Name': 'Alomar', 'Office Title': 'Assistant Commissioner, Fiscal Affairs',
     'Division Name': 'Management & Budget', 'Phone 1': '(212) 555-0101', 'wegov-org-name': ORG},
    {'First Name': 'Gregory', 'Middle Initial': 'P', 'Last Name': 'Anderson', 'Office Title': 'Commissioner',
     'Division Name': 'Office of the Commissioner', 'Phone 1': '(212) 555-0100', 'wegov-org-name': ORG},
    {'First Name': 'Jennifer', 'Last Name': 'McDonnell', 'Office Title': 'Deputy Commissioner, Solid Waste',
     'Division Name': 'Solid Waste Management', 'wegov-org-name': ORG},
    {'First Name': 'Joseph', 'Last Name': 'Antonelli', 'Office Title': 'First Deputy Commissioner',
     'Division Name': 'Operations', 'wegov-org-name': ORG},
    {'First Name': 'Vacant', 'Last Name': 'Vacant', 'Office Title': 'Chief of Staff', 'wegov-org-name': ORG},
]
PROFILE = {'rows': [{'id': 170010827, 'name': ORG, 'derived_head_name': 'Gregory P Anderson',
                     'derived_head_title': 'Commissioner', 'derived_head_confidence': 'A',
                     'address': '125 Worth St.', 'address_source': 'greenbook'}]}
DATASET = {'rows': [{'Name': 'Greenbook', 'Last Updated': '11/30/2026 21:30',
                     'Citation URL': 'https://data.cityofnewyork.us/City-Government/Greenbook/mdcw-n682'}]}


@pytest.fixture
def leader(monkeypatch):
    api = {'profile': PROFILE, 'gb': {'rows': GB}, 'calls': []}

    async def org(agency):
        return ({'id': 170010827, 'name': ORG}, []) if agency else (None, [])

    async def ds_get(path, **params):
        api['calls'].append(path)
        if path.startswith('/get/orgs/profile/'):
            return api['profile']
        if path.endswith('/nycgreenbook'):
            return api['gb']
        if path == '/get/datasets/profile/Greenbook':
            return DATASET
        return None
    monkeypatch.setattr(mcp_server, '_workforce_org', org)
    monkeypatch.setattr(mcp_server, '_ds_get', ds_get)
    return api


def test_leadership_states_the_head_its_source_and_date_and_links_the_pages(leader):
    out = _run(mcp_server.get_agency_leadership('DSNY'))
    assert '**Head:** Gregory P Anderson, Commissioner' in out and 'NYC Green Book' in out
    assert 'Databook last loaded it November 30, 2026, 9:30 pm' in out and 'mdcw-n682' in out
    assert 'https://databook.nyc/o/170010827-department-of-sanitation' in out
    # It reads the page's own endpoints only (the profile strips orgprivate's columns).
    assert leader['calls'][:2] == ['/get/orgs/profile/170010827', '/get/orgs/section/170010827/nycgreenbook']
    # Most senior first: the commissioner, the first deputy, a deputy, then an assistant.
    order = [out.index(n) for n in ('| Gregory P Anderson', '| Joseph Antonelli', '| Jennifer McDonnell', '| Jimmy Alomar')]
    assert order == sorted(order)
    assert 'Vacant' not in out, 'a vacant line is not a person'
    assert '555-01' not in out, 'names, titles and divisions only'
    assert '(4 of 4)' in out


def test_a_person_link_is_the_id_search_people_mints(leader, monkeypatch):
    out = _run(mcp_server.get_agency_leadership('DSNY'))
    links = re.findall(r'https://databook\.nyc(/people/gb\d+-[a-z0-9-]+)', out)
    assert len(links) == 5 and len(set(links)) == 4, "the head is linked in its line and in the table"
    row = {'fullname': 'Joseph Antonelli', 'date': '', 'wegov-org-id': '170010827', 'wegov-org-name': ORG,
           'tbl': 'nycgreenbook'}

    async def select(sql, params=None):
        return {'rows': [dict(row)]}
    monkeypatch.setattr(main, 'select', select)
    pid = _run(main.search_people('x', 'nycgreenbook'))['rows'][0]['perm-id']
    assert f'/people/{pid}-joseph-antonelli' in links
    # ...and get_person resolves it back to that Green Book row.
    monkeypatch.setattr(main, 'select', lambda *a, **k: _rows([GB[3]]))
    assert _run(main.get_person(pid, name='joseph-antonelli'))['rows'][0]['Last Name'] == 'Antonelli'


async def _rows(rows):
    return {'rows': [dict(r) for r in rows]}


def test_leadership_says_what_is_missing_in_words(leader):
    leader['profile'] = None
    assert 'not available right now' in _run(mcp_server.get_agency_leadership('DSNY'))
    leader['profile'] = {'rows': [{**PROFILE['rows'][0], 'derived_head_name': None, 'derived_head_confidence': None}]}
    leader['gb'] = None
    out = _run(mcp_server.get_agency_leadership('DSNY'))
    assert 'does not name a head' in out and 'Green Book entries are not available right now' in out
    leader['profile'] = {'rows': [{**PROFILE['rows'][0], 'derived_head_confidence': 'B'}]}
    leader['gb'] = {'rows': []}
    out = _run(mcp_server.get_agency_leadership('DSNY'))
    assert '"verify"' in out and 'lists no one' in out
    assert 'No organization matches' in _run(mcp_server.get_agency_leadership(''))


# ── Project sites: the api route, over the real visibility rules ────────────

MANIFEST = {
    'project': {'name': 'Civil Service Reform', 'tagline': 'How the City hires.', 'read': 'public'},
    'docs': [{'slug': 'home', 'title': 'Home'}, {'slug': 'findings', 'title': 'Findings'},
             {'slug': 'inner', 'title': 'Members notes', 'status': 'members'}],
    'questions': [
        {'number': 1, 'slug': 'q-public', 'doc': 'findings', 'section': 'a', 'audience': 'public',
         'body': 'Which exams are late?'},
        {'number': 2, 'slug': 'q-members', 'doc': 'findings', 'section': 'a', 'audience': 'members',
         'body': 'MEMBERS-ONLY QUESTION'},
        {'number': 3, 'slug': 'q-inner', 'doc': 'inner', 'section': 'a', 'audience': 'public',
         'body': 'IN A MEMBERS DOCUMENT'},
    ],
}
SOURCES = {
    'home': '# Home\n\nThe site.\n',
    'findings': ('# Findings\n\nExams run late.\n\n:::question{id="q-members" audience="members"}\n'
                 'MEMBERS-ONLY QUESTION\n:::\n\n## Lists\n\nLists expire.\n'),
    'inner': '# Members notes\n\nSECRET NOTES\n',
}


@pytest.fixture
def sites(monkeypatch):
    live = {'csr': MANIFEST, 'hidden': {**MANIFEST, 'project': {**MANIFEST['project'], 'read': 'private'}}}

    class Conn:
        async def fetchrow(self, sql, project):
            m = live.get(project)
            return None if m is None else {'id': 7, 'manifest': m, 'sources': SOURCES, 'fragments': {},
                                           'git_commit': 'x', 'sha256': 'y', 'stored_at': None, 'published_at': None}

        async def close(self):
            pass

    async def conn():
        return Conn()

    async def rows_of(c, project):
        return []

    async def published(project):
        return {'questions': {'q-public': [{'date': '2026-11-30', 'credit': 'A reader', 'body': 'Three.'}],
                              'q-members': [{'date': '2026-11-30', 'credit': 'M', 'body': 'MEMBER ANSWER'}]}}
    monkeypatch.setattr(psr, '_conn', conn)
    monkeypatch.setattr(psr.siteresolve, 'rows_of', rows_of)
    monkeypatch.setattr(psr, '_published', published)
    monkeypatch.setattr(sconn, '_live_data', lambda project: _rows([]))
    return live


def test_a_private_site_is_the_same_404_as_no_site(sites):
    for slug in ('hidden', 'nothing-here'):
        with pytest.raises(HTTPException) as e:
            _run(sconn.public_site_route(slug))
        assert e.value.status_code == 404
    with pytest.raises(HTTPException) as e:
        _run(sconn.public_site_route('csr', 'inner'))
    assert e.value.status_code == 404, 'a members-only document is the same as no document'


def test_the_public_site_holds_no_members_only_document_or_question(sites):
    idx = _run(sconn.public_site('csr'))
    assert [d['slug'] for d in idx['documents']] == ['home', 'findings']
    assert idx['project']['open_questions'] == 1 and idx['parts'] == []
    qs = ''.join(p['text'] for p in _run(sconn.public_site('csr', 'questions'))['parts'])
    assert 'Q1' in qs and 'Which exams are late?' in qs
    assert 'MEMBERS-ONLY' not in qs and 'IN A MEMBERS DOCUMENT' not in qs and 'Q2' not in qs
    doc = _run(sconn.public_site('csr', 'findings'))['parts']
    text = ''.join(p['text'] for p in doc)
    assert 'Exams run late.' in text and 'Lists expire.' in text and 'MEMBERS-ONLY' not in text
    assert {p['source']['title'] for p in doc} >= {'Findings › Lists'}


def test_the_route_is_public_read_and_a_failure_is_a_503_no_store(sites, monkeypatch):
    src = open(os.path.join(API, 'routers', 'site_connector.py'), encoding='utf-8').read()
    body = src.split('async def public_site(', 1)[1].split('\n\n\n', 1)[0]
    assert 'psr._live(project, False)' in body and 'member=False' in body and 'post_answer' not in body
    r = _run(sconn.public_site_route('csr'))
    assert r.status_code == 200 and 'public' in r.headers['cache-control']

    async def broken(project, document=None):
        raise RuntimeError('db down')
    monkeypatch.setattr(sconn, 'public_site', broken)
    r = _run(sconn.public_site_route('csr'))
    assert r.status_code == 503 and r.headers['cache-control'] == 'no-store'


# ── Project sites: the MCP tools ─────────────────────────────────────────────

@pytest.fixture
def mcp_sites(monkeypatch, sites):
    """The tools over the real route's payload (public_site), as the api would serve it."""
    state = {'down': False}

    async def ds_get(path, **params):
        if state['down']:
            return None
        if path == '/project-sites':
            return {'projects': [{'project': 'csr', 'name': 'Civil Service Reform', 'tagline': 'How the City hires.',
                                  'docs': [{'slug': 'home'}, {'slug': 'findings'}], 'open_questions': 1,
                                  'published_at': '2026-11-15 16:48:20+00:00'}]}
        m = re.match(r'^/project-sites/([^/]+)/parts$', path)
        if m:
            try:
                return _payload(await sconn.public_site(m.group(1), params.get('document')))
            except HTTPException:
                return None
        return None
    monkeypatch.setattr(mcp_server, '_ds_get', ds_get)
    return state


def _payload(d):
    import json
    return json.loads(json.dumps(d))


def test_the_tools_list_and_read_public_sites_only(mcp_sites):
    out = _run(mcp_server.list_project_sites())
    assert 'Civil Service Reform' in out and 'https://databook.nyc/sites/csr' in out and '1 open questions' in out
    idx = _run(mcp_server.read_project_site('Civil Service Reform'))
    assert '`findings`: Findings' in idx and 'inner' not in idx
    doc = _run(mcp_server.read_project_site('csr', 'findings'))
    assert 'Exams run late.' in doc and 'MEMBERS-ONLY' not in doc and 'https://databook.nyc/sites/csr' in doc
    qs = _run(mcp_server.read_project_site('csr', 'questions'))
    assert 'Which exams are late?' in qs and 'MEMBER ANSWER' not in qs and 'MEMBERS-ONLY' not in qs
    # A private site, or none: the same answer, naming only the public ones.
    for name in ('hidden', 'nope'):
        assert 'There is no public project site' in _run(mcp_server.read_project_site(name))
    assert 'has no document' in _run(mcp_server.read_project_site('csr', 'inner'))
    mcp_sites['down'] = True
    assert 'not available right now' in _run(mcp_server.list_project_sites())
    assert 'not available right now' in _run(mcp_server.read_project_site('csr'))


# ── The glossary resource ────────────────────────────────────────────────────

def _glossary_terms() -> set:
    src = open(GLOSSARY_PHP, encoding='utf-8').read()
    body = src[src.index('const TERMS = ['):src.index('const TOPICS = [')]
    return {t.replace("\\'", "'") for t in re.findall(r"'term'\s*=>\s*'((?:[^'\\]|\\.)*)'", body)}


class _Resp:
    def __init__(self, status, text):
        self.status, self._text = status, text

    async def text(self):
        return self._text

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _Session:
    def __init__(self, status, text):
        self.status, self.text, self.seen = status, text, []

    def get(self, url, headers=None, **kw):
        self.seen.append((url, headers))
        return _Resp(self.status, self.text)


def _resource(monkeypatch, status, text):
    s = _Session(status, text)
    mcp_server._ds_cache.clear()
    monkeypatch.setattr(mcp_server, '_ds_http', lambda: s)
    return _run(mcp_server.glossary()), s


def test_the_glossary_resource_is_the_apps_glossary_md_verbatim(monkeypatch):
    out, s = _resource(monkeypatch, 200, '# Databook glossary\n\n### Paid\n')
    assert out == '# Databook glossary\n\n### Paid\n'
    url, headers = s.seen[0]
    assert url.endswith('/glossary.md') and headers['Host'] == 'databook.nyc'
    out, _ = _resource(monkeypatch, 503, 'down')
    assert 'not available right now' in out and 'https://databook.nyc/glossary' in out
    assert '@mcp.resource("resource://databook/glossary", mime_type="text/markdown")' in MCP_SRC


def test_no_glossary_wording_is_copied_into_the_server():
    src = open(GLOSSARY_PHP, encoding='utf-8').read()
    shorts = [t.replace("\\'", "'") for t in re.findall(r"'short'\s*=>\s*'((?:[^'\\]|\\.)*)'", src)]
    assert len(shorts) >= 15
    assert not [s for s in shorts if s in MCP_SRC], 'the MCP reads the glossary from the app, never a copy'


@pytest.mark.skipif(shutil.which('php') is None, reason='needs the php CLI; the Laravel suite (GlossaryTest) pins the route')
def test_the_resources_terms_are_the_glossarys(monkeypatch):
    md = subprocess.run(['php', '-r', 'require $argv[1]; echo App\\Custom\\Glossary::markdown("https://databook.nyc/glossary");',
                         GLOSSARY_PHP], capture_output=True, text=True, check=True).stdout
    out, _ = _resource(monkeypatch, 200, md)
    headings = re.findall(r'^### (.+)$', out, re.M)
    assert len(headings) == len(set(headings)) and set(headings) == _glossary_terms()
    assert 'Link: https://databook.nyc/glossary#registered-amount' in out


# ── 2026-12-02: the Green Book row wins over a stale or missing derived head ──
# Prod's rows for the Board of Correction (170010073) and TLC (170010156). The derivation
# (enrich_agency.py) had not run since 07-30: BOC's page named a director gone from the
# Green Book, and TLC, whose Green Book lists its Commissioner/Chair, had no head at all.

BOC_GB = [
    {'First Name': 'Gabriel', 'Last Name': 'Torres',
     'Office Title': 'Director of Intergovernmental Affairs and Communications'},
    {'First Name': 'Melissa', 'Last Name': 'Cintron Hernandez', 'Office Title': 'Interim Executive Director'},
]
TLC_GB = [
    {'First Name': 'Kimberly', 'Last Name': 'Hua Ford', 'Office Title': 'Executive Assistant to the Commissioner/Chair'},
    {'First Name': 'Paola', 'Last Name': 'Ruiz', 'Office Title': 'Chief of Staff'},
    {'First Name': 'Aisha', 'Last Name': 'Richard', 'Office Title': 'Deputy Commissioner'},
    {'First Name': 'Parmjit', 'Last Name': 'Singh', 'Office Title': 'Assistant Commissioner'},
    {'First Name': 'Midori', 'Last Name': 'Valdivia', 'Office Title': 'Commissioner/Chair'},
]


def test_a_derived_head_the_green_book_no_longer_lists_gives_way_to_its_row(leader):
    leader['profile'] = {'rows': [{**PROFILE['rows'][0], 'derived_head_name': 'Jasmine Georges Yilla',
                                   'derived_head_title': 'Executive Director', 'derived_head_confidence': 'B'}]}
    leader['gb'] = {'rows': BOC_GB}
    out = _run(mcp_server.get_agency_leadership('BOC'))
    head = next(line for line in out.splitlines() if line.startswith('**Head:**'))
    assert head.startswith('**Head:** Melissa Cintron Hernandez, Interim Executive Director'), head
    assert 'still names Jasmine Georges Yilla' in head and 'no longer lists' in head


def test_a_commissioner_chair_is_named_when_no_head_was_derived(leader):
    leader['profile'] = {'rows': [{**PROFILE['rows'][0], 'derived_head_name': None,
                                   'derived_head_title': None, 'derived_head_confidence': None}]}
    leader['gb'] = {'rows': TLC_GB}
    out = _run(mcp_server.get_agency_leadership('TLC'))
    head = next(line for line in out.splitlines() if line.startswith('**Head:**'))
    assert head.startswith('**Head:** Midori Valdivia, Commissioner/Chair'), head
    assert 'does not name a head' not in out
    # the assistant TO the Commissioner/Chair, a chief of staff or a general counsel is not a head
    for title in ('Executive Assistant to the Commissioner/Chair', 'Chief of Staff', 'General Counsel',
                  'Deputy Executive Director', 'Assistant Commissioner'):
        assert not mcp_server._gb_is_head(title), title
    for title in ('Commissioner/Chair', 'Interim Executive Director', 'Acting Commissioner', 'President & CEO'):
        assert mcp_server._gb_is_head(title), title


def test_no_head_title_in_the_green_book_still_says_no_head(leader):
    leader['profile'] = {'rows': [{**PROFILE['rows'][0], 'derived_head_name': None,
                                   'derived_head_title': None, 'derived_head_confidence': None}]}
    leader['gb'] = {'rows': [GB[0], GB[2]]}
    assert 'does not name a head' in _run(mcp_server.get_agency_leadership('DSNY'))
