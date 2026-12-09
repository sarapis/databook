"""Pins the 2026-10-01 retirement of the FDNY battalion pipeline.

⚠⚠ REGISTERED IS NOT RUNNING. `data_scheduler` registered post-ingest hooks for
fire_causes, fdny_inspections, fdny_violations and fire_incident_dispatch, and
`setup_data_pipeline` declared the four datasets and built a `pp_fb_crosswalk`
for the dispatch hook. Measured on prod 2026-10-01: none of the five tables
exists and `dataset_registry` has no fdny/fire row, so not one hook ever fired.
`ssq6-fkht` (inspections) no longer publishes latitude/longitude either, so its
spatial join could not have worked even if ingested. The four
`/get/districts/fb/{id}/fire_*` routes read those absent tables and so could only
500 or return empty; they now fall through to the generic district route, which
404s an unknown table.

District fire dispatch survives as a LIVE Socrata tab (`modules/opendata.py`
"fire-dispatch"), which reads no table here.

Re-adding any of this needs an ingest path first, not a hook.
"""
import importlib.util
import os
import re

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
SCHEDULER = os.path.join(API, 'data_scheduler.py')
SETUP = os.path.join(API, 'setup_data_pipeline.py')
MAIN = os.path.join(API, 'main.py')

RETIRED_TABLES = ('fire_causes', 'fdny_inspections', 'fdny_violations',
                  'fire_incident_dispatch')
RETIRED_HOOKS = ('enrich_fire_causes_hook', 'enrich_inspections_hook',
                 'enrich_violations_hook', 'enrich_dispatch_hook')


def _src(path):
    with open(path, encoding='utf-8') as fh:
        return fh.read()


def _code_lines(path):
    """Source with comment-only lines dropped: the retirement notes name the
    tables on purpose, and a guard must not trip on its own tombstone."""
    return '\n'.join(l for l in _src(path).splitlines()
                     if not l.lstrip().startswith('#'))


def _hook_registry_body():
    m = re.search(r'POST_INGEST_HOOKS = \{(.*?)\n\}', _code_lines(SCHEDULER), re.S)
    assert m, 'POST_INGEST_HOOKS not found'
    return m.group(1)


def test_the_fire_enrichment_module_is_gone():
    assert not os.path.exists(os.path.join(API, 'enrich_fire_data.py'))


def test_nothing_in_the_api_imports_the_fire_enrichment_module():
    offenders = []
    for root, dirs, files in os.walk(API):
        dirs[:] = [d for d in dirs if d not in ('tests', '__pycache__', '.venv')]
        for f in files:
            if f.endswith('.py'):
                p = os.path.join(root, f)
                if re.search(r'^\s*(from|import)\s+enrich_fire_data\b',
                             _src(p), re.M):
                    offenders.append(os.path.relpath(p, API))
    assert not offenders, offenders


def test_the_scheduler_registers_no_hook_for_a_retired_fire_table():
    body = _hook_registry_body()
    for table in RETIRED_TABLES:
        assert not re.search(r'"' + table + r'"\s*:', body), (
            f'{table} has a post-ingest hook but no ingest path')
    code = _code_lines(SCHEDULER)
    for hook in RETIRED_HOOKS:
        assert hook not in code, f'{hook} is still referenced by data_scheduler'


def _load_setup():
    spec = importlib.util.spec_from_file_location('setup_data_pipeline_fire', SETUP)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_pipeline_seed_declares_no_retired_fire_dataset():
    setup = _load_setup()
    for table in RETIRED_TABLES:
        assert table not in setup.UNTRACKED_TABLES, table
        assert table not in setup.METADATA_CORRECTIONS, table


def test_the_pp_fb_crosswalk_builder_is_gone():
    code = _code_lines(SETUP)
    assert 'pp_fb_crosswalk' not in code
    assert not re.search(r'^\s*(from|import)\s+shapely', code, re.M)


def test_no_route_reads_a_retired_fire_table():
    code = _code_lines(MAIN)
    assert not re.search(r"@app\.\w+\(\s*'/get/districts/fb/", code)
    for table in RETIRED_TABLES:
        assert not re.search(r'\bFROM\s+"?' + table + r'\b', code, re.I), table
