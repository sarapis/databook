"""The district census panel asks FactFinder for the right geography and never
shows a wrong answer as an estimate.

⚠ FactFinder fails silently (measured 2026-09-28, modules/census.py): an unknown
geography type can answer for another geography (`ccds/1` returned Manhattan's
1,629,477 people) and an unknown id returns `200 []`. The plausibility check is
the only thing standing between those and the page.
"""
import importlib.util
import json
import os

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
API = os.path.join(ROOT, 'api')


def _load():
    """⚠ BY PATH — conftest.py replaces `modules` with a MagicMock."""
    spec = importlib.util.spec_from_file_location(
        '_census_test', os.path.join(API, 'modules', 'census.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


census = _load()
SEED = census.load_geo_seed()


def test_every_configured_indicator_exists_in_factfinder():
    """The map's panel asked for 19 variables and 10 did not exist, so its race,
    tenure and employment rows never rendered and nothing said so."""
    with open(os.path.join(API, 'seed', 'factfinder_acs_variables.json')) as fh:
        live = set(json.load(fh)['variables'])
    missing = [v for v, *_ in census.INDICATORS if v not in live]
    assert not missing, f"not FactFinder variables: {missing}"
    # the names the map used, which must stay out
    for dead in ("wnh", "bnh", "anh", "onh", "ohu", "oocc1", "rocc1", "cni16pl", "emplyd", "uemplyd"):
        assert dead not in live


def test_population_is_pop_1_not_pop1():
    assert census.INDICATORS[0][0] == "pop_1"


# ── the seed ─────────────────────────────────────────────────────────────────

def test_every_tract_lands_in_exactly_one_council_and_one_school_district():
    """sd.geojson holds School District 10 twice; keying on the id once let the
    small piece overwrite the large one (SD 10: 1 tract instead of 79)."""
    for t in ("cc", "sd"):
        lists = SEED["tracts"][t].values()
        flat = [x for ids in lists for x in ids]
        assert len(flat) == len(set(flat)) == 2325, t
        assert all(ids for ids in lists), t
    assert len(SEED["tracts"]["cc"]) == 51
    assert len(SEED["tracts"]["sd"]) == 32
    assert len(SEED["tracts"]["sd"]["10"]) > 50


def test_nta_names_are_the_2020_edition():
    names = SEED["nta_names"]
    assert len(names) == 262
    assert names["BK0101"] == "Greenpoint"
    assert all(len(k) == 6 for k in names)   # 2020 codes; 2010 codes are 4 chars


# ── plans ────────────────────────────────────────────────────────────────────

def test_nta_and_cd_use_direct_geographies():
    assert census.plan("nta", "BK0101", SEED)["path"] == "survey/acs/ntas/BK0101"
    p = census.plan("cd", "302", SEED)
    assert p["path"] == "survey/acs/cdtas/BK02" and p["method"] == "cdta"


@pytest.mark.parametrize("dist_type", ["cc", "sd"])
def test_council_and_school_districts_aggregate_tracts(dist_type):
    """There is no council or school geotype; asking for one returns a borough."""
    p = census.plan(dist_type, "1", SEED)
    assert p["kind"] == "selection" and p["method"] == "tracts"
    assert p["geoids"] and all(len(g) == 7 for g in p["geoids"])


def test_unknown_districts_have_no_plan():
    assert census.plan("nta", "BK9999", SEED) is None
    assert census.plan("cc", "99", SEED) is None
    assert census.plan("cd", "902", SEED) is None


# ── plausibility ─────────────────────────────────────────────────────────────

def test_a_borough_answering_for_a_council_district_is_rejected():
    verdict, reason = census.plausible("cc", 1_629_477)
    assert verdict == "implausible" and "another geography" in reason


def test_no_population_is_not_an_estimate():
    assert census.plausible("nta", None)[0] == "implausible"


def test_a_park_is_flagged_not_rejected():
    assert census.plausible("nta", 12)[0] == "too_small"
    assert census.plausible("nta", 39_784) == ("ok", None)


def test_shape_keeps_moe_and_reliability_and_drops_universe_percent():
    rows, pop = census.shape([
        {"variable": "pop_1", "sum": 39784, "marginOfError": 1200, "percent": 1, "isReliable": True},
        {"variable": "wtnh", "sum": 26904, "marginOfError": 900, "percent": 0.676, "isReliable": True},
        {"variable": "mdhhinc", "sum": 127597.6, "marginOfError": 10367, "percent": None, "isReliable": False},
    ])
    assert pop == 39784
    by = {r["variable"]: r for r in rows}
    assert by["pop_1"]["percent"] is None           # a universe total, not 100%
    assert by["wtnh"]["percent"] == 0.676
    assert by["mdhhinc"]["reliable"] is False and by["mdhhinc"]["moe"] == 10367
    assert "blnh" not in by                          # absent in the response, absent here
