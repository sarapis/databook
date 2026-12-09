"""/jobs-exams' per-exam context (modules/examcontext; an agency user's report, 2026-11-14):
the title's last offering before this window, its active list, its budgeted positions."""
import importlib.util
import os

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("_examcontext", os.path.join(API, "modules", "examcontext.py"))
ec = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ec)


def _w(code, start, end):
    return {"title_code": code, "application_period_start": start + "T00:00:00.000",
            "application_period_end_date": end + "T00:00:00.000"}


def test_last_offered_is_the_latest_earlier_window_from_the_schedule_or_the_rollup():
    wins = [_w("12627", "2026-12-03", "2026-12-23"), _w("12627", "2025-02-05", "2025-02-25"), _w("70112", "2026-11-01", "2026-11-30"),
            _w(None, "2026-11-01", "2026-11-30")]
    summ = [{"title_code": "12627", "last_exam_close": "2023-06-27", "lists": 2, "list_eligibles": 2751, "positions": 900},
            {"title_code": "70112", "last_exam_close": "2026-11-30", "lists": 1, "list_eligibles": 31309, "positions": 7000}]
    out = ec.attach(wins, summ)
    assert out[0]["title_context"] == {"last_offered": "2025-02-25", "lists": 2, "list_names": 2751, "positions": 900}
    assert out[1]["title_context"]["last_offered"] == "2023-06-27"      # only the rollup's earlier window
    assert out[2]["title_context"]["last_offered"] is None               # its own close is not "before it opened"
    assert out[3]["title_context"] is None                               # no title code, no context


def test_a_code_matches_after_padding_and_an_unknown_title_gets_none():
    out = ec.attach([_w("0817", "2026-12-01", "2026-12-20"), _w("99999", "2026-12-01", "2026-12-20")],
                    [{"title_code": "00817", "last_exam_close": None, "lists": None, "list_eligibles": None, "positions": None}])
    assert out[0]["title_context"] == {"last_offered": None, "lists": 0, "list_names": 0, "positions": 0}
    assert out[1]["title_context"] is None


def test_get_exams_attaches_it_from_title_summary():
    src = open(os.path.join(API, "main.py"), encoding="utf-8").read()
    body = src[src.index("async def get_exam_windows"):src.index("@app.get('/get/exams/notice-text")]
    assert "examcontext.attach(wins, summary)" in body and "examcontext.SQL" in body
