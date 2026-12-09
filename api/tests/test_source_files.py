"""'Where this came from' (owner, 2026-10-07): GET /provenance/sources gives, per table,
the City file it was last loaded from (fetched, SHA-256, URL) and whether the exact bytes
are downloadable (pinned only). Public and READ-ONLY: reading a page never pins a file."""
import asyncio
import json

import pytest
from fastapi import HTTPException

import routers.answers as ans


class DB:
    def __init__(self, pinned=()):
        self.pinned, self.sql = set(pinned), []

    async def select_safe(self, sql, dd=[]):
        self.sql.append(sql)
        if 'to_regclass' in sql or 'EXISTS' in sql.upper() and 'ok' in sql:
            return [{'ok': True}]
        if 'FROM pinned_object' in sql:
            return [{'sha256': s} for s in self.pinned]
        if 'DISTINCT ON' in sql:
            return [{'t': 'contracts', 'source_url': 'https://passport.test/c.csv', 'sha256': 'a' * 64, 'bytes': 41_000_000,
                     'fetched_at': '2026-10-07 03:30:05+00', 'kind': 'file', 'pages': None, 'manifest_sha256': None},
                    {'t': 'checkbook_contract_value', 'source_url': 'https://checkbook.test', 'sha256': 'd' * 64,
                     'bytes': 9_000, 'fetched_at': '2026-10-07 09:00:08+00', 'kind': 'pages', 'pages': 1600,
                     'manifest_sha256': 'm' * 64}]
        return []

    async def execute(self, sql, params=[]):
        self.sql.append(sql)


@pytest.fixture
def db(monkeypatch):
    d = DB(pinned=['a' * 64])
    monkeypatch.setattr(ans, 'PostgresModelAsync', d)
    monkeypatch.setattr(ans.provenance, 'EXISTS_SQL', "SELECT to_regclass('public.source_provenance') IS NOT NULL AS ok")

    async def exists(name):
        return True
    monkeypatch.setattr(ans, '_table_exists', exists)
    monkeypatch.setattr(ans, '_lake_manifests', lambda d: [
        {'partition': 'fiscal_year=2027', 'summary': {'digest': 'f' * 64, 'first_fetched_at': '2026-10-05'}, 'pages': [1, 2, 3]},
        {'partition': 'fiscal_year=2026', 'summary': {'digest': 'e' * 64}, 'pages': [1]}])
    return d


def _get(tables):
    return json.loads(asyncio.run(ans.get_sources(tables)).body)


def test_each_table_names_its_file_and_says_whether_its_bytes_are_downloadable(db):
    out = _get('contracts,checkbook_contract_value,lake:spending,nosuchtable')
    s = out['sources']
    assert s['contracts'] == {'kind': 'file', 'source_url': 'https://passport.test/c.csv', 'sha256': 'a' * 64,
                              'digest': None, 'pages': None, 'bytes': 41_000_000,
                              'fetched_at': '2026-10-07 03:30:05+00', 'downloadable': True}
    # a paged source names its MANIFEST (what downloads) and the pages' digest
    assert s['checkbook_contract_value']['sha256'] == 'm' * 64 and s['checkbook_contract_value']['digest'] == 'd' * 64
    assert s['checkbook_contract_value']['downloadable'] is False, 'not pinned: not offered'
    assert s['lake:spending'] == {'kind': 'checkbook-pages', 'partition': 'fiscal_year=2027', 'digest': 'f' * 64,
                                  'pages': 3, 'fetched_at': '2026-10-05', 'partitions': 2}
    assert 'nosuchtable' not in s


def test_reading_never_pins_or_writes_anything(db, monkeypatch):
    async def no_pin(*a, **k):
        raise AssertionError('a page read must not pin')
    monkeypatch.setattr(ans, '_pin', no_pin)
    monkeypatch.setattr(ans, 'pin_all', no_pin)
    _get('contracts,lake:spending')
    _get('*')
    assert not any(q.lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE')) for q in db.sql)


def test_names_are_checked_and_capped(db):
    out = _get("contracts,Robert'); DROP TABLE x;--,../etc")
    assert list(out['sources']) == ['contracts']
    with pytest.raises(HTTPException) as e:
        asyncio.run(ans.get_sources(','.join(f't{i}' for i in range(21))))
    assert e.value.status_code == 422
    with pytest.raises(HTTPException):
        asyncio.run(ans.get_sources(''))


def test_star_lists_every_table_with_a_file_and_no_lake(db):
    s = _get('*')['sources']
    assert sorted(s) == ['checkbook_contract_value', 'contracts']


def test_a_failure_is_an_empty_answer_never_a_500(db, monkeypatch):
    async def boom(names):
        raise ConnectionError('db down')
    monkeypatch.setattr(ans, 'sources_for_tables', boom)
    r = asyncio.run(ans.get_sources('contracts'))
    assert r.status_code == 200 and json.loads(r.body) == {'available': False, 'sources': {}}
    assert r.headers['cache-control'] == 'no-store'


def test_the_contract_and_vendor_pages_both_carry_the_panel():
    import os
    root = os.path.join(os.path.dirname(__file__), '..', '..', 'app')
    ctrl = open(os.path.join(root, 'app', 'Http', 'Controllers', 'ProcurementController.php'), encoding='utf-8').read()
    for fn in ('public function contractProfile(', 'public function vendorProfile('):
        body = ctrl[ctrl.index(fn):]
        body = body[:body.index('\n    }\n')]
        assert "'sources' => \\App\\Custom\\SourceFiles::for(" in body, fn   # named, the #247 rule
    for v in ('contract_profile.blade.php', 'vendor_profile.blade.php'):
        src = open(os.path.join(root, 'resources', 'views', 'procurement', v), encoding='utf-8').read()
        assert '<x-db.source-files :sources="$sources ?? []" />' in src, v


def test_the_lake_is_found_whether_the_base_is_the_domain_or_its_parent(monkeypatch, tmp_path):
    import importlib.util, json as _j, os
    # the real helper, not the fixture's stand-in
    for base, part_dir in ((tmp_path / 'spending', tmp_path / 'spending'), (tmp_path, tmp_path / 'spending')):
        fy = part_dir / 'fiscal_year=2027'
        fy.mkdir(parents=True, exist_ok=True)
        (fy / '_provenance.jsonl').write_text(_j.dumps({'digest': 'x' * 64, 'first_fetched_at': '2026-10-05'}) + '\n'
                                              + _j.dumps({'response_sha256': 'p' * 64}) + '\n')
        monkeypatch.setenv('SPENDING_DATA_BASE', str(base))
        mans = ans._lake_manifests('spending')
        assert [m['partition'] for m in mans] == ['fiscal_year=2027'], base
        assert mans[0]['summary']['digest'] == 'x' * 64 and len(mans[0]['pages']) == 1
