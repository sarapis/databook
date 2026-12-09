"""Community boards' Civil List rows land on the board their name spells out.

The Civil List writes "COMMUNITY BOARD NO.3-MANHA" (the borough cut short), and
the normalizer's fuzzy matcher put every such name on the board with the same
number in whichever borough came first: on 2026-10-30, 35 boards' people sat on
another borough's Workforce tab (apply_community_board_names.py fixes the
matches; site_consistency checks them weekly on prod).
"""
import importlib.util
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


cn = _load("curatednames", "modules/curatednames.py")

# Every board name in the Civil List (NYC Open Data ye3c-m4ga, "dpt" and
# "agency_name", read 2026-10-30), spelling slips included: "N0.9", "NO.1 BRONX".
CIVIL_LIST = {
    "341": "COMMUNITY BOARD NO.1-MANHA", "342": "COMMUNITY BOARD NO.2-MANHA",
    "343": "COMMUNITY BOARD NO.3-MANHA", "344": "COMMUNITY BOARD NO.4-MANHA",
    "345": "COMMUNITY BOARD NO.5-MANHA", "346": "COMMUNITY BOARD NO.6-MANHA",
    "347": "COMMUNITY BOARD NO.7-MANHA", "348": "COMMUNITY BOARD NO.8-MANHA",
    "349": "COMMUNITY BOARD N0.9-MANHA", "350": "COMMUNITY BOARD NO.10-MANH",
    "351": "COMMUNITY BOARD NO.11-MANH", "352": "COMMUNITY BOARD NO.12-MANH",
    "381": "COMMUNITY BOARD NO.1 BRONX", "382": "COMMUNITY BOARD NO.2-BRONX",
    "383": "COMMUNITY BOARD NO.3-BRONX", "384": "COMMUNITY BOARD NO.4 BRONX",
    "385": "COMMUNITY BOARD NO.5-BRONX", "386": "COMMUNITY BOARD NO.6-BRONX",
    "387": "COMMUNITY BOARD NO.7-BRONX", "388": "COMMUNITY BOARD NO.8-BRONX",
    "389": "COMMUNITY BOARD NO.9-BRONX", "390": "COMMUNITY BOARD NO.10-BRON",
    "391": "COMMUNITY BOARD NO.11-BRON", "392": "COMMUNITY BOARD NO.12-BRON",
    **{str(430 + n): f"COMMUNITY BOARD NO.{n}-QUEE" + ("N" if n < 10 else "") for n in range(1, 15)},
    **{str(470 + n): f"COMMUNITY BOARD NO.{n}-BROO" + ("K" if n < 10 else "") for n in range(1, 19)},
    **{str(490 + n): f"COMMUNITY BOARD NO.{n}-RICHM" for n in range(1, 4)},
}
BOROUGH_OF_CODE = [(341, 352, "Manhattan", 340), (381, 392, "Bronx", 380), (431, 444, "Queens", 430),
                   (471, 488, "Brooklyn", 470), (491, 493, "Staten Island", 490)]


def _board(code):
    c = int(code)
    for lo, hi, boro, base in BOROUGH_OF_CODE:
        if lo <= c <= hi:
            return f"{boro} Community Board # {c - base}"
    raise AssertionError(code)


# The register as it stands: each board's id is 17001 + its four-digit agency code
# (Manhattan Community Board # 3 is 170010343, Bronx # 3 is 170010383).
REGISTER = {_board(c): f"17001{int(c):04d}" for c in CIVIL_LIST}


def test_the_fixture_is_every_board():
    assert len(CIVIL_LIST) == 59 and len(REGISTER) == 59


@pytest.mark.parametrize("code,name", sorted(CIVIL_LIST.items()))
def test_every_civil_list_board_name_is_read_as_its_own_board(code, name):
    # "N0.9-MANHA" (a zero) was read as no board at all until 2026-10-30.
    assert cn.community_board(name, REGISTER) == (_board(code), f"17001{int(code):04d}")


