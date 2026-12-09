"""Every paged source shares one manifest format and one verifier (2026-10-05).

modules/pagelog builds the manifest a paged fetch is recorded by (owner decision:
one record per fetch); provenance.manifest_source verifies it. These pin the
format, the loaders that now log their pages, and where each one's record lands.
"""
import asyncio
import importlib.util
import json
import os

import pytest

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, *rel.split("/")))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_a_pagelog_manifest_verifies_and_names_each_request():
    pl = _load("pagelog_t", "modules/pagelog.py")
    prov = _load("prov_t", "modules/provenance.py")
    log = pl.PageLog("https://data.cityofnewyork.us", kind="socrata-pages", archive=False)
    for i in range(3):
        log.add(f"https://data.cityofnewyork.us/resource/x.csv?$offset={i * 5000}", f"page{i}".encode())
    body = log.manifest(table="doing_business_people", records=12)
    src = prov.manifest_source(body, archive=False)
    assert src["kind"] == "pages" and src["pages"] == 3 and src["bytes"] == 15
    pages = [json.loads(l) for l in body.decode().splitlines()[1:]]
    assert pages[2]["request"].endswith("$offset=10000")


def test_a_pagelog_refuses_text_and_an_empty_fetch():
    pl = _load("pagelog_t2", "modules/pagelog.py")
    log = pl.PageLog("u", archive=False)
    with pytest.raises(TypeError):
        log.add("u", "decoded text")
    with pytest.raises(ValueError):
        log.manifest()


def test_doing_business_logs_the_bytes_before_decoding_and_records_both_tables():
    src = open(os.path.join(API, "enrich_doing_business.py"), encoding="utf-8").read()
    fetch = src[src.index("async def _fetch_rows("):src.index("async def _vintage(")]
    assert "body = await resp.read()" in fetch and "resp.text()" not in fetch
    assert fetch.index("log.add_async(url, body") < fetch.index('body.decode("utf-8-sig")')
    assert '("doing_business_entities", elog, ne, ENTITIES_ID)' in src and "await log.record(conn, tbl" in src


def test_the_govoss_pull_is_one_record_against_its_meta_row():
    src = open(os.path.join(API, "build_license_procurement.py"), encoding="utf-8").read()
    fetch = src[src.index("def fetch_catalogue("):src.index("def live_facts(")]
    assert fetch.index("log.add(url, body") < fetch.index('json.loads(body.decode("utf-8"))')
    assert 'await log.record(conn, "license_catalogue_meta"' in src
    assert "log = None if args.offline" in src          # a replayed snapshot is not a fetch


def test_the_recorder_maps_district_copy_manifests_and_keeps_incremental_out_of_latest(tmp_path):
    rec = open(os.path.join(API, "record_lake_provenance.py"), encoding="utf-8").read()
    import ast
    ns = {"glob": __import__("glob"), "os": os, "re": __import__("re")}
    for node in ast.parse(rec).body:
        if isinstance(node, ast.FunctionDef) and node.name in ("manifests", "status_of"):
            exec(compile(ast.fix_missing_locations(ast.Module([node], [])), "x", "exec"), ns)
    d = tmp_path / "district-copies" / "_provenance"
    d.mkdir(parents=True)
    (d / "hpd-violations.full.jsonl").write_text("{}")
    (d / "hpd-violations.incremental.jsonl").write_text("{}")
    (d / "state.json").write_text("{}")
    assert [t for t, _ in ns["manifests"](str(tmp_path))] == ["copy:hpd-violations", "copy:hpd-violations"]
    assert ns["status_of"](b'{"status": "incremental"}\n') == "incremental"
    assert ns["status_of"](b'{"kind": "checkbook-pages"}\n') == "success"
    assert ns["status_of"](b'{"status": "drop table"}\n') == "success"
