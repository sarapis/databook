"""Every table the pipeline loads has a registry row, or the health page says it does not.

2026-10-03: 5 normalizer tables (ceqrprojects, sbscertifiedbiz, examschedule,
nyc-agencies-and-governance-organizations, mmrindicators) loaded through
/import-csv with no dataset_registry row, so the scheduler never polled them and
/about/data never listed them. The registry had been seeded from a June
snapshot of the normalizer's datasets.json; everything added since was missed.
"""
import asyncio
import os
import re

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SETUP = open(os.path.join(API, "setup_data_pipeline.py"), encoding="utf-8").read()


def _dict_keys(name):
    m = re.search(name + r" = \{(.*?)\n\}", SETUP, re.S)
    assert m, f"{name} not found"
    return m.group(1)


def test_the_registration_runs_on_every_invocation_not_behind_populate():
    main = SETUP[SETUP.index("async def main("):]
    always = main[main.index("Applying registry deactivations"):]
    assert "await register_normalizer_datasets(conn)" in always
    assert "if args.populate" not in always[:always.index("await register_normalizer_datasets(conn)")]


def test_each_normalizer_dataset_is_registered_or_excluded_once():
    reg = re.findall(r'^\s{4}"([\w-]+)": \(\s*"[^"]*",? *\s*(\d+)', _dict_keys("NORMALIZER_DATASETS"), re.M)
    ids = [int(i) for _, i in reg]
    tables = [t for t, _ in reg]
    excluded = [int(i) for i in re.findall(r"^\s{4}(\d+): ", _dict_keys("NORMALIZER_NOT_REGISTERED"), re.M)]
    assert set(tables) == {"ceqrprojects", "sbscertifiedbiz", "examschedule",
                           "nyc-agencies-and-governance-organizations", "mmrindicators"}
    assert len(ids) == len(set(ids)) and not set(ids) & set(excluded)
    assert sorted(excluded) == [25, 248, 290, 291]


def test_a_new_row_starts_from_its_last_load_so_it_is_not_reloaded_at_once():
    fn = SETUP[SETUP.index("async def register_normalizer_datasets("):]
    fn = fn[:fn.index("\nasync def ") if "\nasync def " in fn[1:] else len(fn)]
    assert "last_ingested_at" in fn and "FROM ingestion_log" in fn
    # ...but an existing row's ingest history is never overwritten
    upd = fn[fn.index("ON CONFLICT"):]
    assert "last_ingested_at" not in upd[:upd.index('"""')]


def test_the_health_payload_lists_loaded_tables_with_no_registry_row(monkeypatch):
    import routers.data_pipeline as dp

    async def fake_select(q, params=()):
        if "FROM dataset_registry r\n" in q or "FROM dataset_registry r " in q and "NOT EXISTS" not in q:
            return {"rows": [{"table_name": "nycjobs", "source_type": "socrata", "category": "x"}]}
        if "NOT EXISTS (SELECT 1 FROM dataset_registry" in q:
            return {"rows": [{"t": "ceqrprojects", "last_loaded": "2026-10-02"}]}
        return {"rows": []}
    monkeypatch.setattr(dp, "_select", fake_select)
    out = asyncio.run(dp.data_health())
    assert out["summary"]["unregistered_tables"] == [{"table_name": "ceqrprojects", "last_loaded": "2026-10-02"}]
    assert "status = 'success'" in dp.UNREGISTERED_SQL and "400 days" in dp.UNREGISTERED_SQL
