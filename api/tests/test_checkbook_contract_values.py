"""A contract whose PASSPort file has no base row takes Checkbook's figure (2026-10-05).

6,317 registered contracts carried only their later changes, and the contract grain
read the largest change as the contract's value (CT1-850-20141408086: $8,149 "CO#61";
Checkbook: $7,294,787). Checkbook's current amount matched PASSPort's own total on
99 of 99 contracts that DO have a base row. docs/BASELESS-CONTRACTS.md.
"""
import importlib.util
import os

import pytest

import data_scheduler as s

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
ROOT = os.path.dirname(API)
C = s._CONTRACTS_COLS

# conftest mocks the `modules` package; the loader's base-row rule must be the real one.
_spec = importlib.util.spec_from_file_location("contractgrain_real", os.path.join(API, "modules", "contractgrain.py"))
_cg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_cg)


@pytest.fixture(autouse=True)
def _real_contractgrain(monkeypatch):
    monkeypatch.setattr(s, "contractgrain", _cg)


def _rec(cid, award, current, ctr="1", method=None):
    vals = {c: None for c in C}
    vals.update(ctr_id=ctr, contract_id=cid, award_amount=award, current_amount=current,
                end_date="06/30/2029", procurement_method=method)
    return tuple(vals[c] for c in C)


def _col(rec, name):
    return rec[C.index(name)]


def test_checkbooks_figure_goes_on_the_leading_row_of_a_baseless_contract():
    recs = [_rec("CT1-A", None, 8149.0, "1"), _rec("CT1-A", None, 2000.0, "2")]
    out = s._checkbook_value_without_base_row(recs, {"CT1-A": 7294787.0})
    assert _col(out[0], "current_amount") == 7294787.0 and _col(out[0], "value_source") == "checkbook"
    assert _col(out[1], "current_amount") == 2000.0 and _col(out[1], "value_source") is None


def test_a_contract_checkbook_lacks_is_unknown_never_its_largest_change():
    recs = [_rec("CT1-B", None, 500.0), _rec("CT1-B", None, 900.0)]
    out = s._checkbook_value_without_base_row(recs, {"CT1-B": None})
    assert all(_col(r, "current_amount") is None for r in out)
    assert all(_col(r, "value_source") == "not_in_passport" for r in out)


def test_a_contract_with_a_base_row_or_never_asked_is_untouched():
    recs = [_rec("CT1-C", 1000.0, 1500.0), _rec("CT1-D", None, 300.0)]
    out = s._checkbook_value_without_base_row(recs, {"CT1-C": 9e9})
    assert out == recs


def test_a_change_larger_than_checkbooks_total_skips_the_contract():
    # Lowering the leading row would hand the grain to the other change row.
    recs = [_rec("CT1-E", None, 900.0), _rec("CT1-E", None, 870.0)]
    out = s._checkbook_value_without_base_row(recs, {"CT1-E": 850.0})
    assert out == recs


def test_a_change_equal_to_checkbooks_total_up_to_float32_rounding_is_not_skipped():
    import struct
    as_real = struct.unpack("f", struct.pack("f", 69_480_123.45))[0]      # what `real` stores
    checkbook = as_real - 0.04                  # Checkbook's exact figure, a few cents below
    recs = [_rec("CT1-H", None, as_real), _rec("CT1-H", None, as_real)]
    out = s._checkbook_value_without_base_row(recs, {"CT1-H": checkbook})
    assert any(_col(r, "value_source") == "checkbook" for r in out)


def test_checkbooks_total_below_the_leading_change_still_applies_when_it_stays_the_lead():
    recs = [_rec("CT1-G", None, 900.0), _rec("CT1-G", None, 800.0)]
    out = s._checkbook_value_without_base_row(recs, {"CT1-G": 850.0})
    assert _col(out[0], "current_amount") == 850.0 and _col(out[0], "value_source") == "checkbook"


def test_a_contract_with_no_figure_on_any_row_gets_checkbooks():
    recs = [_rec("CT1-F", None, None), _rec("CT1-F", None, None)]
    out = s._checkbook_value_without_base_row(recs, {"CT1-F": 1234.0})
    assert sorted(_col(r, "current_amount") or 0 for r in out) == [0, 1234.0]


def test_the_rule_runs_in_the_contracts_load_and_reads_its_table():
    src = open(os.path.join(API, "data_scheduler.py"), encoding="utf-8").read()
    assert "_checkbook_value_without_base_row(\n        _unknown_when_only_reductions(_registered_only(out)), checkbook_values)" in src
    body = src[src.index("async def _passport_import("):]
    body = body[:body.index("\ndef ")]
    assert "cbv = await _checkbook_contract_values(conn)" in body
    assert "contracts_records(header, rows, orgs, cbv)" in body
    assert "value_source TEXT" in s._CONTRACTS_DDL


