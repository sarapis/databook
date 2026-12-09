"""The contract page reads the CONTRACT, not whichever amendment row comes first.

2026-10-05: `/oce/contract/{id}` returned `contracts`' first row for the id (no
ORDER BY); for 8,211 of 9,732 multi-row contracts on prod that was not the
contract's own row, and CT1-071-20268800049 read "Award amount $0" off its
"Decrease" amendment. It now resolves any id to modules/contractgrain's row."""
import asyncio
import importlib.util
import os

import pytest

from routers import oce  # noqa: E402

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
ROOT = os.path.dirname(API)


def _real(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, "modules", f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BASE = {"ctr_id": "5199545", "contract_id": "CT1-071-20268800049", "award_amount": 75728088.0,
        "current_amount": 15077724.0}
DECREASE = {"ctr_id": "5757839", "contract_id": "CT1-071-20268800049", "award_amount": None,
            "current_amount": -60650364.0}
PENDING = {"ctr_id": "9000001", "contract_id": None, "award_amount": 5.0, "current_amount": 5.0}


@pytest.fixture
def db(monkeypatch):
    grain = _real("contractgrain")
    monkeypatch.setattr(oce, "contractgrain", grain)
    calls = []

    async def select_safe(sql, params=()):
        calls.append((sql, list(params)))
        if "WHERE ctr_id = $1" in sql:
            return [dict(r) for r in (BASE, DECREASE, PENDING) if r["ctr_id"] == params[0]]
        if sql.startswith(grain.current_sql("WHERE contract_id = $1")):
            # the grain's own ordering, applied to the fixture rows
            rows = [r for r in (BASE, DECREASE) if r["contract_id"] == params[0]]
            rows.sort(key=lambda r: (r["current_amount"] is None, -(r["current_amount"] or 0)))
            return [dict(rows[0])] if rows else []
        raise AssertionError(f"unexpected query: {sql}")
    monkeypatch.setattr(oce.PostgresModelAsync, "select_safe", select_safe, raising=False)
    return calls


def test_an_amendments_ctr_id_resolves_to_its_contracts_own_row(db):
    row = asyncio.run(oce._contract_row("5757839"))
    assert row["ctr_id"] == "5199545" and row["award_amount"] == 75728088.0
    assert db[-1][1] == ["CT1-071-20268800049"], "looked up by the amendment's contract id"


def test_a_contract_id_reads_the_contract_grain_row(db):
    assert asyncio.run(oce._contract_row("CT1-071-20268800049"))["ctr_id"] == "5199545"


def test_a_vehicle_in_approval_is_its_own_row_and_an_unknown_id_is_none(db):
    assert asyncio.run(oce._contract_row("9000001"))["ctr_id"] == "9000001"
    assert asyncio.run(oce._contract_row("nope")) is None


def test_the_endpoint_never_takes_a_bare_first_row_again():
    src = open(os.path.join(API, "routers", "oce.py"), encoding="utf-8").read()
    body = src[src.index("async def get_contract("):src.index("# Get linked vendor")]
    assert "_contract_row(id)" in body and "FROM contracts WHERE contract_id = $1\"" not in body


def test_the_page_never_prints_a_missing_award_as_zero():
    view = open(os.path.join(ROOT, "app", "resources", "views", "procurement", "contract_profile.blade.php"),
                encoding="utf-8").read()
    assert "number_format($contract['award_amount'] ?? 0)" not in view
    assert view.count("Not recorded") >= 2




def _term_db(monkeypatch, row):
    monkeypatch.setattr(oce, "contractterm", _real("contractterm"))
    seen = []

    async def select_safe(sql, params=()):
        seen.append((sql, list(params)))
        return [row] if row else []
    monkeypatch.setattr(oce.PostgresModelAsync, "select_safe", select_safe, raising=False)
    return seen



def test_the_original_end_is_the_first_registrations_and_a_pending_amendment_is_noted(monkeypatch):
    """CT1-056-20211413877 (Kofax): first registered to 06/30/2022, now 06/30/2026,
    an in-progress amendment to 06/30/2027."""
    seen = _term_db(monkeypatch, {"original": "06/30/2022", "latest_reg": "09/09/2025"})
    t = asyncio.run(oce._amended_term({"contract_id": "CT1-K", "end_date": "06/30/2026",
                                       "pending_end_date": "06/30/2027"}))
    assert t == {"end_date": "06/30/2026", "original_end_date": "06/30/2022", "registration_date": "09/09/2025",
                 "direction": "extended", "pending_end_date": "06/30/2027"}
    assert "IS NOT NULL" in seen[-1][0] and seen[-1][1] == ["CT1-K"]


def test_a_shortened_term_is_flagged_and_an_unchanged_one_is_not(monkeypatch):
    _term_db(monkeypatch, {"original": "06/20/2029", "latest_reg": "08/29/2024"})
    t = asyncio.run(oce._amended_term({"contract_id": "X", "end_date": "06/20/2026"}))
    assert t["direction"] == "shortened" and t["original_end_date"] == "06/20/2029" and "pending_end_date" not in t
    _term_db(monkeypatch, {"original": "06/30/2025", "latest_reg": "01/13/2026"})
    assert asyncio.run(oce._amended_term({"contract_id": "X", "end_date": "06/30/2025"})) is None
    assert asyncio.run(oce._amended_term({"contract_id": None, "end_date": "06/30/2025"})) is None


def test_a_failed_lookup_is_no_flag_not_a_500(monkeypatch):
    monkeypatch.setattr(oce, "contractterm", _real("contractterm"))

    async def boom(sql, params=()):
        raise RuntimeError("connection reset")
    monkeypatch.setattr(oce.PostgresModelAsync, "select_safe", boom, raising=False)
    assert asyncio.run(oce._amended_term({"contract_id": "X", "end_date": "06/30/2026"})) is None


def test_the_page_states_the_amendment_and_the_original_end():
    view = open(os.path.join(ROOT, "app", "resources", "views", "procurement", "contract_profile.blade.php"),
                encoding="utf-8").read()
    assert "Amended term" in view and "Amendment pending" in view and r"originally ended {{ \App\Custom\DateText::date($ta['original_end_date']) }}" in view


def test_no_registered_term_with_an_amendment_in_approval_is_only_the_pending_note(monkeypatch):
    """CT1-841-20201406714: the file holds only its in-progress amendment."""
    seen = _term_db(monkeypatch, None)
    t = asyncio.run(oce._amended_term({"contract_id": "CT1-P", "end_date": None, "pending_end_date": "06/30/2027"}))
    assert t == {"end_date": None, "pending_end_date": "06/30/2027"} and not seen, "nothing to look up"
