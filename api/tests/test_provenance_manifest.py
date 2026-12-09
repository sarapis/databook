"""A paged fetch is ONE provenance record with a manifest (owner, 2026-10-05).

A Checkbook fiscal year is dozens of paged API calls; Doing Business and the
district copies are paged too. One row per page would make "what did this table
come from" ambiguous (LATEST_SQL takes the newest row per table: the LAST page).
So a paged fetch records the pages' digest, the page count, and the manifest's own
hash; the manifest (summary line + one line per page) is archived and downloadable.
"""
import ast
import asyncio
import hashlib
import importlib.util
import json
import os

import pytest

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _provenance():
    spec = importlib.util.spec_from_file_location('provenance_real', os.path.join(API, 'modules', 'provenance.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _page(i):
    return {"label": "spending", "request_sha256": hashlib.sha256(f"req{i}".encode()).hexdigest(),
            "response_sha256": hashlib.sha256(f"resp{i}".encode()).hexdigest(), "bytes": 1000 + i,
            "fetched_at": f"2026-10-04T02:0{i}:00+00:00"}


def _manifest(page_list, p, **over):
    pages = page_list
    summary = {"kind": "checkbook-pages", "source_url": "https://www.checkbooknyc.com/api",
               "pages": len(pages), "bytes": sum(x["bytes"] for x in pages),
               "digest": p.pages_digest(pages), "first_fetched_at": pages[0]["fetched_at"], **over}
    return ("\n".join(json.dumps(x) for x in [summary] + pages) + "\n").encode()


def test_a_manifest_becomes_one_record_of_kind_pages():
    p = _provenance()
    pages = [_page(i) for i in range(3)]
    body = _manifest(pages, p)
    src = p.manifest_source(body, archive=False)
    assert src["kind"] == "pages" and src["pages"] == 3
    assert src["sha256"] == p.pages_digest(pages)
    assert src["manifest_sha256"] == hashlib.sha256(body).hexdigest()
    assert src["bytes"] == 3003 and src["url"] == "https://www.checkbooknyc.com/api"


def test_a_manifest_that_does_not_check_out_is_refused():
    p = _provenance()
    pages = [_page(i) for i in range(3)]
    # A page's bytes changed after the digest was taken.
    with pytest.raises(ValueError, match="digest"):
        p.manifest_source(_manifest(pages, p).replace(pages[0]["response_sha256"].encode(), b"0" * 64), archive=False)
    # The summary claims a page the list does not hold.
    with pytest.raises(ValueError, match="pages"):
        p.manifest_source(_manifest(pages, p, pages=4), archive=False)


def test_the_digest_rule_is_the_extractors_own():
    p = _provenance()
    src = open(os.path.join(API, "extractors", "__init__.py"), encoding="utf-8").read()
    ns = {}
    for node in ast.parse(src).body:
        if isinstance(node, ast.FunctionDef) and node.name in ("_sha256", "pages_digest"):
            exec(compile(ast.fix_missing_locations(ast.Module([node], [])), "x", "exec"), ns)
    pages = [_page(i) for i in range(5)]
    assert ns["pages_digest"](pages) == p.pages_digest(pages)


class _Conn:
    def __init__(self):
        self.calls = []

    async def execute(self, sql, *args):
        self.calls.append((sql, args))


def test_the_record_carries_kind_pages_and_the_manifest_hash():
    p = _provenance()
    pages = [_page(i) for i in range(2)]
    src = p.manifest_source(_manifest(pages, p), archive=False)
    conn = _Conn()
    assert asyncio.run(p.record(conn, "doing_business", {"source": src, "status": "success", "rows": 9}))
    sql, args = conn.calls[-1]
    assert "kind, pages, manifest_sha256" in sql
    assert args[7:] == ("pages", 2, src["manifest_sha256"])


def test_a_single_file_still_records_as_kind_file():
    p = _provenance()
    conn = _Conn()
    src = p.digest(b"id,name\n1,a\n", "https://data.cityofnewyork.us/x.csv")
    assert asyncio.run(p.record(conn, "crol", {"source": src, "status": "success", "rows": 1}))
    assert conn.calls[-1][1][7:] == ("file", None, None)


def test_old_rows_read_as_files_and_the_columns_are_added_in_place():
    p = _provenance()
    got = p.latest_by_table([{"t": "crol", "source_url": "u", "sha256": "a" * 64, "bytes": 1, "fetched_at": "t"}])
    assert got["crol"]["kind"] == "file" and got["crol"]["pages"] is None
    for col in ("kind TEXT NOT NULL DEFAULT 'file'", "pages INTEGER", "manifest_sha256 CHAR(64)"):
        assert f"ADD COLUMN IF NOT EXISTS {col}" in p.DDL
    assert "kind, pages, manifest_sha256" in p.LATEST_SQL


def test_the_api_adds_the_columns_before_any_reader_runs():
    src = open(os.path.join(API, "main.py"), encoding="utf-8").read()
    start = src[src.index("async def startup():"):]
    assert start.index("ensure_schema(PostgresModelAsync.execute)") < start.index("_sequential_prewarm")


def test_an_answer_citing_a_paged_table_offers_the_manifest_not_a_file():
    router = open(os.path.join(API, "routers", "answers.py"), encoding="utf-8").read()
    assert 'files[src].get("kind") == "pages"' in router
    assert '"kind": "pages", "digest": f["sha256"]' in router
    view = open(os.path.join(os.path.dirname(API), "app", "resources", "views", "answers", "show.blade.php"),
                encoding="utf-8").read()
    pages_branch = view[view.index("=== 'pages')"):view.index("@elseif(!empty($e['sha256']))")]
    assert "Download the manifest" in pages_branch and "exact file" not in pages_branch
