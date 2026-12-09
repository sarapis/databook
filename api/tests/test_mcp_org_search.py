"""MCP `search_organizations` resolves an org the way every other org lookup does.

⚠⚠ THE BUGS (measured on prod 2026-10-12, before this fix). The tool ran its own
`name ILIKE '%term%' OR alternate_name ILIKE '%term%'` over live rows, by name:
  "OTI"             -> Office of Prosecutor & Special Narcotics ("NarcOTIcs"), and
                       not OTI, whose acronym on file is still the legacy DOITT;
  "Gender Equality" -> "No organizations found": that record was retired and merged
                       into Commission on Gender Equity (170011004);
  "Mayor"           -> America's Mayor Republican Club first, and every row's type
                       printed bare, so a political club read like an agency.
Now: modules/agencyalias.search_orgs owns the matching (acronyms exactly, the
curated `aka` list, a short term only as a whole word, a retired record's name
answering with the live record it was merged into), modules/orgfilter.type_group
owns what kind of body a type is, and the tool prints a link and a table.

The tool tests need the `mcp` package: skipped in the api job, run in the agent
step with REQUIRE_MCP=1 (as test_mcp_spending.py). The module tests always run.
"""
import ast
import asyncio
import importlib.util
import os
import re
import sys

import pytest

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))


