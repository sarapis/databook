"""The Organizations overview (/organizations, owner 2026-10-29) states how many records
City Agencies and All Organizations hold, and All Organizations by kind. Each figure is
the length of a list the page links to, so it is counted ONCE, by orgfilter.overview, over
/get/orgs/all's own predicate (site_consistency checks the three on prod).
"""
import importlib.util
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
_spec = importlib.util.spec_from_file_location('orgfilter', os.path.join(ROOT, 'api', 'modules', 'orgfilter.py'))
orgfilter = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(orgfilter)


def _read(*p):
    with open(os.path.join(ROOT, *p), encoding='utf-8') as f:
        return f.read()


ROWS = [{'type': 'Mayoral Agency', 'n': 40}, {'type': 'Community Board', 'n': 59},
        {'type': 'Pension Fund', 'n': 5}, {'type': 'State Agency', 'n': 12},
        {'type': 'Boards and Comissions', 'n': 3}, {'type': 'Union', 'n': 186},
        {'type': 'Political Club', 'n': 137}, {'type': 'Official', 'n': 9}, {'type': None, 'n': 2}]


def test_the_counts_are_the_lists_lengths():
    ov = orgfilter.overview(ROWS)
    # All Organizations leaves positions out (ALL_EXCLUDED_TYPES): Official is not counted
    assert ov['total'] == 40 + 59 + 5 + 12 + 3 + 186 + 137 + 2
    # City Agencies: its own types only (a Community Board is City government, not an agency)
    assert ov['agencies'] == 40 + 5
    assert sum(g['count'] for g in ov['groups']) == ov['total']


def test_the_kinds_are_grouped_as_a_reader_is_told():
    groups = {g['key']: g for g in orgfilter.overview(ROWS)['groups']}
    assert [g['label'] for g in orgfilter.overview(ROWS)['groups']] == \
        ['City government', 'Other government', 'Org chart groupings', 'Not government']
    assert [t['type'] for t in groups['city']['types']] == ['Community Board', 'Mayoral Agency', 'Pension Fund']
    assert groups['other-gov']['types'] == [{'type': 'State Agency', 'count': 12}]
    assert groups['chart']['count'] == 3
    # a type the module does not know is NOT City government
    assert {'type': 'Type not recorded', 'count': 2} in groups['other']['types']
    assert groups['other']['types'][0] == {'type': 'Union', 'count': 186}


def test_an_empty_register_has_no_groups():
    assert orgfilter.overview([]) == {'available': True, 'total': 0, 'agencies': 0, 'groups': []}


def test_the_overview_counts_over_all_organizations_own_predicate():
    main = _read('api', 'main.py')
    def body(route):
        i = main.index(f"@app.get('{route}'")
        return main[i:main.index('\n@app.', i + 1)]
    pred = 'orgfilter.sql_type_list(orgfilter.ALL_EXCLUDED_TYPES)'
    assert pred in body('/get/orgs/all') and pred in body('/get/orgs/overview')
    assert 'await _orgs_live()' in body('/get/orgs/all') and 'await _orgs_live()' in body('/get/orgs/overview')
    assert 'return orgfilter.overview(' in body('/get/orgs/overview')
    # no other copy of the excluded list
    assert not re.search(r"NOT IN \(\\?'Classification", main)
    # City Agencies' types are inside All Organizations' set, so its count is a part of the total
    assert not set(orgfilter.CITY_AGENCY_TYPES) & set(orgfilter.ALL_EXCLUDED_TYPES)


def test_the_page_computes_nothing_and_prod_checks_it():
    view = _read('app', 'resources', 'views', 'orgsOverview.blade.php')
    assert "$overview" in view and 'reqOCE' not in view
    assert "DatabookAPI::reqOCE('/get/orgs/overview')" in _read('app', 'app', 'Http', 'Controllers', 'Organizations.php')
    assert 'def the_organizations_overview_counts_its_lists' in _read('api', 'site_consistency.py')
