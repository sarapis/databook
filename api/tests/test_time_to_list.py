"""Per-title time from application close to an established list (handoff §7 A6).

Known answer, run on prod 2026-10-19 (dry run in a throwaway container, live list
summaries: 876 active and 1,251 terminated (exam, title) groups): windows closing
July 2019 to March 2025 = 914, joined 477, median 350 days. Exactly the
civil-service-reform site's Time to hire figure, by its method.
"""
import asyncio
import datetime as dt
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")
sys.path.insert(0, API)
_spec = importlib.util.spec_from_file_location("build_time_to_list", os.path.join(API, "build_time_to_list.py"))
b = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(b)
# conftest replaces the `modules` package with a MagicMock (CLAUDE.md): the builder's
# examschedule must be the real one, loaded by path, or every key is a mock.
_es = importlib.util.spec_from_file_location("examschedule_real", os.path.join(API, "modules", "examschedule.py"))
b.examschedule = importlib.util.module_from_spec(_es)
_es.loader.exec_module(b.examschedule)


def _win(num, opened, closed, title="Sanitation Worker", code=""):
    return {"exam_key": b.examschedule.exam_key(num), "exam_title": title, "open_competitive_promotion": "Open Competitive",
            "application_period_start": opened + "T00:00:00.000", "application_period_end_date": closed + "T00:00:00.000",
            "title_code": code}


def _lists(*rows):
    return b.lists_by_exam({"terminated": [
        {"exam_no": n, "established_date": d + "T00:00:00.000", "list_title_code": c, "list_title_desc": "T",
         "candidates": "10"} for n, d, c in rows]})


def test_the_builder_runs_on_the_real_exam_schedule_module():
    assert b.examschedule.exam_key("300") == "0300"


def test_the_earliest_list_after_close_and_a_reused_number_goes_to_the_later_window():
    wins = [_win("300", "2019-01-01", "2019-01-31"), _win("0300", "2022-01-01", "2022-01-31")]
    out = {r["closed"].year: r for r in b.join(wins, _lists(("0300", "2023-01-10", "70112"), ("300", "2024-05-01", "70112")))}
    # Both lists came after BOTH closes: they belong to the nearer, later window, and the
    # earlier window counts as not joined (the document's rule).
    assert out[2022]["established"] == dt.date(2023, 1, 10) and out[2022]["days"] == 344
    assert out[2019]["established"] is None and out[2019]["days"] is None
    assert out[2022]["title_code"] == "70112", "a window reaches its title through its list"


def test_a_list_before_the_close_never_joins_and_padding_matches_numbers():
    wins = [_win("514", "2020-01-01", "2020-01-31", code="31220")]
    out = b.join(wins, _lists(("0514", "2019-12-01", "31220")))
    assert out[0]["days"] is None and out[0]["title_code"] == "31220", "no list: the schedule's own code, padded"
    out = b.join(wins, _lists(("0514", "2020-06-01", "31220")))
    assert out[0]["days"] == 122


def test_the_known_answer_counts_each_window_once_in_the_cohort():
    rows = [{"exam_key": "1", "opened": dt.date(2019, 1, 1), "closed": dt.date(2019, 8, 1), "days": 100},
            {"exam_key": "1", "opened": dt.date(2019, 1, 1), "closed": dt.date(2019, 8, 1), "days": 100},
            {"exam_key": "2", "opened": dt.date(2020, 1, 1), "closed": dt.date(2020, 2, 1), "days": None},
            {"exam_key": "3", "opened": dt.date(2025, 4, 1), "closed": dt.date(2025, 4, 30), "days": 5}]
    assert b.known_answer(rows) == {"windows": 2, "joined": 1, "median_days": 100}


class _Conn:
    def __init__(self):
        self.run, self.rolled_back, self.records = [], False, []

    async def fetch(self, sql, *a):
        return [{"title_code": "", "exam_title": "X", "exam_number": "300", "application_period_start": "01/01/2022",
                 "application_period_end_date": "01/31/2022", "open_competitive_promotion": "OC",
                 "data_current_as_of": "07/22/2026"}]

    async def fetchval(self, sql, *a):
        return False

    async def execute(self, sql, *a):
        self.run.append(sql)

    async def copy_records_to_table(self, table, records, columns):
        self.records = records

    def transaction(self):
        conn = self

        class _T:
            async def __aenter__(self):
                return self

            async def __aexit__(self, et, e, tb):
                conn.rolled_back = et is not None
                return False
        return _T()


def test_a_dry_run_rolls_back_and_archives_and_records_nothing(monkeypatch):
    archived, recorded = [], []

    async def _arch(*a, **k):
        archived.append(a)

    async def _rec(*a, **k):
        recorded.append(a)
    monkeypatch.setattr(b.rawarchive, "configured", lambda: True)
    monkeypatch.setattr(b.rawarchive, "archive_async", _arch)
    monkeypatch.setattr(b.provenance, "record", _rec)
    summ = {"terminated": [{"exam_no": "0300", "established_date": "2022-06-01T00:00:00.000",
                            "list_title_code": "70112", "list_title_desc": "T", "candidates": "3"}]}
    src = {"terminated": {"url": "u", "sha256": "a" * 64, "bytes": 1, "fetched_at": dt.datetime.now(dt.timezone.utc), "body": b"x"}}
    c = _Conn()
    res = asyncio.run(b.build(c, apply=False, summaries=summ, sources={k: dict(v) for k, v in src.items()}))
    assert res["status"] == "dry-run" and c.rolled_back and not any("RENAME" in s for s in c.run)
    assert archived == [] and recorded == [], "a dry run touches nothing, R2 and source_provenance included"
    c = _Conn()
    res = asyncio.run(b.build(c, apply=True, summaries=summ, sources={k: dict(v) for k, v in src.items()}))
    assert res["status"] == "ok" and len(archived) == 1 and len(recorded) == 1, "an applied build records each fetch"


def test_the_route_is_declared_before_the_generic_table_route_and_pads_the_code():
    main = open(os.path.join(API, "main.py"), encoding="utf-8").read()
    assert main.index("@app.get('/get/titles/{id}/time-to-list'") < main.index("@app.get('/get/titles/{id}/{tbl}'")
    body = main[main.index("async def get_title_time_to_list("):main.index("@app.get('/get/titles/{id}/{tbl}'")]
    assert "rjust(5, '0')" in body and "except asyncpg.exceptions.UndefinedTableError:" in body
    view = open(os.path.join(ROOT, "app", "resources", "views", "titleexams.blade.php"), encoding="utf-8").read()
    assert "@if ($ttl === false)" in view and 'tier="derived"' in view and "No list found" in view


def test_a_window_still_open_is_out_of_the_denominator_and_never_no_list_found():
    main = open(os.path.join(API, "main.py"), encoding="utf-8").read()
    body = main[main.index("async def get_title_time_to_list("):main.index("@app.get('/get/titles/{id}/{tbl}'")]
    assert "r['open'] = str(r['closed'])[:10] >= today" in body
    assert "'closed_windows': sum(1 for r in rows if not r['open'])" in body
    view = open(os.path.join(ROOT, "app", "resources", "views", "titleexams.blade.php"), encoding="utf-8").read()
    assert "of {{ $closedN }} closed application" in view and "'Applications close ' . $w['closed']" in view
