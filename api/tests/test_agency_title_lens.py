"""The agency lens on the org Workforce tab (docs/TITLE-EXPLORER-PLAN.md §8 item 3): the
civil service titles one organisation uses, from the title rollups.

Measured on prod 2026-10-22: ACS (170010068) uses 166 titles, 45 used by no other
agency, led by Child Protective Specialist (2,487 people, all of the City's); NYPD
(170010056) uses 275, 94 only there.
"""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_spec = importlib.util.spec_from_file_location("titleanalysis", os.path.join(ROOT, "api", "modules", "titleanalysis.py"))
ta = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ta)


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def test_the_lens_reads_the_rollups_by_org_identity_with_bound_parameters():
    for sql in (ta.AGENCY_LENS_SQL, ta.AGENCY_LENS_TOTALS_SQL):
        assert "FROM title_agency a JOIN title_summary s USING (title_code)" in sql
        assert "a.org_id = $1::bigint" in sql
    assert "LIMIT $2" in ta.AGENCY_LENS_SQL
    assert "s.agencies = 1" in ta.AGENCY_LENS_TOTALS_SQL, "'only here' is a title no other agency uses"


def test_the_workforce_payload_carries_the_lens_and_the_view_prints_it():
    main = _read("api/main.py")
    fn = main[main.index("async def organization_workforce("):main.index("async def _org_title_lens(")]
    assert "'civil_service_titles': await _org_title_lens(id)" in fn
    lens = main[main.index("async def _org_title_lens("):]
    lens = lens[:lens.index("\n\n\n")]
    assert "if not (id or '').isdigit():" in lens and "UndefinedTableError" in lens
    # asyncpg refuses a str for a $1::bigint parameter: the id travels as an int.
    assert "oid = int(id)" in lens and "(oid,)" in lens and "(oid, top)" in lens
    view = _read("app/resources/views/org_workforce.blade.php")
    assert "$wf['civil_service_titles']" in view
    for key in ("titles", "only_here", "cl_year", "ps_publication"):
        assert f"$lens['{key}']" in view
    for key in ("people", "share_of_title_pct", "agencies", "positions", "positions_mean"):
        assert f"$t['{key}']" in view
    # It links into the explorer, filtered to this agency three ways.
    assert "route('titles', ['agency' => $id])" in view
    assert "'single_agency' => 1" in view and "'not_at_agency' => 1" in view
    assert "budgeted, not pay received" in view