def _real(name):
    # conftest replaces the `modules` package with a MagicMock: load the real one by path.
    spec = importlib.util.spec_from_file_location(f'{name}_for_org_search', os.path.join(API, 'modules', f'{name}.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# A slice of the register as prod holds it (ids, names, acronyms and types are prod's).
ORGS = [
    dict(id=170010858, name='Office of Technology and Innovation', display_name=None, alternate_name='DOITT',
         type='Mayoral Office', parent=170100303),
    dict(id=170010906, name='Office of Prosecutor & Special Narcotics',
         display_name='Office of the Special Narcotics Prosecutor', alternate_name='OSNP', type='Division'),
    dict(id=170011004, name='Commission on Gender Equity', display_name=None, alternate_name='',
         type='Advisory or Regulatory Organization'),
    dict(id=170100011, name='Commission on Gender Equality', display_name=None, alternate_name='',
         type='City Agency', retired_at='2026-07-30', merged_into=170011004),
    dict(id=170010002, name="Mayor's Office", display_name='Office of the Mayor', alternate_name='OOM',
         type='Elected Office'),
    dict(id=170013425, name='America’s Mayor Republican Club', display_name=None, alternate_name='',
         type='Political Club'),
    dict(id=170100322, name='Chief of Staff to the Mayor', display_name=None, alternate_name='',
         type='Mayoral Office', parent=170010002),
    dict(id=170100303, name='Deputy Mayor for Operations', display_name=None, alternate_name='',
         type='Mayoral Office'),
    dict(id=170020025, name='NYS Board of Elections', display_name=None, alternate_name='', type='State Agency'),
    # SYNTHETIC (not a prod record): a short name starting with the term, so only the
    # type rank, never name order or length, keeps it below the City bodies.
    dict(id=1, name='Mayor Club', display_name=None, alternate_name='', type='Political Club'),
]
BY_ID = {o['id']: o for o in ORGS}


def _py_pattern(are):
    return re.compile(are.replace('[^[:alnum:]]', '[^0-9A-Za-z]'), re.I)


class FakePg:
    """Answers the SQL `agencyalias.search_orgs` sends with the register above,
    applying the same predicates in Python."""

    def __init__(self):
        self.sql = []

    async def select_safe(self, sql, params):
        self.sql.append(sql)
        if 'information_schema' in sql:
            return [{'ok': 1}]
        if '~*' in sql:
            t, pat, ids = params
            rx, tu = _py_pattern(pat), t.upper()
            out = []
            for o in ORGS:
                fields = [o['name'], o.get('display_name') or '', o.get('alternate_name') or '']
                if (tu in {f.strip().upper() for f in fields} or any(rx.search(f) for f in fields)
                        or o['id'] in ids):
                    out.append(dict(o, retired_at=o.get('retired_at'), merged_into=o.get('merged_into')))
            return out
        if 'merged_into' in sql and 'WHERE id = $1' in sql:
            o = BY_ID.get(params[0])
            return [dict(id=o['id'], merged_into=o.get('merged_into'), retired_at=o.get('retired_at'))] if o else []
        if 'ANY($1::int[])' in sql:
            return [dict(o) for o in ORGS if o['id'] in params[0]]
        raise AssertionError(f'unexpected SQL: {sql}')


@pytest.fixture
def mods(monkeypatch):
    orgfilter, alias = _real('orgfilter'), _real('agencyalias')
    monkeypatch.setattr(sys.modules['modules'], 'orgfilter', orgfilter, raising=False)
    return orgfilter, alias


def _search(alias, term):
    rows, gone = asyncio.run(alias.search_orgs(FakePg(), term))
    return rows, gone


# ── the module: who a term names ──────────────────────────────────────────────

def test_oti_finds_oti_and_never_the_narcotics_office(mods):
    _, alias = mods
    rows, _ = _search(alias, 'OTI')
    ids = [r['id'] for r in rows]
    assert ids[:1] == [170010858], f"'OTI' must resolve to the Office of Technology and Innovation, got {ids}"
    assert 170010906 not in ids, "'OTI' matched inside 'NarcOTIcs': a short term must match a whole word only"
    assert rows[0]['via'] == 'also known as OTI'
    # the legacy acronym on file still works, and the current name too
    assert [r['id'] for r in _search(alias, 'DOITT')[0]] == [170010858]
    assert 170010858 in [r['id'] for r in _search(alias, 'Technology and Innovation')[0]]


def test_a_short_term_matches_a_whole_word_only(mods):
    _, alias = mods
    pat = _py_pattern(alias.term_pattern('OTI'))
    assert not pat.search('Office of Prosecutor & Special Narcotics')
    assert pat.search('OTI') and pat.search('NYC OTI Office') and pat.search('(OTI)')
    # from four characters a name part still matches ("Gender Equ" finds "Gender Equity")
    assert _py_pattern(alias.term_pattern('Gender Equ')).search('Commission on Gender Equity')


def test_a_retired_name_finds_the_record_it_was_merged_into(mods):
    _, alias = mods
    rows, gone = _search(alias, 'Gender Equality')
    assert [r['id'] for r in rows] == [170011004], rows
    assert '170100011' in rows[0]['via'] and 'merged into this one' in rows[0]['via']
    assert not gone


def test_a_retired_row_is_never_returned_as_live(mods):
    _, alias = mods
    for term in ('Gender', 'Commission on Gender Equality', 'Commission'):
        ids = [r['id'] for r in _search(alias, term)[0]]
        assert 170100011 not in ids, f"{term!r} returned the retired record"
        assert ids.count(170011004) <= 1, f"{term!r} returned the successor twice"


def test_city_government_ranks_before_a_political_club(mods):
    _, alias = mods
    rows, _ = _search(alias, 'Mayor')
    ids = [r['id'] for r in rows]
    assert ids[0] == 170010002, f"Mayor's Office must rank first, got {ids}"
    assert set(ids[-2:]) == {1, 170013425}, f"the political clubs must rank after every City body, got {ids}"
    club = rows[-1]
    assert club['rank'] == 2 and club['group'] == 'Political Club: not a City body'


def test_the_type_groups_are_owned_by_orgfilter(mods):
    orgfilter, _ = mods
    assert orgfilter.type_group('Mayoral Agency') == (0, 'City government')
    assert orgfilter.type_group('Community Board') == (0, 'City government')
    assert orgfilter.type_group('State Agency')[0] == 1
    assert 'not a City body' in orgfilter.type_group('State Agency')[1]
    for t in ('Political Club', 'Political Consultants', 'Union', 'Business Improvement District',
              'Nonprofit Organization', None, 'Something New'):
        rank, label = orgfilter.type_group(t)
        assert rank == 2 and label.endswith('not a City body'), (t, rank, label)
    # every government-directory type that is not a State body is City government
    for t in orgfilter.DIRECTORY_TYPES:
        assert orgfilter.type_group(t)[0] == (1 if t in orgfilter.STATE_TYPES else 0), t


def test_the_alias_rows_are_data_in_the_seed_not_a_list_in_the_tool(mods):
    _, alias = mods
    assert 'OTI' in alias.akas_for(170010858)
    src = open(os.path.join(API, 'mcp_server.py'), encoding='utf-8').read()
    tree = ast.parse(src)
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == 'search_organizations')
    body = ast.get_source_segment(src, fn)
    assert 'agencyalias.search_orgs' in body, 'the tool no longer resolves through modules/agencyalias'
    assert 'ILIKE' not in body and '170010858' not in body and "'OTI'" not in body, \
        'the tool grew its own matching or a hand list of names'


