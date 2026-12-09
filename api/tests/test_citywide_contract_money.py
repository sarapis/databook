"""Citywide procurement figures count CONTRACTS and keep master ceilings apart.

2026-10-05: the citywide vendors list, the agency summary, an org's vendor
activity and a solicitation's total each counted AMENDMENT rows as contracts and
summed every row's award with master-agreement ceilings in (NYC EDC led the
vendors list at $12,096.7M; a CDW master made one solicitation read "$3.0B
awarded"). They now share contractgrain.money_columns over current_sql()."""
import importlib.util
import os
import re

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
ROOT = os.path.dirname(API)
_spec = importlib.util.spec_from_file_location("contractgrain", os.path.join(API, "modules", "contractgrain.py"))
cg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cg)


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def test_money_columns_count_registered_contracts_and_split_ceilings():
    sql = cg.money_columns("M")
    assert f"COUNT(*) FILTER (WHERE {cg.REGISTERED}) AS contract_count" in sql
    assert f"FILTER (WHERE {cg.REGISTERED} AND NOT (M)), 0) AS committed" in sql
    assert f"FILTER (WHERE {cg.REGISTERED} AND (M)), 0) AS ceiling" in sql and cg.VALUE in sql


def _fn(src, start, stop):
    i = src.index(start)
    return src[i:src.index(stop, i + len(start))]


def test_the_four_citywide_sites_use_the_grain_and_the_split():
    src = _read("api/routers/oce.py")
    sites = {
        "vendors list": _fn(src, "    data_sql = f\"\"\"", "count_sql ="),
        "agency summary": _fn(src, "async def get_agency_summary(", "@router.get"),
        "org vendor activity": _fn(src, "SELECT passport_supplier_id, vendor_name, match_tier", '"latest_end": st.get'),
        "solicitation": _fn(src, "async def get_solicitation(", "@router.get"),
    }
    for name, body in sites.items():
        assert "contractgrain.money_columns(" in body and "contractgrain.current_sql(" in body, name
        assert not re.search(r"SUM\(\s*award_amount\s*\)|sum\(COALESCE\(award_amount", body), f"{name} still sums raw awards"
    # Active = not ended by the ONE rule (licensewindow; audit 2026-10-20, C9).
    assert "AND NOT {licensewindow.sql_ended('g')}) AS active_contracts" in sites["agency summary"]
    assert "LIKE '%progress%'" not in sites["agency summary"], "In Progress is an UNREGISTERED status, not active"
    assert "max({contractterm.sql_date('end_date')})" in sites["org vendor activity"], "max() over MM/DD/YYYY text orders by month"


def test_the_pages_say_committed_and_show_the_limit_apart():
    v = _read("app/resources/views/procurement/vendors.blade.php")
    assert ">Committed</a>" in v and "total_ceiling" in v and "registered amount" in v
    s = _read("app/resources/views/procurement/solicitation_profile.blade.php")
    assert "Committed @include" in s and "total_ceiling" in s
    h = _read("app/resources/views/sub/orgheader.blade.php")
    assert "committed{{ $cvCeilingPhrase }}" in h
