"""The Buildings & Lots counts read a typed, latitude-sorted copy of the PLUTO copy (performance #1388).

The copy is all text and sorted on bbl, so each count cast every row and read every row group: 0.27-0.39 s per new
in-view box on prod (2026-11-21). The typed file casts once and lets a box prune. The counts must not move, so these
tests run lots_stats() over a text-typed fixture with the awkward values the real copy has (blanks, padded text,
"0" years, zero-padded land use, lots without a location) and compare every answer with the query it replaced, run
on the text file itself.
"""
import asyncio
import importlib.util
import os
import random
import sys
import time
import types

import pytest

duckdb = pytest.importorskip("duckdb")

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
if API not in sys.path:
    sys.path.insert(0, API)

N = lambda c: f"TRY_CAST(nullif(trim({c}), '') AS DOUBLE)"   # noqa: E731


def _old(src, kw):
    """The query /get/map/lots/stats ran before #1388, on the text copy (the reference)."""
    where, p = ["latitude IS NOT NULL"], []
    lus = [x for x in kw.get('lu', '').split(',') if x]
    if lus:
        where.append(f"ltrim(trim(landuse), '0') IN ({', '.join('?' for _ in lus)})"); p += [x.lstrip('0') for x in lus]
    if kw.get('ymin') is not None:
        where.append(f"{N('yearbuilt')} >= ?"); p.append(kw['ymin'])
    if kw.get('ymax') is not None:
        where.append(f"{N('yearbuilt')} BETWEEN 1600 AND ?"); p.append(kw['ymax'])
    if kw.get('fmin') is not None:
        where.append(f"{N('numfloors')} >= ?"); p.append(kw['fmin'])
    if kw.get('umin') is not None:
        where.append(f"{N('unitsres')} >= ?"); p.append(kw['umin'])
    if kw.get('owner'):
        named = [x for x in kw['owner'].split(',') if x != 'U']
        parts = []
        if named:
            parts.append(f"ownertype IN ({', '.join('?' for _ in named)})"); p += named
        if 'U' in kw['owner'].split(','):
            parts.append("nullif(trim(ownertype), '') IS NULL")
        where.append("(" + " OR ".join(parts) + ")")
    if kw.get('zone'):
        where.append("left(zonedist1, 1) = ?"); p.append(kw['zone'])
    if kw.get('bbox'):
        b = [float(x) for x in kw['bbox'].split(',')]
        where.append(f"{N('longitude')} BETWEEN ? AND ? AND {N('latitude')} BETWEEN ? AND ?"); p += [b[0], b[2], b[1], b[3]]
    con = duckdb.connect()
    row = con.execute(f"SELECT count(*), sum({N('unitsres')}), sum({N('bldgarea')}), max(version) "
                      f"FROM read_parquet(?) WHERE {' AND '.join(where)}", [src] + p).fetchone()
    con.close()
    return {"lots": int(row[0] or 0), "units": int(row[1] or 0), "area": int(row[2] or 0), "pluto_version": row[3]}


