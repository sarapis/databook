"""The org profile's large tabs are paged by the server: sort, search and filters cover EVERY row (#1142).

The generic section endpoint sent one 10,000-row page (~10 MB) and the browser sorted and searched that page
only, silently: Payroll has 3,509,622 rows for its largest org, Civil List 670,161, Expense Budget 127,988
(prod 2026-11-22). The seven tabs some org takes past 10,000 rows now ask /get/orgs/section-rows for one
page; the other tabs (at most 8,069 rows for any org) stay client-side.
"""
import asyncio
import importlib.util
import os
import re
import types

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
_spec = importlib.util.spec_from_file_location('orgsectionrows', os.path.join(ROOT, 'api', 'modules', 'orgsectionrows.py'))
osr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(osr)

COLS = {'wegov-org-id', 'Fiscal Year', 'Last Name', 'Total OT Paid', 'Agency Start Date', 'Leave Status as of June 30'}
DATASETS = open(os.path.join(ROOT, 'app', 'app', 'Custom', 'OrgsDatasets.php'), encoding='utf-8').read()
VIEW = open(os.path.join(ROOT, 'app', 'resources', 'views', 'orgsection.blade.php'), encoding='utf-8').read()


def _page(**kw):
    return osr.page_sql('payrolldata', COLS, '170010040', **kw)


def test_nothing_the_client_sends_reaches_the_sql_but_a_checked_column_name():
    page, count, params = _page(order='Total OT Paid', order_as='num', direction='desc', q="o'brien%_\\",
                                qcols=['Last Name'], filters={'Fiscal Year': "2025' OR 1=1 --"})
    for sql in (page, count):
        assert "o'brien" not in sql and '2025' not in sql and '170010040' not in sql
    assert params == ['170010040', "2025' OR 1=1 --", "%o'brien\\%\\_\\\\%"], 'values travel as parameters, wildcards escaped'
    assert 'trim("Fiscal Year"::text) = $2' in page and "\"Last Name\" ILIKE $3 ESCAPE '\\'" in page
    for bad in (dict(order='nope'), dict(order='"; DROP TABLE x; --'), dict(q='x', qcols=['nope']),
                dict(filters={'nope': 'x'}), dict(order='Last Name', order_as='raw'), dict(length=101),
                dict(length=0), dict(start=-1), dict(q='x')):
        with pytest.raises(osr.BadRequest):
            _page(**bad)
    with pytest.raises(osr.BadRequest):
        osr.page_sql('wegov_orgs', COLS | {'id'}, '1')
    with pytest.raises(osr.BadRequest):
        osr.values_sql('wegov_orgs', COLS, 'Fiscal Year')


def test_every_order_ends_in_ctid_so_pages_never_repeat_or_skip():
    assert _page()[0].endswith('ORDER BY ctid LIMIT 25 OFFSET 0')
    p = _page(order='Total OT Paid', order_as='num', direction='desc', start=50, length=100)[0]
    assert 'DESC NULLS LAST, ctid LIMIT 100 OFFSET 50' in p
    assert "regexp_replace(\"Total OT Paid\", '[$, ]', '', 'g')" in p, '"$ 67,372.00" (civillist) sorts as a number'
    assert 'substr("Agency Start Date", 7, 4)' in _page(order='Agency Start Date', order_as='mdy')[0], \
        'MM/DD/YYYY sorts by date, never by month'


def test_a_padded_value_matches_its_trimmed_choice():
    """Review 2026-11-22 C11: the browser offers ' 2025 ' as '2025'; the SQL trims both sides."""
    page, _, params = _page(filters={'Fiscal Year': ' 2025 '})
    assert params[1] == '2025' and 'trim("Fiscal Year"::text) = $2' in page


def test_a_query_string_filter_is_exact_and_a_blank_one_is_no_filter():
    got = osr.filters_from_query([('f[Fiscal Year]', '2025'), ('f[Leave Status as of June 30]', ''),
                                  ('q', 'x'), ('f[]', 'y'), ('order', 'Last Name')])
    assert got == {'Fiscal Year': '2025'}


def _server_tabs():
    """{section key: (table, server block)} from OrgsDatasets.php."""
    out = {}
    for m in re.finditer(r"\n\t\t'([a-z0-9-]+)' => \[", DATASETS):
        start = m.end()
        nxt = re.search(r"\n\t\t'[a-z0-9-]+' => \[", DATASETS[start:])
        block = DATASETS[start:start + nxt.start()] if nxt else DATASETS[start:]
        if "'server' =>" in block:
            out[m.group(1)] = (re.search(r"'table' => '([a-z_0-9]+)'", block).group(1), block)
    return out


def _count_fields(block):
    """The number of elements in a tab's 'flds' array: PHP strings at bracket depth 1, comments skipped."""
    i, depth, n, quote = block.index("'flds' => [") + len("'flds' => ["), 1, 0, None
    while depth:
        c = block[i]
        if quote:
            if c == '\\':
                i += 1
            elif c == quote:
                quote = None
        elif c == '/' and block[i + 1] == '/':          # a // comment (some hold a retired field)
            i = block.index('\n', i)
            continue
        elif c in "'\"":
            quote = c
            n += depth == 1
        elif c == '[':
            depth += 1
        elif c == ']':
            depth -= 1
        i += 1
    return n


def test_the_api_pages_exactly_the_tables_the_server_tabs_read():
    tabs = _server_tabs()
    assert len(tabs) == 7, sorted(tabs)
    assert {t for t, _ in tabs.values()} == set(osr.TABLES)