def _fetch_module():
    path = os.path.join(API, "fetch_checkbook_contract_values.py")
    src = open(path, encoding="utf-8").read()
    ns = {}
    import ast
    tree = ast.parse(src)
    keep = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("undash", "upsert_args", "_num", "parse_contract")]
    mod = ast.fix_missing_locations(ast.Module(
        [ast.Import([ast.alias("re")]), ast.ImportFrom("xml.etree", [ast.alias("ElementTree", "ET")], 0)] + keep, []))
    exec(compile(mod, path, "exec"), ns)
    return ns


def test_a_failed_lookup_is_never_stored_as_checkbook_lacking_the_contract():
    f = _fetch_module()
    assert f["upsert_args"]({"contract_id": "X", "found": False, "error": "Timeout()"}) is None
    assert f["upsert_args"]({"contract_id": "X", "found": False, "error": None})[1] is False


def test_checkbook_is_asked_by_the_undashed_id_and_answers_from_the_prime_record():
    f = _fetch_module()
    assert f["undash"]("CT1-850-20141408086") == "CT185020141408086"
    xml = (b"<response><transaction><vendor_record_type>Sub Vendor</vendor_record_type>"
           b"<prime_contract_current_amount>0.00</prime_contract_current_amount><prime_contract_version>1</prime_contract_version></transaction>"
           b"<transaction><vendor_record_type>Prime Vendor</vendor_record_type>"
           b"<prime_contract_current_amount>7294787.01</prime_contract_current_amount><prime_contract_version>59</prime_contract_version></transaction>"
           b"</response>")
    got = f["parse_contract"](xml)
    assert got["current_amount"] == 7294787.01 and got["version"] == 59


def test_the_pages_and_the_tool_name_the_source_and_never_print_a_bare_not_recorded():
    views = os.path.join(ROOT, "app", "resources", "views", "procurement")
    contract = open(os.path.join(views, "contract_profile.blade.php"), encoding="utf-8").read()
    vendor = open(os.path.join(views, "vendor_profile.blade.php"), encoding="utf-8").read()
    for v in (contract, vendor):
        assert "Not recorded in PASSPort" in v
        assert ">Not recorded<" not in v and "'Not recorded'" not in v
    assert "$currFromCheckbook" in contract and "'value_source'" in vendor
    mcp = open(os.path.join(API, "mcp_server.py"), encoding="utf-8").read()
    # get_contract_details prints the page's value_source (P1.1); run, not read, in
    # test_mcp_procurement_pages.py::test_the_contract_prints_where_its_figure_came_from
    assert 'value_source=checkbook' in mcp and 'value_source=not_in_passport' in mcp


def test_every_run_leaves_a_page_manifest_even_when_it_stops_early():
    """Owner, 2026-10-05: one provenance record per fetch, a manifest for a paged
    source. checkbook_post hashes every page; the run writes them out."""
    src = open(os.path.join(API, "fetch_checkbook_contract_values.py"), encoding="utf-8").read()
    body = src[src.index("async def main()"):]
    assert "take_pages()                                   # only this run's pages" in body
    loop = body[body.index("for i, r in enumerate(rows, 1):"):]
    assert loop.index("save_manifest()") < loop.index('print(f"Done:')        # periodically
    tail = loop[loop.index("Stopping at"):]
    assert "save_manifest()" in tail                                          # and after a stop
    assert 'domain="contract-values"' in body


