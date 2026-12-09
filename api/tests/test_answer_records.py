"""Answer records: an agent answer is stored with the City files it rested on, and
those files are pinned out of the raw archive's 60-day buffer (owner, 2026-10-03)."""
import asyncio
import json
import os

import pytest
from fastapi import BackgroundTasks, HTTPException

import routers.answers as ans
from modules import answersources, rawarchive


class FakeDB:
    def __init__(self, provenance_rows=(), pinned=()):
        self.provenance_rows, self.pinned, self.executed, self.inserted = list(provenance_rows), set(pinned), [], []

    async def select_safe(self, sql, dd=[]):
        if "FROM pg_class" in sql:
            return [{"t": t} for t in ("contracts", "crol", "digital_contract_enrichment", "license_catalogue_meta")]
        if "FROM dataset_registry" in sql:
            return [{"t": "contracts"}, {"t": "crol"}]
        if "to_regclass" in sql:
            return [{"ok": True}]
        if "FROM source_provenance" in sql:
            return self.provenance_rows
        if "FROM license_catalogue_meta" in sql:
            return [{"generated_at": "2026-09-29T20:33:04Z", "entries": 3139}]
        if "SELECT sha256 FROM pinned_object" in sql:
            return [{"sha256": s} for s in self.pinned]
        if sql.startswith("INSERT INTO answer_record"):
            self.inserted.append(dd)
            return [{"id": 7, "created_at": "2026-10-03"}]
        return []

    async def execute(self, sql, params=[]):
        self.executed.append((sql, params))


CROL = {"t": "crol", "source_url": "https://data.cityofnewyork.us/crol", "sha256": "c" * 64, "bytes": 5,
        "fetched_at": "2026-10-04"}


@pytest.fixture
def db(monkeypatch):
    d = FakeDB([CROL])
    monkeypatch.setattr(ans, "PostgresModelAsync", d)
    monkeypatch.setattr(ans, "_ensured", True)
    return d


def test_every_mcp_tool_resolves_and_the_digital_services_tools_reach_the_lake():
    t = answersources.tool_sources()
    assert len(t) >= 50
    assert {"contracts", "lake:spending"} <= set(t["get_renewal_queue"])
    # search_contracts' agency filter reads the directory; its vendor filter names the suppliers (P1.2)
    assert t["search_notices"] == ["crol"] and t["search_contracts"] == ["contracts", "vendors", "wegov_orgs"]
    assert answersources.sources_for(["find_replacements"]) == ["external:govoss.cat"]


def test_the_procurement_tools_cite_exactly_the_tables_they_read():
    # 2026-10-07: the contract grain's SQL lives in modules/contractgrain, invisible to a
    # pattern over the tool's own text, so these cited no `contracts`; and get_contract_stats,
    # sliced up to the next tool, took on the Digital Services helpers after it and cited
    # the spending lake it never reads. Records filed from people's own AI tools pin these.
    t = answersources.tool_sources()
    # P1.1: the page's figures, paid included; P2.3: the four enrichments it now prints;
    # P2.4: the orders traced to its master agreements.
    assert t["get_vendor_profile"] == ["checkbook_master_spent", "checkbook_masters", "checkbook_order_parent",
                                       "contracts", "doing_business_crosswalk", "doing_business_entities",
                                       "doing_business_people", "dos_entity_enrichment", "lake:spending",
                                       "sbscertifiedbiz", "vendor_enrichment_meta", "vendor_evaluations", "vendors"]
    assert "checkbook_order_parent" in t["get_master_agreements"]
    # P1.1 (2026-10-08): one agency reads the Procurement tab's endpoint; a contract reads its page's
    assert t["get_contract_stats"] == ["contracts", "solicitations", "vendors", "wegov_orgs"]
    assert t["get_contract_details"] == ["contract_program", "contracts", "lake:spending", "solicitations",
                                         "vendor_evaluations", "vendors"]
    assert t["get_solicitation_details"] == ["contracts", "solicitations"]
    assert t["search_contracts"] == ["contracts", "vendors", "wegov_orgs"]
    assert "contracts" in t["get_hearing_briefing"]


def test_a_tool_cites_what_its_helpers_read_and_never_its_docstring_or_imports():
    t = answersources.tool_sources()
    # a helper the tool calls reads an /oce endpoint: its sources count
    assert {"digital_contract_enrichment", "wegov_orgs"} <= set(t["get_product_family"])
    noise = {"the", "a", "is", "this", "with", "here", "data", "other", "most", "intro", "bill",
             "committed", "search_vendors", "search_jobs", "urllib", "datetime", "modules", "jehiah"}
    for name, srcs in t.items():
        assert not noise & set(srcs), (name, sorted(noise & set(srcs)))
        assert name not in srcs and not any(s_ in t for s_ in srcs), f"{name} cites another tool's name"