def _fixture(path, n=4000, seed=5):
    rnd = random.Random(seed)
    def txt(v):
        return rnd.choice(['', ' ', None]) if rnd.random() < 0.05 else (f" {v} " if rnd.random() < 0.1 else str(v))
    rows = []
    for i in range(n):
        lat = None if rnd.random() < 0.03 else round(rnd.uniform(40.5, 40.9), 6)
        rows.append((
            f"{1000000000 + i}",
            None if lat is None else txt(round(rnd.uniform(-74.25, -73.7), 6)),
            None if lat is None else txt(lat),
            txt(rnd.choice([0, 1, 2, 6, 40, 250])),
            txt(rnd.choice([0, 1200, 5000.5, 90000])),
            txt(rnd.choice([0, 1890, 1925, 1960, 2005, 2021])),
            txt(rnd.choice([1, 2.5, 4, 12, 40])),
            rnd.choice(['01', '1', '02', '04', '10', ' 05', '', None]),
            rnd.choice(['C', 'P', 'X', '', ' ', None]),
            rnd.choice(['R6', 'C4-2', 'M1-1', 'PARK', '', None]),
            '26v2'))
    con = duckdb.connect()
    con.execute("CREATE TABLE t (bbl VARCHAR, longitude VARCHAR, latitude VARCHAR, unitsres VARCHAR, bldgarea VARCHAR, "
                "yearbuilt VARCHAR, numfloors VARCHAR, landuse VARCHAR, ownertype VARCHAR, zonedist1 VARCHAR, version VARCHAR)")
    con.executemany("INSERT INTO t VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.execute(f"COPY (SELECT * FROM t ORDER BY bbl) TO '{path}' (FORMAT PARQUET)")
    con.close()


@pytest.fixture
def mapdata(tmp_path, monkeypatch):
    src = str(tmp_path / 'pluto.parquet')
    _fixture(src)
    import modules
    monkeypatch.setattr(modules, 'buildingcopies', types.SimpleNamespace(copy_file=lambda key: src), raising=False)
    async def run(fn, *a):
        return fn(*a)
    monkeypatch.setitem(sys.modules, 'modules.duckpool', types.SimpleNamespace(to_duckdb_thread=run))
    monkeypatch.setenv('TMPDIR', str(tmp_path / 'tmp'))
    os.makedirs(tmp_path / 'tmp')
    import tempfile
    monkeypatch.setattr(tempfile, 'tempdir', None)
    from routers import mapdata as m
    monkeypatch.setattr(m, '_TYPED_LOTS', {"sig": None, "path": None})
    m._lotstats.clear()
    return m, src


def test_every_count_equals_the_query_it_replaced(mapdata):
    m, src = mapdata
    rnd = random.Random(9)
    cases = [{}, {'bbox': '-74.25,40.5,-73.7,40.9'}, {'owner': 'U'}, {'lu': '01,5'}, {'ymax': 1950}, {'zone': 'P'}]
    for _ in range(80):
        kw = {}
        if rnd.random() < .4: kw['lu'] = ','.join(rnd.sample(['01', '1', '2', '04', '5', '10'], 2))
        if rnd.random() < .3: kw['ymin'] = rnd.choice([1900, 1950, 2000])
        if rnd.random() < .3: kw['ymax'] = rnd.choice([1930, 2010])
        if rnd.random() < .3: kw['fmin'] = rnd.choice([2, 2.5, 10])
        if rnd.random() < .3: kw['umin'] = rnd.choice([1, 6, 100])
        if rnd.random() < .3: kw['owner'] = rnd.choice(['C', 'U', 'C,P,U', 'X'])
        if rnd.random() < .3: kw['zone'] = rnd.choice('RCMP')
        if rnd.random() < .8:
            x, y, d = rnd.uniform(-74.2, -73.8), rnd.uniform(40.52, 40.85), rnd.choice([0.01, 0.05, 0.2])
            kw['bbox'] = f"{x:.5f},{y:.5f},{x + d:.5f},{y + d:.5f}"
        cases.append(kw)
    for kw in cases:
        got = asyncio.run(m.lots_stats(**kw))
        assert got['available'] is True, kw
        assert {k: got[k] for k in ('lots', 'units', 'area', 'pluto_version')} == _old(src, kw), kw


def test_the_typed_file_is_built_once_and_again_when_the_copy_changes(mapdata):
    m, src = mapdata
    first = m._typed_lots()
    assert m._typed_lots() == first, 'one build per copy'
    con = duckdb.connect()
    groups = con.execute(f"SELECT count(DISTINCT row_group_id) FROM parquet_metadata('{first}')").fetchone()[0]
    con.close()
    assert groups > 0
    time.sleep(0.01)
    _fixture(src, n=500, seed=6)                 # the monthly refresh rewrites the copy
    second = m._typed_lots()
    assert second != first and os.path.exists(second) and not os.path.exists(first), 'rebuilt, and the old file removed'
    m._lotstats.clear()
    assert asyncio.run(m.lots_stats())['lots'] == _old(src, {})['lots']


def test_the_counts_read_the_typed_file_never_the_text_copy():
    src = open(os.path.join(API, 'routers', 'mapdata.py'), encoding='utf-8').read()
    fn = src.split('def _lots_stats(')[1].split('\ndef ')[0]
    assert '_typed_lots()' in fn and 'copy_file' not in fn
    stats = src.split('async def lots_stats(')[1].split('@router.get')[0]
    assert '_num_sql(' not in stats, 'a cast per row per call is what #1388 removed'