# ── the tool: what a reader is told ──────────────────────────────────────────

@pytest.fixture
def tool(mods, monkeypatch):
    if os.environ.get('REQUIRE_MCP') != '1':
        pytest.importorskip('mcp')
    sys.path.insert(0, API)
    import mcp_server
    orgfilter, alias = mods
    pg = FakePg()

    async def query(sql, *args):
        if 'information_schema' in sql:
            return [{'ok': 1}]
        if 'nyc_org_enrichment' in sql:     # NYC's registry: covered in test_mcp_org_tools.py
            return []
        if 'parent_name' in sql:
            return [{'id': o['id'], 'parent_name': BY_ID[o['parent']]['name'] if o.get('parent') else None}
                    for o in ORGS if o['id'] in args[0]]
        return await pg.select_safe(sql, list(args))

    monkeypatch.setattr(mcp_server, 'query', query)
    monkeypatch.setattr(mcp_server, 'agencyalias', alias)
    return mcp_server


def _text(result):
    return result if isinstance(result, str) else result.content[0].text


def test_the_tool_answers_oti_with_oti_its_kind_and_its_page(tool):
    out = asyncio.run(tool.search_organizations('OTI'))
    text = _text(out)
    assert 'Office of Technology and Innovation' in text and 'Special Narcotics' not in text, text
    assert 'https://databook.nyc/o/170010858-office-of-technology-and-innovation' in text
    assert 'Mayoral Office (City government)' in text and 'Part of: Deputy Mayor for Operations' in text
    art = out.structuredContent['artifacts'][0]
    assert art['id'] == 'organizations' and art['rows'][0]['url'].endswith('/o/170010858-office-of-technology-and-innovation')
    assert art['rows'][0]['kind'] == 'City government'


def test_the_tool_answers_a_retired_name_with_its_successor(tool):
    text = _text(asyncio.run(tool.search_organizations('Gender Equality')))
    assert 'No organization' not in text
    assert 'Commission on Gender Equity' in text and '170011004' in text
    assert 'former record "Commission on Gender Equality" (ID 170100011) was merged into this one' in text


def test_the_tool_labels_a_political_club_as_not_a_city_body(tool):
    out = asyncio.run(tool.search_organizations('Mayor', limit=10))
    text = _text(out)
    assert text.index('Office of the Mayor') < text.index('America’s Mayor Republican Club')
    assert 'Political Club (not a City body)' in text
    kinds = {r['name']: r['kind'] for r in out.structuredContent['artifacts'][0]['rows']}
    assert kinds['America’s Mayor Republican Club'] == 'not a City body'


def test_no_match_says_what_was_searched_never_a_bare_not_found(tool):
    text = _text(asyncio.run(tool.search_organizations('zzzqqq')))
    assert "No organization in Databook's register matches 'zzzqqq'" in text
    assert 'records merged into others' in text