def test_each_kind_of_evidence(db, monkeypatch):
    calls = []

    async def fake_pin(sha):
        calls.append(sha)
        return ("pinned", f"pinned/{sha[:2]}/{sha}.gz")
    monkeypatch.setattr(rawarchive, "pin_async", fake_pin)
    ev = {e["source"]: e for e in asyncio.run(ans.resolve(
        ["crol", "contracts", "digital_contract_enrichment", "external:govoss.cat", "committed"], set()))}
    assert ev["crol"]["kind"] == "city-file" and ev["crol"]["sha256"] == "c" * 64 and ev["crol"]["pin"] == "pinned"
    assert ev["contracts"]["kind"] == "no-file-hash"                 # registered, never hashed
    assert ev["digital_contract_enrichment"]["kind"] == "derived"    # not a City dataset
    assert ev["external:govoss.cat"]["version"].startswith("2026-09-29")
    assert "committed" not in ev, "a docstring word that is not a table is dropped"
    assert calls == ["c" * 64] and db.executed and "pinned_object" in db.executed[-1][0]


def test_a_file_already_pinned_is_not_copied_again(db, monkeypatch):
    monkeypatch.setattr(rawarchive, "pin_async", lambda sha: (_ for _ in ()).throw(AssertionError("copied again")))
    ev = asyncio.run(ans.resolve(["crol"], {"c" * 64}))
    assert ev[0]["pin"] == "already-pinned"


def test_a_lake_partition_lists_its_digest_and_queues_its_pages(db, monkeypatch, tmp_path):
    part = tmp_path / "spending" / "fiscal_year=2026"
    part.mkdir(parents=True)
    pages = [{"request_sha256": "1" * 64, "response_sha256": "a" * 64}, {"request_sha256": "2" * 64, "response_sha256": "b" * 64}]
    (part / ans.MANIFEST).write_text("\n".join(json.dumps(x) for x in [{"digest": "d" * 64, "first_fetched_at": "t"}] + pages))
    monkeypatch.setenv(ans.LAKE_BASE_ENV, str(tmp_path))
    deferred = []
    ev = asyncio.run(ans.resolve(["lake:spending"], {"a" * 64}, deferred))
    assert ev[0]["source"] == "lake:spending/fiscal_year=2026" and ev[0]["digest"] == "d" * 64
    assert ev[0]["pins"] == {"already-pinned": 1, "queued": 1} and deferred == ["b" * 64]
    monkeypatch.setenv(ans.LAKE_BASE_ENV, str(tmp_path / "none"))
    assert asyncio.run(ans.resolve(["lake:spending"], set(), []))[0]["status"] == "no page manifest yet"


def test_the_endpoint_fails_closed_and_uses_its_own_key(db, monkeypatch):
    body = ans.AnswerIn(question="q", answer="a", model="m", tools=["search_notices"])
    monkeypatch.delenv(ans.KEY_ENV, raising=False)
    with pytest.raises(HTTPException):
        asyncio.run(ans.record_answer(body, BackgroundTasks(), x_agent_key=""))    # unset key: nothing authenticates
    monkeypatch.setenv(ans.KEY_ENV, "k" * 40)
    with pytest.raises(HTTPException):
        asyncio.run(ans.record_answer(body, BackgroundTasks(), x_agent_key="wrong"))

    async def fake_pin(sha):
        return ("not-in-buffer", None)
    monkeypatch.setattr(rawarchive, "pin_async", fake_pin)
    out = asyncio.run(ans.record_answer(body, BackgroundTasks(), x_agent_key="k" * 40))
    assert out["id"] == 7 and out["evidence"][0]["pin"] == "not-in-buffer"
    stored = db.inserted[0]
    assert stored[0] == "q" and json.loads(stored[3]) == ["search_notices"] and json.loads(stored[4])[0]["source"] == "crol"
    src = open(os.path.join(os.path.dirname(ans.__file__), "..", "main.py")).read()
    assert "app.include_router(answers_router)" in src


class FakeS3:
    def __init__(self, buffered=(), pinned=()):
        self.buffered, self.pinned, self.copies = set(buffered), set(pinned), []

    def head_object(self, Bucket, Key):
        if Key not in self.pinned:
            raise RuntimeError("An error occurred (404) when calling the HeadObject operation: Not Found")

    def copy_object(self, Bucket, Key, CopySource):
        if CopySource["Key"] not in self.buffered:
            raise RuntimeError("An error occurred (NoSuchKey) when calling the CopyObject operation")
        self.copies.append((CopySource["Key"], Key))
        self.pinned.add(Key)


