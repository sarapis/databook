"""The district page's live tabs (Laravel) and the api's registry agree.

⚠ They are declared twice — `App\\Custom\\DistDatasets::OPEN_DATA` decides which
tabs appear and which columns they draw; `modules/opendata.DATASETS` decides
which districts the api will filter and which columns it selects. Disagreeing,
they fail silently: a tab the api 404s shows a load failure on every district of
that type, and a column the api does not select renders blank in every row.
"""
import importlib.util
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
API = os.path.join(ROOT, 'api')
PHP = os.path.join(ROOT, 'app', 'app', 'Custom', 'DistDatasets.php')
CONTROLLER = os.path.join(ROOT, 'app', 'app', 'Http', 'Controllers', 'Districts.php')
VIEW = os.path.join(ROOT, 'app', 'resources', 'views', 'distsection.blade.php')


def _load():
    spec = importlib.util.spec_from_file_location(
        '_opendata_fe_test', os.path.join(API, 'modules', 'opendata.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


od = _load()


def _php_spec():
    src = open(PHP, encoding='utf-8').read()
    block = src[src.index('const OPEN_DATA = ['):src.index('const OPEN_DATA_MENU')]
    out = {}
    for m in re.finditer(r"'([a-z0-9-]+)' => \[\s*'label'(.*?)\n\t\t\],", block, re.S):
        key, body = m.group(1), m.group(2)
        out[key] = {
            'types': re.findall(r"'(cd|cc|nta|sd)'", re.search(r"'types' => \[([^\]]*)\]", body).group(1)),
            'socrata': re.search(r"'socrata' => '([^']+)'", body).group(1),
            'store': (re.search(r"'store' => '([a-z]+)'", body) or [None, 'live'])[1],
            'fields': re.findall(r"\['[^']*', '([a-z0-9_]+)', '(?:date|text)'\]", body),
        }
    return out


PHP_SPEC = _php_spec()


def test_the_two_registries_name_the_same_tabs():
    assert set(PHP_SPEC) == set(od.DATASETS)


def test_each_tab_appears_for_exactly_the_types_the_api_filters():
    """The ORIGINAL pages' tabs (cd, cc, nta, sd: DistDatasets); the types added 2026-11-12 list theirs
    on DistrictPage from the api's own index (`…/opendata`), so they cannot disagree."""
    legacy = {"cd", "cc", "nta", "sd"}
    for key, s in PHP_SPEC.items():
        assert sorted(s['types']) == sorted(t for t in od.DATASETS[key]['where'] if t in legacy), key


def test_each_tab_points_at_the_same_socrata_dataset():
    for key, s in PHP_SPEC.items():
        assert s['socrata'] == od.DATASETS[key]['id'], key


def test_every_column_the_page_draws_is_one_the_api_selects():
    for key, s in PHP_SPEC.items():
        assert s['fields'], key
        missing = [f for f in s['fields'] if f not in od.DATASETS[key]['select']]
        assert not missing, f"{key}: drawn but never selected: {missing}"


def test_the_first_column_is_the_order_column_so_newest_first_holds():
    """The view sorts column 0 descending; the api orders by `order`."""
    for key, s in PHP_SPEC.items():
        assert s['fields'][0] == od.DATASETS[key]['order'], key


def test_live_sections_read_the_district_data_prefix_not_the_table_route():
    """`/get/districts/{type}/{id}/{tbl}` would 404 an unknown table — or,
    registered first, swallow `…/census`."""
    src = open(CONTROLLER, encoding='utf-8').read()
    assert '/get/district-data/{$type}/{$enc}/census' in src
    assert '/get/district-data/{$type}/{$enc}/opendata/{$section}' in src


def test_the_section_table_surfaces_a_failed_load():
    """It used to hand fapireq's result straight to DataTables, so a failure
    rendered as "No data for this district"."""
    src = open(VIEW, encoding='utf-8').read()
    assert "fapireq('{!! $url !!}', cb);" not in src
    assert 'sectionLoadNote(resp' in src and 'id="sectionLoadNote"' in src


def test_the_page_and_the_api_agree_which_tabs_are_copies():
    """A copied tab described as "live", or a live one as "copied daily", misstates
    how fresh the rows are."""
    for key, s in PHP_SPEC.items():
        assert s['store'] == ('copy' if od.is_copy(key) else 'live'), key