def test_an_import_records_one_combined_manifest_and_states_the_answers_without_pages(tmp_path, monkeypatch):
    """Every run's manifest beside the answers file becomes ONE kind-'pages' record for
    checkbook_contract_value; answers fetched before manifests existed are counted."""
    import asyncio
    import hashlib
    import json
    import sys
    import types
    spec = importlib.util.spec_from_file_location("prov_cv", os.path.join(API, "modules", "provenance.py"))
    prov = importlib.util.module_from_spec(spec); spec.loader.exec_module(prov)
    ext_src = open(os.path.join(API, "extractors", "__init__.py"), encoding="utf-8").read()
    import ast
    ns = {"os": os, "json": json}
    for node in ast.parse(ext_src).body:
        if isinstance(node, ast.FunctionDef) and node.name in ("_sha256", "pages_digest", "write_page_manifest", "read_manifest"):
            exec(compile(ast.fix_missing_locations(ast.Module([node], [])), "x", "exec"), ns)
    ns["_CHECKBOOK_API_URL"] = "https://www.checkbooknyc.com/api"

    def page(i):
        return {"label": "contract-values", "request_sha256": hashlib.sha256(f"q{i}".encode()).hexdigest(),
                "response_sha256": hashlib.sha256(f"r{i}".encode()).hexdigest(), "bytes": 10,
                "fetched_at": f"2026-10-05T20:0{i}:00+00:00"}
    answers = tmp_path / "baseless.jsonl"
    answers.write_text("")
    ns["write_page_manifest"](f"{answers}.20261005T2004Z.manifest.jsonl", [page(0), page(1)], domain="contract-values")
    ns["write_page_manifest"](f"{answers}.20261006T1000Z.manifest.jsonl", [page(2)], domain="contract-values")

    recorded = []

    async def record(conn, table, result):
        recorded.append((table, result))
        return True
    fake_prov = types.SimpleNamespace(manifest_source=prov.manifest_source, record=record)
    fake_ext = types.SimpleNamespace(read_manifest=ns["read_manifest"], write_page_manifest=ns["write_page_manifest"])
    fake_mods = types.ModuleType("modules")
    fake_mods.provenance, fake_mods.rawarchive = fake_prov, types.SimpleNamespace(archive=lambda *a, **k: None)
    monkeypatch.setitem(sys.modules, "modules", fake_mods)
    monkeypatch.setitem(sys.modules, "extractors", fake_ext)

    src = open(os.path.join(API, "fetch_checkbook_contract_values.py"), encoding="utf-8").read()
    fns = {"PostgresModelAsync": None}
    for node in ast.parse(src).body:
        if isinstance(node, (ast.AsyncFunctionDef, ast.ClassDef)) and node.name in ("_record_manifests", "_Conn"):
            exec(compile(ast.fix_missing_locations(ast.Module([node], [])), "x", "exec"), fns)
    asyncio.run(fns["_record_manifests"](str(answers), 5))

    (table, result), = recorded
    assert table == "checkbook_contract_value" and result["status"] == "success" and result["rows"] == 5
    assert result["source"]["kind"] == "pages" and result["source"]["pages"] == 3
    head = json.loads(open(f"{answers}.combined.manifest.jsonl").read().splitlines()[0])
    assert head["runs"] == 2 and head["answers_without_pages"] == 2


def test_a_revision_row_carrying_an_award_does_not_make_a_base_row():
    # Prod 2026-10-19, CT1-850-20211414552: 217 change-order rows, 4 of them with an
    # award equal to their own change; the contract read "CO26", $1.5M, beside $145M paid.
    recs = [_rec("CT1-R", None, 1_500_000.0, "1", "Construction Change Order"),
            _rec("CT1-R", 1_400_860.0, 1_400_860.0, "2", "Construction Change Order"),
            _rec("CT1-R", 58_191.0, 58_191.0, "3", "Amendment"),
            _rec("CT1-R", 10.0, 10.0, "4", "Termination")]
    out = s._checkbook_value_without_base_row(recs, {"CT1-R": 150_000_000.0})
    assert _col(out[0], "current_amount") == 150_000_000.0 and _col(out[0], "value_source") == "checkbook"
    assert [_col(r, "value_source") for r in out[1:]] == [None, None, None]


def test_an_award_on_any_other_method_is_still_the_base_row():
    recs = [_rec("CT1-S", 1000.0, 1500.0, "1", "Competitive Sealed Bid"),
            _rec("CT1-S", 200.0, 200.0, "2", "Amendment"),
            _rec("CT1-T", 900.0, 900.0, "1", "Assignment")]
    out = s._checkbook_value_without_base_row(recs, {"CT1-S": 9e9, "CT1-T": 9e9})
    assert out == recs


def test_a_revision_only_contract_checkbook_lacks_keeps_no_award_for_the_grain_to_read():
    # contractgrain.VALUE is coalesce(current_amount, award_amount): with only current
    # nulled, the grain read the largest revision's award as the contract's value, on a
    # row flagged "not recorded" (review 2026-10-21).
    recs = [_rec("CT1-U", 1_400_860.0, 1_400_860.0, "1", "Construction Change Order"),
            _rec("CT1-U", 58_191.0, 58_191.0, "2", "Amendment")]
    out = s._checkbook_value_without_base_row(recs, {"CT1-U": None})
    value = [_col(r, "current_amount") if _col(r, "current_amount") is not None else _col(r, "award_amount")
             for r in out]
    assert value == [None, None]
    assert all(_col(r, "value_source") == "not_in_passport" for r in out)
    assert [_col(r, "procurement_method") for r in out] == ["Construction Change Order", "Amendment"]