def test_pin_copies_inside_the_bucket_out_of_the_expiring_prefix(monkeypatch):
    monkeypatch.setenv(rawarchive.ENV_URI, "s3://databook-raw/buffer")
    sha = "e" * 64
    s3 = FakeS3(buffered={f"buffer/ee/{sha}.gz"})
    monkeypatch.setattr(rawarchive, "_s3", lambda: s3)
    assert rawarchive.pin(sha) == ("pinned", f"pinned/ee/{sha}.gz")
    assert rawarchive.pin(sha) == ("already-pinned", f"pinned/ee/{sha}.gz") and len(s3.copies) == 1
    assert rawarchive.pin("f" * 64) == ("not-in-buffer", None)
    assert not rawarchive.PIN_PREFIX.startswith("buffer"), "the bucket's expiry rule matches the 'buffer' prefix"
    monkeypatch.delenv(rawarchive.ENV_URI)
    assert rawarchive.pin(sha) == ("archive-off", None)


class ReadDB:
    def __init__(self, tables=("answer_record", "pinned_object"), pinned=("7" * 64,), record=True,
                 visibility="public"):
        self.tables, self.pinned, self.record, self.visibility = set(tables), set(pinned), record, visibility
        self.executed = []

    async def execute(self, sql, params=[]):
        self.executed.append(sql)     # _ensure's DDL (the visibility column on first read)

    async def select_safe(self, sql, dd=[]):
        if "to_regclass" in sql:
            return [{"ok": any(f"'public.{t}'" in sql for t in self.tables)}]
        if "FROM answer_record WHERE id" in sql:
            # The table holds one record; the query decides whether it may be read.
            if self.visibility != "public" and "visibility = 'public'" in sql:
                return []
            return [{"id": dd[0], "created_at": "2026-10-04", "question": "q", "answer": "a", "model": "m",
                     "tools": '["search_notices"]',
                     "evidence": json.dumps([{"source": "crol", "kind": "city-file", "sha256": "c" * 64},
                                             {"source": "examschedule", "kind": "city-file", "sha256": "7" * 64}])}] \
                if self.record else []
        if "SELECT sha256 FROM pinned_object" in sql:
            return [{"sha256": s} for s in self.pinned]
        if "FROM pinned_object WHERE sha256" in sql:
            return [{"?column?": 1}] if dd[0] in self.pinned else []
        return []


def test_a_record_reads_back_and_says_which_files_can_be_downloaded(monkeypatch):
    monkeypatch.setattr(ans, "PostgresModelAsync", ReadDB())
    out = asyncio.run(ans.get_answer(5))
    assert out["tools"] == ["search_notices"]
    assert {e["source"]: e["downloadable"] for e in out["evidence"]} == {"crol": False, "examschedule": True}


def test_no_table_or_no_row_is_a_404_not_an_error(monkeypatch):
    monkeypatch.setattr(ans, "PostgresModelAsync", ReadDB(tables=()))
    with pytest.raises(HTTPException) as e:
        asyncio.run(ans.get_answer(5))
    assert e.value.status_code == 404
    monkeypatch.setattr(ans, "PostgresModelAsync", ReadDB(record=False))
    with pytest.raises(HTTPException):
        asyncio.run(ans.get_answer(5))


def test_a_private_chat_answer_reads_like_a_missing_one_on_the_public_endpoint(monkeypatch):
    """Ask Databook (owner, 2026-10-05): a chat answer is its asker's until they
    publish it. Here the record EXISTS; only the query's filter keeps it out."""
    monkeypatch.setattr(ans, "_ensured", False)
    db = ReadDB(visibility="private")
    monkeypatch.setattr(ans, "PostgresModelAsync", db)
    with pytest.raises(HTTPException) as e:
        asyncio.run(ans.get_answer(5))
    assert e.value.status_code == 404
    # The first read after a deploy adds the column before naming it.
    assert any("ADD COLUMN IF NOT EXISTS visibility" in sql for sql in db.executed)


def test_the_writer_stores_a_chat_answer_privately_with_its_asker(db):
    out = asyncio.run(ans.file_answer("q?", "a.", "gemini-3.8-flash", ["get_renewal_queue"], "ask",
                                      BackgroundTasks(), person_id=42, visibility="private",
                                      conversation_id="c1", turn=2, removed=[["s", ["$9M"]]], cost_usd=0.012))
    assert out["id"] == 7
    row = db.inserted[-1]
    assert row[5:] == ["ask", 42, "private", "c1", 2, json.dumps([["s", ["$9M"]]]), 0.012]
    with pytest.raises(AssertionError):
        asyncio.run(ans.file_answer("q", "a", "m", [], "ask", BackgroundTasks(), visibility="secret"))


def test_only_a_pinned_file_is_served_and_never_cached(monkeypatch):
    monkeypatch.setattr(ans, "PostgresModelAsync", ReadDB())
    monkeypatch.setattr(rawarchive, "presign_pinned", lambda sha: f"https://r2.example/pinned/{sha}?sig=1")
    r = asyncio.run(ans.get_file("7" * 64))
    assert r.status_code == 302 and r.headers["location"].endswith("?sig=1") and r.headers["cache-control"] == "no-store"
    with pytest.raises(HTTPException) as e:
        asyncio.run(ans.get_file("c" * 64))       # archived maybe, but not pinned: not served
    assert e.value.status_code == 404
