"""Ask Databook eval runs (api/modules/evalruns.py, routers/evals.py, agent/upload_eval.py;
owner 2026-10-09). What a verdict counts as, how a question moved between two runs,
and who may upload or read: pinned here so every page and the release check agree."""
import importlib.util
import json
import os
import re

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
ROOT = os.path.dirname(API)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ev = _load("evalruns_real", os.path.join(API, "modules", "evalruns.py"))


def test_right_failed_and_not_judged_are_one_owners_rule():
    s = ev.summary({"correct": 26, "declined_correctly": 1, "declined_wrongly": 1, "partial": 1, "wrong": 2, "error": 1})
    assert (s["right"], s["failed"], s["wrong"], s["not_judged"]) == (27, 4, 2, 1)
    assert abs(s["right_share"] - 27 / 31) < 1e-9, "a question not judged is no evidence either way"
    assert ev.summary({"error": 3})["right_share"] is None


def test_how_a_question_moved_between_two_runs():
    k = ev.kind
    assert k("correct", "wrong") == "regression"
    assert k("declined_correctly", "partial") == "regression"
    assert k("wrong", "wrong") == "drift" and k("partial", "wrong") == "drift"
    assert k("wrong", "correct") == "fixed"
    assert k("error", "wrong") == "not judged" and k("correct", "error") == "not judged"
    assert k(None, "correct") == "only in one run"
    assert k("correct", "correct") == "same"
    assert k("correct", "declined_correctly") == "changed, still right"


def test_the_p3_control_reads_as_it_did_by_hand():
    # 2026-10-09: control (ds) vs procurement on, the questions a person had to sort by hand
    a = {"A01": "correct", "O06": "wrong", "Q08": "wrong", "P02": "wrong", "S02": "partial", "G03": "error", "B01": "correct"}
    b = {"A01": "wrong", "O06": "wrong", "Q08": "wrong", "P02": "wrong", "S02": "partial", "G03": "correct", "B01": "correct"}
    rows = ev.compare({q: {"verdict": v} for q, v in a.items()}, {q: {"verdict": v} for q, v in b.items()})
    kinds = {r["qid"]: r["kind"] for r in rows}
    assert kinds == {"A01": "regression", "O06": "drift", "Q08": "drift", "P02": "drift", "S02": "drift",
                     "G03": "not judged", "B01": "same"}
    assert [r["qid"] for r in rows][0] == "A01", "what got worse leads"
    assert rows[-1]["kind"] == "same"


def test_the_runs_query_never_joins_two_aggregates_in_one_from():
    sql = ev.RUNS_SQL
    assert sql.count("LEFT JOIN LATERAL") == 2 and "FROM eval_results WHERE run_id = r.id" in sql
    assert "LEFT JOIN eval_results" not in sql, "a join of results AND verdict groups multiplies the counts"


def _src(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


def test_upload_takes_the_agent_key_only_and_reads_need_the_evals_reviewer():
    src = _src("api", "routers", "evals.py")
    up = src.split('async def upload_run', 1)[1].split('\n\n\n', 1)[0]
    assert 'apikey.ok(x_agent_key, None, os.environ.get(KEY_ENV, ""))' in up and 'KEY_ENV = "AGENT_RECORD_KEY"' in src
    assert "Config.fastapi" not in src, "never the machine key"
    reader = src.split('async def _reader', 1)[1].split('\n\n\n', 1)[0]
    assert 'gate(request, "person")' in reader and 'person.may("reviewer", UNIT)' in reader and '"api_key" in request.query_params' in reader
    for fn in ("list_runs", "compare_runs", "get_run"):
        body = src.split(f"async def {fn}", 1)[1].split("\n\n\n", 1)[0]
        assert "await _reader(request)" in body, f"{fn} is not gated"
    assert 'prefix="/review/evals"' in src, "never under the edge-cached /oce/"
    assert "an empty success" in up or "no results is not a run" in up


def test_the_evals_unit_belongs_to_improve_databook_ai():
    """Owner, 2026-11-24 (docs/WORKSPACE-REGROUP-PLAN.md §1): the eval runs moved from Databook
    Ops to Improve Databook AI, so that project's Managers decide them."""
    data = json.loads(_src("api", "seed", "workspace_projects.json"))
    projects = data["projects"] if isinstance(data, dict) else data
    owner = [p["slug"] for p in projects for t in p["tasks"] if "evals" in t.get("governs", [])]
    assert owner == ["databook-ai"]


def test_the_app_pages_are_declared_before_the_queue_wildcard_and_linked_for_reviewers_only():
    web = _src("app", "routes", "web.php")
    assert web.index("'/review/evals'") < web.index("'/review/{queue}'")
    assert web.index("'/review/evals/compare'") < web.index("'/review/{queue}'")
    nav = _src("app", "app", "Custom", "WorkspaceNav.php")
    line = [l for l in nav.splitlines() if "self::link('evals'" in l][0]
    guard = nav[:nav.index(line)].rsplit("\n", 2)[-2]
    assert "WorkspaceProjects::reviews" in guard and "'evals'" in guard


def test_the_uploader_reads_a_results_file_into_one_run(tmp_path):
    up = _load("upload_eval_real", os.path.join(ROOT, "agent", "upload_eval.py"))
    p = tmp_path / "2026-10-09-p3-control-ds-rows-chat-gemini-3.8-flash-judge-gemini-3.5-flash.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in [
        {"id": "A01", "category": "Masters", "agent_model": "gemini-3.8-flash", "judge_model": "gemini-3.5-flash",
         "scope": "ds", "via": "in-process", "verdict": "correct", "reason": "ok", "answer": "x" * 9000, "tools": ["t"],
         "cost_usd": 0.01, "turn": 1, "route": {"area": "procurement"}},
        {"id": "G03", "category": "Agencies", "agent_model": "gemini-3.8-flash", "judge_model": "gemini-3.5-flash",
         "verdict": "error", "reason": "live reference unavailable"},
    ]) + "\n")
    body = up.run_from_file(str(p), {"A01": "Which vendor…?"}, "abc123")
    assert body["run_key"] == p.name[:-6] and body["run_on"] == "2026-10-09"
    assert body["label"] == "p3-control-ds-rows-chat" and body["scope"] == "ds"
    assert [r["id"] for r in body["results"]] == ["A01", "G03"]
    assert len(body["results"][0]["answer"]) == up.ANSWER_CHARS and body["results"][0]["question"] == "Which vendor…?"
    assert body["results"][1]["question"] is None and body["results"][1]["verdict"] == "error"


def test_the_run_date_is_bound_as_a_date_never_a_string():
    # asyncpg refuses a str for a date parameter: every upload 500'd on the first deploy.
    import datetime
    import pytest
    from fastapi import HTTPException
    src = _src("api", "routers", "evals.py")
    assert "run_date(body.run_on)" in src and "body.run_on, body.agent_model" not in src
    ns = {"datetime": datetime, "HTTPException": HTTPException, "Optional": __import__("typing").Optional}
    fn = src.split("def run_date", 1)[1].split("\n\n\n", 1)[0]
    exec("def run_date" + fn, ns)
    assert ns["run_date"]("2026-10-09") == datetime.date(2026, 10, 9)
    assert ns["run_date"](None) is None and ns["run_date"]("") is None
    with pytest.raises(HTTPException):
        ns["run_date"]("10/09/2026")
