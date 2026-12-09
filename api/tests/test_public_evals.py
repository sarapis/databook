"""The PUBLIC Ask Databook evals (docs/PROJECT-SITE-DATABOOK-MAINTENANCE.md P2; owner
M2, M6-M8): modules/evalpublic, routers/evals_public.py, the PublicEvals pages.

A public page that reads the eval tables must never reach a real reader's question, a
reviewer's name or note, or who ran a run. So: the payload's fields are pinned here, the
SQL may name only `eval_*` tables, and a verdict a person overrode says "after review"."""
import datetime
import importlib.util
import json
import os
import re
import sys

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
ROOT = os.path.dirname(API)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# evalpublic imports evalruns and evalreview by their bare names (the api's sys.path).
sys.modules["evalruns"] = _load("evalruns", os.path.join(API, "modules", "evalruns.py"))
sys.modules["evalreview"] = _load("evalreview", os.path.join(API, "modules", "evalreview.py"))
ep = _load("evalpublic_real", os.path.join(API, "modules", "evalpublic.py"))


def _src(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


# ── What may be public ───────────────────────────────────────────────────────

def test_the_payload_fields_are_pinned():
    assert ep.RUN_FIELDS == ("id", "label", "run_on", "agent_model", "judge_model", "scope", "router", "git_sha",
                             "questions", "summary", "by_category", "reviewed")
    assert ep.QUESTION_FIELDS == ("id", "category", "question", "expected_answer", "grading",
                                  "wrong_answer_to_catch", "volatile", "live_reference", "follow_up_of",
                                  "source_url", "verdicts", "changes")
    assert ep.RESULT_FIELDS == ("run_id", "verdict", "group", "judge_verdict", "after_review", "reason", "answer",
                                "tools", "live_output", "elapsed_s")
    never = {"ran_by", "via", "decided_by", "decision", "decision_note", "proposed_by", "check_reason",
             "email", "ticket", "conversation_id", "run_key", "cost_usd"}
    for fields in (ep.RUN_FIELDS, ep.QUESTION_FIELDS, ep.RESULT_FIELDS):
        assert not never & set(fields)


def test_the_sql_reads_only_eval_tables_and_only_public_runs():
    assert len(ep.SQL) == 4
    for sql in ep.SQL:
        tables = re.findall(r"\b(?:FROM|JOIN)\s+([a-z_][a-z0-9_.]*)", sql, re.I)
        assert tables and all(t.startswith("eval_") for t in tables), tables
        # A reviewer's identity or note, or who ran a run, is never selected.
        for col in ("decided_by", "decision_note", "proposed_by", "ran_by", "via", "c.reason", "p.reason"):
            assert col not in sql, (col, sql)
    for sql in (ep.PUBLIC_RUNS_SQL, ep.PUBLIC_RESULTS_SQL, ep.PUBLIC_ANSWERS_SQL):
        assert "r.public" in sql, "a run reaches the public pages only when marked public (M6)"
    assert "status = 'in_main'" in ep.PUBLIC_CHANGES_SQL, "an open or rejected proposal is never public"


def test_the_router_and_the_pages_read_through_those_fields_only():
    src = _src("api", "routers", "evals_public.py")
    assert 'prefix="/oce/evals"' in src
    assert "gate(" not in src and "_reader(" not in src, "public: no credential"
    for name in ("RUN_FIELDS", "QUESTION_FIELDS", "RESULT_FIELDS"):
        assert f"for k in ep.{name}" in src
    assert "conn.fetch(\"" not in src and "conn.fetch('" not in src, "every query is evalpublic's"
    main = _src("api", "main.py")
    assert "app.include_router(evals_public_router)" in main


# ── Verdicts after review (M8), the router, per section ──────────────────────

def test_a_persons_override_reads_after_review():
    assert ep.public_verdict("wrong", "judge_wrong") == ("correct", True)
    assert ep.public_verdict("correct", "judge_wrong") == ("wrong", True)
    assert ep.public_verdict("wrong", "judge_right") == ("wrong", False)
    assert ep.public_verdict("partial", "tool_wrong") == ("partial", False)
    assert ep.public_verdict("error", None) == ("error", False)
    assert [ep.group(v) for v in ("correct", "declined_correctly", "partial", "declined_wrongly", "error")] == \
        ["right", "right", "failed", "failed", "not judged"]


def test_the_router_is_measured_from_the_runs_answers():
    assert ep.router_state([None, None]) == "off"
    assert ep.router_state(['{"area": "ds", "shadow": true}', None]) == "shadow"     # runs 8-14
    assert ep.router_state([{"area": "procurement", "shadow": False}]) == "on"       # runs 25-26
    assert ep.router_state([]) == "off"


def _run(i, on, scope="procurement"):
    return {"id": i, "label": "weekly-chat", "run_on": datetime.date(2026, 10, on), "agent_model": "m",
            "judge_model": "j", "scope": scope, "git_sha": "abc"}


def _res(run_id, qid, verdict, turn=1, cat="Masters", decision=None, route=None):
    return {"run_id": run_id, "qid": qid, "turn": turn, "category": cat, "verdict": verdict,
            "route": route, "decision": decision}


def test_a_runs_figures_are_after_review_on_the_last_turn_and_per_section():
    runs = [_run(26, 12), _run(25, 11)]
    results = [
        _res(25, "A01", "correct"),
        _res(26, "A01", "wrong", decision="judge_wrong"),           # overridden: right, after review
        _res(26, "F01", "correct", turn=1, cat="Follow-up"),
        _res(26, "F01", "partial", turn=2, cat="Follow-up"),         # judged on its last turn
        _res(26, "G03", "error", cat="Agencies", route={"shadow": False}),
    ]
    out = ep.runs_payload(runs, results)
    assert [r["id"] for r in out] == [26, 25] and out[0]["run_on"] == "2026-10-12"
    latest = out[0]
    assert latest["questions"] == 3 and latest["reviewed"] == 1 and latest["router"] == "on"
    assert (latest["summary"]["right"], latest["summary"]["failed"], latest["summary"]["not_judged"]) == (1, 1, 1)
    assert latest["by_category"]["Follow-up"]["failed"] == 1 and latest["by_category"]["Masters"]["right"] == 1
    assert out[1]["router"] == "off"
    assert set(latest) == set(ep.RUN_FIELDS)


def test_a_question_carries_its_public_verdicts_and_only_when_its_changes_were():
    runs = ep.runs_payload([_run(26, 12)], [_res(26, "A01", "wrong", decision="judge_wrong")])
    rows = [{"id": "A01", "category": "Masters", "question": "Q?", "expected_answer": "1,011", "grading": "number",
             "wrong_answer_to_catch": "", "volatile": "yes", "live_reference": "get_x {}", "follow_up_of": "",
             "source_url": "https://databook.nyc/x"},
            {"id": "B01", "question": "never asked"}, {"id": ""}]
    changes = [{"qid": "A01", "is_new": False, "fields": json.dumps({"expected_answer": "1,012", "grading": "x"}),
                "decided_at": datetime.datetime(2026, 10, 10, 15, 0)}]
    out = ep.questions_payload(rows, runs, [_res(26, "A01", "wrong", decision="judge_wrong"),
                                            _res(99, "A01", "correct")], changes)
    assert [q["id"] for q in out] == ["A01", "B01"]
    a = out[0]
    assert a["verdicts"] == {26: {"verdict": "correct", "group": "right", "after_review": True}}, \
        "a run not in the public list never shows"
    assert a["changes"] == [{"on": "2026-10-10", "new": False, "columns": ["expected_answer", "grading"]}]
    assert a["wrong_answer_to_catch"] is None and out[1]["verdicts"] == {} and out[1]["changes"] == []
    assert set(a) == set(ep.QUESTION_FIELDS)


def test_a_questions_answers_newest_run_first_with_the_live_figure():
    rows = [
        {"run_id": 26, "turn": 1, "verdict": "correct", "reason": "first turn", "answer": "a1", "tools": None,
         "live_output": None, "elapsed_s": 1.0, "decision": None},
        {"run_id": 26, "turn": 2, "verdict": "wrong", "reason": "r", "answer": "a2", "tools": '["get_x"]',
         "live_output": "x" * 5000, "elapsed_s": 2.0, "decision": "judge_wrong"},
        {"run_id": 25, "turn": 1, "verdict": "partial", "reason": "r", "answer": "b", "tools": None,
         "live_output": "", "elapsed_s": 3.0, "decision": None},
    ]
    out = ep.answers_payload(rows)
    assert [a["run_id"] for a in out] == [26, 25]
    assert out[0]["answer"] == "a2" and out[0]["verdict"] == "correct" and out[0]["judge_verdict"] == "wrong"
    assert out[0]["after_review"] and out[0]["tools"] == ["get_x"] and len(out[0]["live_output"]) == ep.LIVE_CHARS
    assert out[1]["live_output"] is None and out[1]["group"] == "failed"
    assert set(out[0]) == set(ep.RESULT_FIELDS)


# ── Which runs are public (M6) ───────────────────────────────────────────────

def test_the_weekly_upload_is_public_and_a_reupload_never_unmarks_a_run():
    assert ep.PUBLIC_LABELS == frozenset({"weekly-chat"})
    assert "ALTER TABLE eval_runs ADD COLUMN IF NOT EXISTS public boolean NOT NULL DEFAULT false" in \
        _src("api", "modules", "evalruns.py")
    src = _src("api", "routers", "evals.py")
    up = src.split("async def upload_run", 1)[1].split("\n\n\n", 1)[0]
    assert "body.label in ep.PUBLIC_LABELS" in up
    assert "public = eval_runs.public OR EXCLUDED.public" in up


def test_only_an_admin_marks_another_run_public():
    src = _src("api", "routers", "evals.py")
    fn = src.split("async def set_public", 1)[1].split("\n\n\n", 1)[0]
    assert 'await gate(request, "admin")' in fn and '"api_key" in request.query_params' in fn
    assert '@router.post("/runs/{run_id}/public"' in src


# ── The live figure is kept with each result (M7) ────────────────────────────

def test_each_result_keeps_the_live_figure_the_judge_was_shown(tmp_path):
    run_eval = _src("agent", "run_eval.py")
    assert run_eval.count("live_reference=v._live or None") + run_eval.count('"live_reference": v._live or None') == 2, \
        "both the chat run (the weekly) and the direct run record it"
    assert "_live: str = PrivateAttr" in run_eval, "never part of the judge's output schema"
    up = _load("upload_eval_live", os.path.join(ROOT, "agent", "upload_eval.py"))
    p = tmp_path / "2026-10-19-weekly-chat-deepseek_deepseek-v4-flash-judge-gemini-3.5-flash.jsonl"
    p.write_text(json.dumps({"id": "Q01", "agent_model": "deepseek/deepseek-v4-flash", "judge_model": "gemini-3.5-flash",
                             "verdict": "correct", "reason": "ok", "live_reference": "y" * 4000}) + "\n")
    body = up.run_from_file(str(p), {}, "abc")
    assert body["label"] == "weekly-chat"
    assert len(body["results"][0]["live_reference"]) == up.LIVE_CHARS == ep.LIVE_CHARS
    assert "live_reference: Optional[str] = Field(None, max_length=ep.LIVE_CHARS)" in _src("api", "routers", "evals.py")


# ── The pages ────────────────────────────────────────────────────────────────

def _group(web):
    i = web.index("Route::middleware('site-artifact:ops')->group(function () {")
    return web[i:web.index("\n});", i)]


def test_the_pages_are_declared_before_the_site_catch_all():
    web = _src("app", "routes", "web.php")
    body = _group(web)
    # The Ops site's Home and its public evals' pages, at /sites/ops (owner, 2026-10-30: Ops is its
    # own project again), declared before /sites/{project} and its `{doc}` catch-all.
    assert web.index(body) < web.index("Route::get('/sites/{project}', "), "the site's own routes would take them"
    segs = {p.strip("/").split("/")[0] for p in re.findall(r"Route::get\('/sites/ops(/[^'{]*)?'", body)}
    # Data health (owner, 2026-11-04) is the site's one members-only page
    # and the Styleguide (owner, 2026-11-09) moved here from About; Ask Databook feedback's summary
    # (owner, 2026-11-23; docs/ASK-FEEDBACK-PLAN.md F5)
    # Evals, Test questions and Ask feedback moved to Improve Databook AI's site (owner, 2026-11-25;
    # docs/WORKSPACE-REGROUP-PLAN.md Q1): the Ops group no longer holds them...
    assert segs == {"", "mcp-tools", "chat-sections", "data-health", "styleguide"}, segs
    # ...the AI site's group does, before the catch-all too, and every old Ops address 301s there
    i = web.index("Route::middleware('site-artifact:databook-ai')->group(function () {")
    ai = web[i:web.index("});", i)]
    assert web.index(ai) < web.index("Route::get('/sites/{project}', ")
    ai_segs = {p.strip("/").split("/")[0] for p in re.findall(r"Route::get\('/sites/databook-ai(/[^'{]*)?'", ai)}
    assert ai_segs == {"evals", "test-questions", "ask-feedback"}, ai_segs
    for old in ("'/sites/ops/evals'", "'/sites/ops/ask-feedback'", "'/sites/ops/test-questions/{qid?}'"):
        i = web.index("Route::get(" + old)
        assert "redirect(\\App\\Custom\\AiSiteMoves::to(" in web[i:web.index(";", i)] and ", 301)" in web[i:web.index(";", i)], old
    # No nginx rate cap on these pages (owner, 2026-10-13): one cached read each.


def test_the_views_name_no_reviewer_and_start_with_their_layout():
    views = os.path.join(ROOT, "app", "resources", "views", "maintenance")
    names = ("evals.blade.php", "test-questions.blade.php", "test-question.blade.php")
    for n in names:
        src = open(os.path.join(views, n), encoding="utf-8").read()
        assert src.startswith("@extends('layout')"), n
        for word in ("decided_by", "ran_by", "decision_note", "proposed_by"):
            assert word not in src, (n, word)
        assert "@include('sub.analysis-tag'" in src, "the answers and verdicts are model output"
    ctl = _src("app", "app", "Http", "Controllers", "PublicEvals.php")
    assert "Cache::remember" not in ctl, "a remembered false would blank the page for the TTL"
    assert "'correct'" not in ctl, "right / failed / not judged is the api's (evalpublic.group)"
    # The answers are model output rendered as Markdown: raw HTML escaped, unsafe links dropped.
    assert "Str::markdown((string) $a['answer'], ['html_input' => 'escape', 'allow_unsafe_links' => false])" in ctl
    view = open(os.path.join(views, "test-question.blade.php"), encoding="utf-8").read()
    assert view.count("{!!") == 1 and "{!! $a['answer_html'] !!}" in view, "nothing else unescaped"


# ── The site's Home tiles (P2, second PR) ────────────────────────────────────

def test_home_is_the_tiles_only_when_the_live_site_names_it_and_the_platforms_home_otherwise():
    web = _src("app", "routes", "web.php")
    body = _group(web)
    assert "Route::get('/sites/ops', [\\App\\Http\\Controllers\\PublicEvals::class, 'home'])->name('maintenance.home')" in body
    ctl = _src("app", "app", "Http", "Controllers", "PublicEvals.php")
    fn = ctl.split("public function home(", 1)[1].split("\n\t}\n", 1)[0]
    # No live site, or one whose `project.home` is not this route (`maintenance.home`; `about`
    # while Ops ran About, 10-29 to 10-30): the platform's own project Home. Never About's page.
    assert "SiteArtifact::live(self::PROJECT)" in fn
    assert "['maintenance.home', 'about']" in fn and "app(ProjectSite::class)->home(self::PROJECT)" in fn
    assert "about.project" not in fn
    assert "'/oce/evals/public'" in fn and "self::change($latest, $previous)" in fn
    view = open(os.path.join(ROOT, "app", "resources", "views", "maintenance", "home.blade.php"), encoding="utf-8").read()
    assert view.startswith("@extends('layout')")
    for word in ("decided_by", "ran_by", "decision_note", "proposed_by"):
        assert word not in view
    for target in ("route('maintenance.evals')", "route('maintenance.test-questions')", "#missed"):
        assert target in view, f"each tile links the artifact that shows its figure: {target}"


def test_the_public_runs_say_how_many_test_questions_there_are():
    src = _src("api", "routers", "evals_public.py")
    fn = src.split("async def public_runs", 1)[1].split("\n\n\n", 1)[0]
    assert '"test_questions": sum(1 for q in er.parse(test_set_text()) if q.get("id"))' in fn


def test_the_change_since_the_previous_run_compares_one_scope_and_is_computed_once():
    ctl = _src("app", "app", "Http", "Controllers", "PublicEvals.php")
    assert ctl.count("private static function change(") == 1 and ctl.count("private static function latestAndPrevious(") == 1
    assert "($r['scope'] ?? null) === ($latest['scope'] ?? null)" in ctl
    for n in ("evals.blade.php", "home.blade.php"):
        v = open(os.path.join(ROOT, "app", "resources", "views", "maintenance", n), encoding="utf-8").read()
        assert "right_share'] -" not in v, f"{n} recomputes the change"
