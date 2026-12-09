"""Open source the City runs (owner, 2026-11-02).

`/sites/digital-services/products/open-source` is Databook's OWN list of open source
the City is seen running, kept outside govoss.cat. Like the host page it is PUBLIC,
so it may carry nothing the gated security table holds, and it counts only the
grades that say a component RUNS.
"""

import os
import re

HERE = os.path.dirname(__file__)
ROOT = os.path.realpath(os.path.join(HERE, '..', '..'))


def _read(rel):
    return open(os.path.join(ROOT, rel), encoding='utf-8').read()


def _function(src, header):
    i = src.index(header)
    j = src.find('\n@router.', i + 1)
    return src[i:j if j > 0 else len(src)]


OCE = _read('api/routers/oce.py')
FN = _function(OCE, 'async def get_digital_reform_open_source(')
VIEW = _read('app/resources/views/procurement/digital-reform-open-source-in-use.blade.php')


def test_the_endpoint_counts_only_published_grades_and_oss_kinds():
    assert 'webestate.PUBLISHED_EVIDENCE' in FN
    assert 'EVIDENCE_RANK' not in FN, 'a weak grade (CSP allowance, mention) is not evidence it runs'
    assert "c.component_kind IN ('oss-platform', 'oss-library')" in FN


def test_the_endpoint_selects_no_security_field_and_filters_retired_orgs():
    sql = ' '.join(re.findall(r'"([^"]*)"', FN))
    for f in ('has_csp', 'has_hsts', 'has_xfo', 'server', 'powered_by', 'version', 'detail'):
        assert not re.search(r'\b%s\b' % f, sql), f'the public endpoint selects {f}'
    assert 'web_estate_host_security' not in FN
    assert '_live_orgs(' in FN, 'every query serving orgs filters retired ones'
    # non-vacuity: what the page needs IS selected
    assert {'component', 'evidence', 'host'} <= set(re.findall(r'\b[a-z_]+\b', sql))


def test_the_licence_is_the_products_own_never_the_scans_spdx_column():
    # The scan's `spdx` is the licence named in a site's shipped code: it put "MIT" on
    # nginx and Apache httpd (2026-11-02 local snapshot).
    assert 'spdx' not in FN
    assert "_oss_products()" in FN
    import csv
    path = os.path.join(ROOT, 'api', 'seed', 'oss_products.csv')
    rows = list(csv.DictReader(ln for ln in open(path, encoding='utf-8') if not ln.lstrip().startswith('#')))
    by = {r['component']: r['licence'] for r in rows}
    assert by['nginx'] == 'BSD-2-Clause' and by['Apache httpd'] == 'Apache-2.0'
    # the first-party platforms the inventory names since sarapis/nyc-web-inventory#2
    assert by['Hyrax'] == 'Apache-2.0' and by['Koha'] == 'GPL-3.0-or-later' and by['Drupal'] == 'GPL-2.0-or-later'
    assert len(by) == len(rows), 'a component is listed twice'
    spdx_id = re.compile(r'^[A-Za-z0-9.+-]+$')
    for name, lic in by.items():
        for tok in re.split(r'\s+(?:AND|OR|WITH)\s+', lic) if lic else []:
            assert spdx_id.match(tok), f'{name}: {lic!r} is not an SPDX expression'
    assert "not checked yet" in VIEW, 'a blank licence must say so, never guess'


def test_the_page_reads_no_security_field_and_takes_words_from_the_owner():
    for f in ('has_csp', 'has_hsts', 'has_xfo', "['server']", "['powered_by']", "['version']", "['detail']"):
        assert f not in VIEW, f'the public page reads {f}'
    assert '\\App\\Custom\\WebEstateLabels::EVIDENCE' in VIEW
    assert VIEW.startswith("@extends('layout')")


def test_the_page_marks_detection_and_states_its_limits():
    assert '<x-db.provenance-mark tier="derived"' in VIEW
    assert "@include('sub.analysis-banner')" in VIEW
    assert 'Absence from this list is not evidence' in VIEW
    assert 'whether or not any catalogue lists it' in VIEW, 'it is our own list, not govoss.cat\'s'