def test_each_server_tab_names_one_column_per_field_and_its_filters_and_order_are_columns():
    for key, (_t, block) in _server_tabs().items():
        n_flds = _count_fields(block)
        server = block[block.index("'server' =>"):]
        cols = re.findall(r"\['([^']+)', '(text|num|mdy)'\]|\bnull\b", server[:server.index("'search' =>")])
        assert len(cols) == n_flds, f'{key}: {len(cols)} server columns for {n_flds} fields'
        filters = re.search(r"'filters' => \[([^\]]*)\]", block).group(1)
        fcols = [int(i) for i in re.findall(r'(\d+) =>', filters)] or list(range(filters.count('null')))
        order = int(re.search(r"'order' => \[(\d+),", server).group(1))
        latest = [int(i) for i in re.findall(r'\d+', re.search(r"'latest' => \[([^\]]*)\]", server).group(1))]
        for i in fcols + [order]:
            assert cols[i] and cols[i][0], f'{key}: field {i} is filtered or ordered on but names no column'
        assert set(latest) <= set(fcols), f'{key}: a preset newest value needs a filter'


def test_the_view_fetches_each_filters_choices_first_and_asks_for_the_page_once():
    srv = VIEW[VIEW.index('function serverTable() {'):]
    srv = srv[:srv.index('\t\t@endif')]
    assert srv.index('valuesUrl') < srv.index("DataTable({"), "choices come before the table, so a preset is in the first request"
    for opt in ('serverSide: true', 'deferLoading: 0', 'searchCols: searchCols', 'values: values', 'selected: preset'):
        assert opt in srv, opt
    assert srv.count('api.draw()') == 1, 'one fetch on open'
    fail = srv[srv.index('payload.error || payload.unexpected'):srv.index("$('#section-load-error').hide()")]
    assert "$('#section-load-error').show()" in fail and 'emptySectionNote' not in fail, \
        'a failed request says so and never claims the org has no rows'
    assert 'value*="20190619"' not in VIEW, 'the stale preset chose a 2019 publication once the filters existed first'


class _Req:
    def __init__(self, items):
        self.query_params = types.SimpleNamespace(multi_items=lambda: items)


def test_the_endpoint_counts_once_per_org_and_refuses_what_it_does_not_page(monkeypatch):
    import main
    from fastapi import HTTPException
    ran = []

    async def fake_select(sql, params=()):
        ran.append(sql)
        if 'information_schema' in sql:
            return {'rows': [{'column_name': c} for c in COLS]}
        if sql.startswith('SELECT count(*)'):
            return {'rows': [{'n': 7}]}
        if sql.startswith('SELECT DISTINCT'):
            return {'rows': [{'v': '2025'}]}
        return {'rows': [{'Last Name': 'A'}]}
    monkeypatch.setattr(main, 'select', fake_select)
    monkeypatch.setattr(main, 'orgsectionrows', osr)    # conftest mocks the `modules` package
    for cache in (main._OSR_COLUMNS, main._OSR_COUNTS, main._OSR_VALUES):
        cache.clear()

    r = asyncio.run(main.get_org_section_rows(_Req([]), '1', 'payrolldata', draw=4))
    assert r == {'draw': 4, 'recordsTotal': 7, 'recordsFiltered': 7, 'rows': [{'Last Name': 'A'}]}
    n = len(ran)
    asyncio.run(main.get_org_section_rows(_Req([]), '1', 'payrolldata', start=25))
    assert len(ran) == n + 1, 'the second page reuses the columns and the count'
    r = asyncio.run(main.get_org_section_rows(_Req([('f[Fiscal Year]', '2025')]), '1', 'payrolldata'))
    assert r['recordsFiltered'] == 7 and any('trim("Fiscal Year"::text) = $2' in s for s in ran)

    for tbl, kw, code in (('wegov_orgs', {}, 404), ('payrolldata', {'order': 'nope'}, 400)):
        with pytest.raises(HTTPException) as e:
            asyncio.run(main.get_org_section_rows(_Req([]), '1', tbl, **kw))
        assert e.value.status_code == code
    with pytest.raises(HTTPException) as e:
        asyncio.run(main.get_org_section_values('1', 'payrolldata', col='nope'))
    assert e.value.status_code == 400
    assert asyncio.run(main.get_org_section_values('1', 'payrolldata', col='Fiscal Year')) == {'values': ['2025']}


def test_the_payroll_index_matches_the_filter_as_the_endpoint_spells_it():
    """An expression index serves only a query spelled the same way. The first (org, Fiscal Year)
    index was on the raw column while the filter compares trim("Fiscal Year"::text), so it served
    only its org prefix (prod 2026-11-30: 308 ms per count where the raw spelling took 24 ms)."""
    import sys
    sys.path.insert(0, os.path.join(ROOT, 'api'))
    from data_scheduler import TABLE_INDEXES
    sql, _ = osr.where('1', {'Fiscal Year'}, filters={'Fiscal Year': '2025'})
    year = sql.split(' AND ')[1].rsplit(' = ', 1)[0]
    exprs = [e[1] for e in TABLE_INDEXES['payrolldata']]
    assert f'"wegov-org-id", {year}' in exprs, f'no payroll index on ("wegov-org-id", {year}): {exprs}'
    payroll = next(b for t, b in _server_tabs().values() if t == 'payrolldata')
    assert "'Fiscal Year'" in payroll, 'the index serves the tab only while it filters on Fiscal Year'