def test_a_board_number_alone_is_never_read_as_a_board():
    assert cn.community_board("COMMUNITY BOARD NO.3", REGISTER) is None
    assert cn.community_board("BXCB", REGISTER) is None


# ── the job that applies them ────────────────────────────────────────────────

sys.path.insert(0, os.path.join(ROOT, "modules"))
job = _load("apply_community_board_names", "apply_community_board_names.py")


def _named(name, *datasets):
    return {"source_text": name, "datasets": [{"id": i, "core_text": c} for i, c in datasets]}


def test_a_board_on_another_borough_is_corrected_in_each_dataset_that_has_it():
    names = [
        # measured 2026-10-30: Manhattan CB 3's rows on Bronx CB 3
        _named("COMMUNITY BOARD NO.3-MANHA", (6, "Bronx Community Board # 3"), (64, "Manhattan Community Board # 3")),
        _named("COMMUNITY BOARD NO.3-BRONX", (6, "Bronx Community Board # 3")),
        _named("Department of Sanitation", (6, "Department of Sanitation")),
    ]
    reg = dict(REGISTER, **{"Department of Sanitation": "170010827",
                            "COMMUNITY BOARD NO.3-BRONX": "170010383"})
    got = {n: (oid, wrong, known) for n, _, oid, wrong, known in job.plan(names, reg)}
    assert got == {"COMMUNITY BOARD NO.3-MANHA": ("170010343", [6], False),
                   "COMMUNITY BOARD NO.3-BRONX": ("170010383", [], True)}


def test_an_unmatched_board_name_is_corrected_too():
    got = job.plan([_named("COMMUNITY BOARD NO.2-QUEEN", (9, ""))], REGISTER)
    assert got == [("COMMUNITY BOARD NO.2-QUEEN", "Queens Community Board # 2", "170010432", [9], False)]


def test_the_dry_run_writes_nothing_and_apply_names_who():
    src = open(os.path.join(ROOT, "apply_community_board_names.py")).read()
    assert "orgaliases.dictionary(conn, create=apply)" in src      # no DDL on a dry run
    assert src.index("if not apply:") < src.index("orgaliases.add(")
    assert src.index("if not apply:") < src.index("{NORMALIZER_BASE_URL}/names/orgs/resolve")
    assert "--apply needs --actor" in src
    assert "NORMALIZER_API_KEY" in src


# ── the weekly check on prod ─────────────────────────────────────────────────

spec = importlib.util.spec_from_file_location("site_consistency", os.path.join(ROOT, "site_consistency.py"))
sc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sc)


def _db(monkeypatch, civil):
    def rows(sql):
        if "wegov_orgs" in sql:
            return list(REGISTER.items())
        return civil
    monkeypatch.setattr(sc, "db_rows", rows)


def test_the_weekly_check_fails_on_a_board_carrying_another_boroughs_id(monkeypatch):
    _db(monkeypatch, [("COMMUNITY BOARD NO.3-MANHA", "170010383", 53),
                      ("COMMUNITY BOARD NO.3-BRONX", "170010383", 22)])
    with pytest.raises(AssertionError, match="1 board names"):
        sc.every_community_boards_civil_list_rows_carry_that_board()


def test_the_weekly_check_passes_when_each_board_carries_its_own_id(monkeypatch):
    _db(monkeypatch, [(n, f"17001{int(c):04d}", 30) for c, n in CIVIL_LIST.items()])
    sc.every_community_boards_civil_list_rows_carry_that_board()


def test_the_weekly_check_cannot_pass_having_read_nothing(monkeypatch):
    _db(monkeypatch, [])
    with pytest.raises(sc.Skip):
        sc.every_community_boards_civil_list_rows_carry_that_board()
    _db(monkeypatch, [("COMMUNITY BOARDS (ALL)", "1", 5), ("COMMUNITY BOARD NO.3", "1", 5)])
    with pytest.raises(AssertionError, match="reads too little"):
        sc.every_community_boards_civil_list_rows_carry_that_board()
