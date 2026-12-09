"""A COLD contract spend map is "not known yet", never "$0 spent".

⚠ Measured 2026-09-30 on a stack without the precomputed `contract_spend` table:
after an api restart, `/oce/contracts/export` reported $0.00 spent for 28,878 of
35,014 contracts that had real Checkbook payments (CT1-850-20238807786: $1.03B ->
$0.00), because `_get_contract_spend_map()` returns {} while it fills in the
background and a missing entry was read as 0. The pages printed `?? 0` too.

A WARM map with no entry still means no Checkbook payment matched the contract:
a real 0, unchanged.
"""
import os
import re
import sys

import pytest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from routers import oce  # noqa: E402

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views', 'procurement')

ROW = {"contract_id": "CT1-850-20238807786", "contract_title": "BBJ-KFAC",
       "agency": "DDC", "vendor_name": "TUTOR PERINI", "award_amount": 2958933248.0,
       "status": "Registered", "start_date": "06/29/2023", "end_date": "09/01/2029",
       "procurement_method": "Innovative", "industry": "Construction",
       "normalized_contract_id": "CT185020238807786"}
WARM = {"CT185020238807786": {"spent_to_date": 1030188447.04, "payment_count": 212,
                              "first_payment": "2023-08-01", "last_payment": "2026-09-01",
                              "raw_variants": []}}


class _Resp:
    def __init__(self):
        self.headers = {}


# ── the helper ───────────────────────────────────────────────────────────────

def test_a_cold_map_leaves_every_figure_unknown():
    c = oce._add_contract_spend(dict(ROW), None, available=False)
    assert c["spend_available"] is False
    for k in ("spent_to_date", "payment_count", "first_payment", "last_payment", "pct_used"):
        assert c[k] is None, k


def test_a_warm_map_without_an_entry_is_still_a_real_zero():
    c = oce._add_contract_spend(dict(ROW), None, available=True)
    assert c["spend_available"] is True and c["spent_to_date"] == 0.0 and c["pct_used"] == 0.0


def test_a_warm_map_with_an_entry_reports_it():
    c = oce._add_contract_spend(dict(ROW), WARM["CT185020238807786"], available=True)
    assert c["spent_to_date"] == 1030188447.04 and c["payment_count"] == 212 and c["pct_used"] == 34.8


# ── the endpoints, run for real with the database and the map patched ────────

@pytest.mark.asyncio
async def test_the_export_refuses_a_cold_map_instead_of_writing_zeros():
    with patch.object(oce.PostgresModelAsync, "select_safe", new=AsyncMock(return_value=[dict(ROW)])), \
         patch.object(oce, "_get_contract_spend_map", new=AsyncMock(return_value={})):
        resp = await oce.export_contracts()
    assert resp.status_code == 503
    assert resp.headers["Retry-After"] == "60" and resp.headers["Cache-Control"] == "no-store"
    assert b"still loading" in resp.body and b"0.0" not in resp.body


@pytest.mark.asyncio
async def test_the_export_writes_real_spend_from_a_warm_map():
    with patch.object(oce.PostgresModelAsync, "select_safe", new=AsyncMock(return_value=[dict(ROW)])), \
         patch.object(oce, "_get_contract_spend_map", new=AsyncMock(return_value=WARM)):
        resp = await oce.export_contracts()
    assert resp.status_code == 200
    lines = resp.body.decode().strip().splitlines()
    assert len(lines) == 2 and "1030188447.04" in lines[1] and ",34.8," in lines[1]


@pytest.mark.asyncio
async def test_the_contracts_list_says_when_spend_is_not_known_yet():
    async def select(sql, params=None):
        return [{"c": 1}] if "count(*)" in sql else [dict(ROW)]
    with patch.object(oce.PostgresModelAsync, "select_safe", new=AsyncMock(side_effect=select)), \
         patch.object(oce, "_get_contract_spend_map", new=AsyncMock(return_value={})), \
         patch.object(oce, "_attach_contract_meta", new=AsyncMock()):
        out = await oce.list_contracts(response=_Resp())
    assert out["spend_available"] is False
    assert out["data"][0]["spent_to_date"] is None and out["data"][0]["pct_used"] is None


def test_every_caller_passes_whether_the_map_is_warm():
    src = open(os.path.join(ROOT, 'api', 'routers', 'oce.py'), encoding='utf-8').read()
    calls = re.findall(r"_add_contract_spend\(([^\n]*)\)\n", src)
    calls = [c for c in calls if not c.startswith("contract: dict")]
    assert len(calls) >= 3, calls
    for c in calls:
        assert "available=bool(spend_map)" in c, c


# ── the pages: a null spend must never print as "$0" ─────────────────────────

@pytest.mark.parametrize("view", ["contract_profile.blade.php", "contracts.blade.php"])
def test_the_page_never_prints_an_unknown_spend_as_zero(view):
    src = open(os.path.join(VIEWS, view), encoding='utf-8').read()
    assert "['spent_to_date'] ?? 0" not in src, view
    assert "['spent_to_date'] ?? null) === null" in src, view
