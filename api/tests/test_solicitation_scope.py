"""Upcoming technology solicitations (owner, 2026-10-08; docs/UPCOMING-SOLICITATIONS-PLAN.md):
one owner for "upcoming", "one per EPIN" and "technology" (modules/solicitationscope),
shared by the classifier job, its post-ingest hook and the endpoint. The module is
loaded by path (conftest replaces `modules` with a MagicMock), the database and the
model stubbed."""
import asyncio
import datetime
import importlib.util
import json
import os
import re
import sys
from types import SimpleNamespace

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ss = _load("solicitationscope_for_tests", "modules/solicitationscope.py")


def test_the_date_parser_reads_passports_one_digit_dates_with_a_time():
    """`10/12/2026 2:00:00 PM` and `9/30/2026 12:00:00 AM`: contractterm.sql_date
    requires MM/DD/YYYY and would read every one as NULL."""
    sql = ss.sql_date('s."Due Date"')
    m = re.search(r"~ '(.+?)'", sql)
    pat = m.group(1).replace("{1,2}", "{1,2}")
    for good in ("10/12/2026", "9/30/2026", "1/1/2022"):
        assert re.fullmatch(pat, good), good
    for bad in ("2026-10-12", "", "13/1/20"):
        assert not re.fullmatch(pat, bad), bad
    assert "split_part(trim(s.\"Due Date\"), ' ', 1)" in sql, 'the time part is dropped before parsing'


def test_upcoming_is_released_and_not_due_or_recently_planned_one_row_per_epin():
    assert "u.status = 'Released' AND u.due_date >= $1::date" in ss.UPCOMING_WHERE
    assert f"u.status = 'Planned' AND u.release_date >= $1::date - {ss.PLANNED_RECENT_DAYS}" in ss.UPCOMING_WHERE
    assert 'SELECT DISTINCT ON (s."EPIN")' in ss.LATEST_SQL
    assert 'ORDER BY s."EPIN", ' in ss.LATEST_SQL and "DESC NULLS LAST, s.ctid" in ss.LATEST_SQL, \
        'the latest release stands for the EPIN, ties broken on a unique key'


def test_a_solicitation_is_reclassified_only_when_its_facts_change():
    row = {"epin": "84127Y0892", "name": "In-House Design Software Licenses", "agency": "DOT",
           "commodity": "Engineering Software", "industry": "Goods", "method": "Small Purchase",
           "program": "", "notice": "", "due_date": datetime.date(2026, 10, 8)}
    h = ss.fact_hash(row)
    assert ss.fact_hash({**row, "due_date": datetime.date(2026, 11, 1)}) == h, 'a date is not a fact it judged'
    assert ss.fact_hash({**row, "notice": "Autodesk AutoCAD licences"}) != h, 'a new notice is'


class _Client:
    def __init__(self, results):
        self.seen = []
        self.models = SimpleNamespace(generate_content=self._gen)
        self.results = results

    def _gen(self, model, contents, config):
        self.seen.append((model, contents, config))
        return SimpleNamespace(text=json.dumps({"results": self.results}),
                               usage_metadata=SimpleNamespace(prompt_token_count=1000, candidates_token_count=200,
                                                              thoughts_token_count=None))


def test_the_classifier_writes_only_what_it_was_asked_about():
    rows = [{"epin": "A1", "name": "SAP maintenance"}, {"epin": "B2", "name": "Laptops"}]
    c = _Client([{"id": "A1", "tech_relevant": True, "is_license": True, "function_category": "ERP/financials",
                  "rationale": "SAP"},
                 {"id": "ZZ-INVENTED", "tech_relevant": True, "is_license": False, "function_category": "x",
                  "rationale": "y"}])
    results, tokens = ss.classify_batch(rows, client=c)
    assert [r["id"] for r in results] == ["A1"] and tokens == (1000, 200)
    model, contents, config = c.seen[0]
    assert model == ss.MODEL == "gemini-3.1-flash-lite" and config.temperature == 0
    assert config.response_schema == ss.SCHEMA
    assert '"id": "A1"' in contents and '"notice": ""' in contents


class _Conn:
    def __init__(self, upcoming, enriched, notices=(), table=True):
        self.upcoming, self.enriched, self.notices, self.table = upcoming, enriched, notices, table
        self.executed = []

    async def fetch(self, sql, *args):
        if "FROM crol" in sql:
            return [{"pin": p, "descr": d} for p, d in self.notices]
        if "FROM solicitation_enrichment" in sql:
            return self.enriched
        assert sql.startswith(ss.UPCOMING_SQL), sql[:80]
        return self.upcoming

    async def fetchval(self, sql, *args):
        return self.table

    async def execute(self, sql, *args):
        self.executed.append((sql, args))


def _row(epin, name):
    return {"epin": epin, "name": name, "agency": "DOF", "commodity": "", "industry": "", "method": "",
            "program": ""}


def test_only_new_or_changed_and_never_curated_rows_are_classified():
    up = [_row("NEW1", "Brand new"), _row("SAME", "Unchanged"), _row("EDIT", "Changed"), _row("CUR", "Curated")]
    same_hash = ss.fact_hash({**_row("SAME", "Unchanged"), "notice": ""})
    conn = _Conn(up, [{"epin": "SAME", "fact_hash": same_hash, "curated": False},
                      {"epin": "EDIT", "fact_hash": "stale", "curated": False},
                      {"epin": "CUR", "fact_hash": "stale", "curated": True}])
    todo = asyncio.run(ss.needing_classification(conn, datetime.date(2026, 10, 8)))
    assert [r["epin"] for r in todo] == ["NEW1", "EDIT"]
    # a missing table (a dry run creates nothing) means everything is new, not a crash
    todo = asyncio.run(ss.needing_classification(_Conn(up, None, table=False), datetime.date(2026, 10, 8)))
    assert len(todo) == 4


def test_the_notice_is_the_longest_city_record_description_for_the_epin():
    conn = _Conn([], [], notices=[("A1", "short"), ("A1", "a much longer description"), ("B2", "other")])
    out = asyncio.run(ss.attach_notice(conn, [_row("A1", "x"), _row("C3", "y")]))
    assert out[0]["notice"] == "a much longer description" and out[1]["notice"] == ""


def test_the_hook_runs_after_the_index_hook_and_needs_a_key(monkeypatch):
    src = open(os.path.join(API, "data_scheduler.py"), encoding="utf-8").read()
    reg = src.index('POST_INGEST_HOOKS.setdefault("solicitations", []).append(solicitationscope.classify_hook)')
    loop = src.index("for _tbl in sorted(set(TABLE_INDEXES) | searchindexes.tables()):")
    assert loop < reg, 'the classifier must run after the indexes are restored'
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    conn = _Conn([], [])
    asyncio.run(ss.classify_hook(conn))
    assert conn.executed == [], 'no key: nothing created, nothing classified'


def test_the_endpoint_counts_the_unclassified_and_never_drops_them():
    src = open(os.path.join(API, "routers", "oce.py"), encoding="utf-8").read()
    fn = src[src.index("async def get_upcoming_tech_solicitations"):]
    assert "solicitationscope.UPCOMING_SQL" in fn and "LEFT JOIN solicitation_enrichment" in fn
    assert '"unclassified": unclassified' in fn
    assert "brief" not in fn.split('"""')[2].lower(), 'the AI briefs stay in the Workspace (owner)'
