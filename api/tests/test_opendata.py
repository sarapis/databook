"""The district open-data tabs build the SoQL the measurements say they must.

⚠ Every assertion here pins a shape MEASURED on NYC Open Data 2026-09-28 (GROUP
BY on each column; see modules/opendata.py). The map these tabs replace got
three of them wrong without anything noticing, so the tests state the bug each
guards against. They check the predicate we SEND; whether the source still
stores that shape is re-measured live by scripts/district-data-probe.py.
"""
import importlib.util
import os
import re

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
API = os.path.join(ROOT, 'api')


def _load():
    """⚠ BY PATH — conftest.py replaces the whole `modules` package with a
    MagicMock, which would satisfy every assertion below."""
    spec = importlib.util.spec_from_file_location(
        '_opendata_test', os.path.join(API, 'modules', 'opendata.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


od = _load()


# ── the five-borough bug ──────────────────────────────────────────────────────

BARE_BOARD = ["rodent-inspections", "evictions", "bedbug-reports", "hpd-violations"]


@pytest.mark.parametrize("key", BARE_BOARD)
def test_a_bare_board_number_is_always_paired_with_its_borough(key):
    """The map filtered `community_board = '2'` alone, so Brooklyn CD 2 showed
    CB 2 from all five boroughs (rodents: ~19% of rows were Brooklyn's)."""
    w = od.where_clause(key, "cd", "302")
    assert w is not None
    assert "BROOKLYN" in w or "boroid = '3'" in w or "boro_code = '3'" in w, w
    assert " AND " in w


def test_county_names_are_accepted_alongside_borough_names():
    """Evictions stores 'BROOKLYN' and 'KINGS' (74 rows)."""
    w = od.where_clause("evictions", "cd", "302")
    assert "'BROOKLYN'" in w and "'KINGS'" in w


@pytest.mark.parametrize("key", sorted(od.DATASETS))
def test_no_filter_wraps_a_column_in_a_function(key):
    """A function over the column costs Socrata its index: rodents went from
    >120s (timed out) to 0.8s, bedbugs from 7.9s to 0.6s."""
    for t in od.DATASETS[key]["where"]:
        sample = {"cd": "302", "cc": "3", "nta": "BK0101", "sd": "2",
                  "bb": "3", "zipcode": "11213", "pp": "75", "nycongress": "8",
                  "fb": "46", "dsny": "311", "sa": "62", "ss": "24"}[t]
        w = od.where_clause(key, t, sample, "Greenpoint")
        assert not re.search(r"\b(upper|lower|trim)\(", w), (key, t, w)


def test_311_community_board_is_number_then_borough():
    assert od.where_clause("311-requests", "cd", "302") == "community_board = '02 BROOKLYN'"
    assert od.where_clause("311-requests", "cd", "501") == "community_board = '01 STATEN ISLAND'"


# ── the zero-padding bug ─────────────────────────────────────────────────────

@pytest.mark.parametrize("key", [k for k in od.dataset_keys_for("cc")
                                 if not isinstance(od.DATASETS[k]["where"]["cc"], od.decimal)])
def test_council_districts_match_both_spellings(key):
    """311 and restaurants store '03', most others '3', DOB Job Filings BOTH.
    Sending one spelling drops rows silently."""
    w = od.where_clause(key, "cc", "3")
    assert "'3'" in w and "'03'" in w, w


def test_a_decimal_council_district_has_one_spelling():
    """Parks' tree requests store '3.0' only (52 values: 51 districts and blank, measured 2026-11-13)."""
    assert od.where_clause("tree-requests", "cc", "3") == "citycouncil = '3.0'"


def test_a_two_digit_council_district_is_not_padded_twice():
    w = od.where_clause("311-requests", "cc", "38")
    assert w == "council_district = '38'"


# ── the 2010-vintage NTA bug ─────────────────────────────────────────────────

# measured share of rows whose NTA value is a 2020 NTA name
_NTA_2010 = {"restaurant-inspections": "2010 codes ('MN17')",
             "evictions": "39% 2020 names",
             "dob-job-filings": "78% 2020 names"}


@pytest.mark.parametrize("key", sorted(_NTA_2010))
def test_datasets_with_2010_neighbourhoods_have_no_nta_tab(key):
    assert "nta" not in od.DATASETS[key]["where"], _NTA_2010[key]


def test_nta_filters_by_the_2020_name_and_its_50_character_truncation():
    name = "Breezy Point-Belle Harbor-Rockaway Park-Broad Channel"
    w = od.where_clause("hpd-violations", "nta", "QN1491", name)
    assert w == f"nta IN ('{name}', '{name[:50]}')"


def test_an_nta_filter_needs_a_resolved_name():
    assert od.where_clause("rodent-inspections", "nta", "BK0101", None) is None


# ── injection and ids ────────────────────────────────────────────────────────

@pytest.mark.parametrize("dist_type,bad", [
    ("cd", "302' OR '1'='1"), ("cd", "999"), ("cd", "02"),
    ("cc", "3 OR 1=1"), ("cc", "123"),
    ("nta", "bk0101"), ("nta", "XX0101"),
    ("sd", "1;"),
    ("fb", "4 6"), ("dsny", "611"), ("dsny", "31"), ("sa", "62.0"), ("ss", "1'"),
])
def test_only_ids_matching_the_type_pattern_reach_soql(dist_type, bad):
    """SoQL has no bind parameters: the id patterns are the whole defence."""
    for key in od.dataset_keys_for(dist_type):
        assert od.where_clause(key, dist_type, bad, "Greenpoint") is None


def test_a_quote_in_a_seeded_name_cannot_break_the_literal():
    w = od.where_clause("rodent-inspections", "nta", "BK0101", "O'Brien Park")
    assert "'O''Brien Park'" in w


def test_an_unknown_dataset_or_type_has_no_tab():
    assert od.where_clause("no-such", "cd", "302") is None
    assert od.where_clause("311-requests", "sd", "2") is None


# ── the request shape ────────────────────────────────────────────────────────

def test_rows_are_newest_first_bounded_and_non_null_dated():
    p = od.rows_params("311-requests", "x = 'y'")
    assert p["$order"] == "created_date DESC,:id", "ties on the date need Socrata's row id"
    assert p["$limit"] == str(od.ROW_LIMIT)
    assert p["$where"] == "(x = 'y') AND created_date IS NOT NULL"
    assert p["$select"].startswith("created_date")


def test_every_dataset_orders_by_a_column_it_selects():
    for key, d in od.DATASETS.items():
        assert d["order"] in d["select"], key
        assert re.match(r"^[a-z0-9]{4}-[a-z0-9]{4}$", d["id"]), key


def test_the_four_phase_one_types_each_have_tabs():
    """sd has one (Fire Dispatch's school district column); the plan measured
    none on the map, which is why the census panel matters there."""
    # + fire causes, DSNY tonnage, tree requests on cd; tree requests on cc (owner, 2026-11-13)
    assert len(od.dataset_keys_for("cd")) == 12
    assert len(od.dataset_keys_for("cc")) == 10
    assert len(od.dataset_keys_for("nta")) == 4
    assert od.dataset_keys_for("sd") == ["fire-dispatch"]


# ── credentials ──────────────────────────────────────────────────────────────

def test_an_api_key_is_basic_auth_and_wins_over_an_app_token():
    """A key ID sent as X-App-Token is refused with 403 (measured 2026-09-29)."""
    env = {"SOCRATA_KEY_ID": "kid", "SOCRATA_KEY_SECRET": "sec", "SOCRATA_APP_TOKEN": "tok"}
    assert od.socrata_credentials(env) == ("basic", "kid", "sec")
    assert od.socrata_credentials({"SOCRATA_APP_TOKEN": "tok"}) == ("token", "tok")
    assert od.socrata_credentials({"SOCRATA_KEY_ID": "kid"}) is None     # half a key is none
    assert od.socrata_credentials({}) is None


def test_credentials_are_for_the_socrata_host_only():
    assert od.is_socrata("https://data.cityofnewyork.us/resource/erm2-nwe9.json")
    assert not od.is_socrata("https://factfinder-api.herokuapp.com/selection")
    assert not od.is_socrata("https://data.cityofnewyork.us.evil.example/x")


def test_the_router_session_carries_no_credentials():
    """It also calls FactFinder, so credentials go per request, gated on the host."""
    src = open(os.path.join(API, 'routers', 'districtdata.py'), encoding='utf-8').read()
    http = src[src.index("def _http()"):src.index("def _socrata_kwargs")]
    assert "socrata_credentials" not in http and "X-App-Token" not in http and "auth=" not in http
    kw = src[src.index("def _socrata_kwargs"):]
    assert kw.index("is_socrata(url)") < kw.index("socrata_credentials()")
    assert src.count("**_socrata_kwargs(url)") == 2
