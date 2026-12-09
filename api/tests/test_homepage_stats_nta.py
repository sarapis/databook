"""The homepage's "Hoods" count (`dist_nta` in cached_stats).

It queried `count(DISTINCT nta_name) FROM demographics`, but `demographics` is the
school demographics table, with no NTA column. Every stats run logged
`[stats] Query failed: ... "nta_name" does not exist`, and the homepage showed the
fallback, 195: the 2010 NTA count, while the district pages list the 262 2020 NTAs.
"""
import importlib.util
import json
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
SCHED = os.path.join(ROOT, 'api', 'data_scheduler.py')


def _census():
    spec = importlib.util.spec_from_file_location('census_real', os.path.join(ROOT, 'api', 'modules', 'census.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_count_is_the_neighbourhoods_the_district_pages_list():
    seed = _census().load_geo_seed()
    with open(os.path.join(ROOT, 'app', 'public', 'data', 'nta.geojson')) as fh:
        drawn = {f['properties']['nameAlt'] for f in json.load(fh)['features']}
    assert set(seed['nta_names']) == drawn
    assert len(drawn) == 262          # the 2020 NTAs, not the 2010 count of 195


def test_the_stats_job_counts_from_the_seed_not_a_table():
    src = open(SCHED).read()
    assert "stats['dist_nta'] = _nta_count()" in src
    assert 'load_geo_seed()["nta_names"]' in src
    code = re.sub(r'"""[\s\S]*?"""', '', src)            # the docstring tells the story
    assert not re.search(r'nta_name\)?\s*\n?\s*FROM demographics', code)
    assert 'FROM demographics' not in code.split("stats['dist_nta']")[1][:200]
