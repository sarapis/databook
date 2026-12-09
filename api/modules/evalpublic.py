"""The PUBLIC evals (Databook Maintenance site, docs/PROJECT-SITE-DATABOOK-MAINTENANCE.md
P2; owner decisions M2, M6, M7, M8, 2026-10-12). Pure rules and the SQL; the router
(routers/evals_public.py) owns the connection.

What may be public, and why:
- the runs an admin or the weekly uploader marked `eval_runs.public` (M6): the Monday
  `weekly-chat` runs and the model comparisons. Smoke tests and re-asks stay in the Workspace;
- each test question's verdict in those runs AFTER REVIEW (M8): a person's `judge_wrong`
  overrides the judge, and the page says "after review", never who or why;
- the chat's answer to a test question and the judge's reason: model output, not anyone's
  question (M2);
- the same-run live figure beside a moving expected answer (M7).

What never is: `ran_by`, `via`, reviewers (`decided_by`) and their notes, open proposals,
anyone's ticket or conversation. The SQL below names ONLY `eval_*` tables (a test scans
it), and `RUN_FIELDS` / `QUESTION_FIELDS` / `RESULT_FIELDS` are the whole payload (a test
pins them): a field reaches a public page only by being added here, on purpose.
"""
from __future__ import annotations

import json

try:
    import evalruns as ev
    import evalreview as er
except ImportError:                                     # pragma: no cover
    from modules import evalruns as ev
    from modules import evalreview as er

# M6: the labels the uploader marks public on its own. Anything else (a model
# comparison) is marked by an admin, and a re-upload never un-marks a run.
PUBLIC_LABELS = frozenset({"weekly-chat"})

RUN_FIELDS = ("id", "label", "run_on", "agent_model", "judge_model", "scope", "router", "git_sha",
              "questions", "summary", "by_category", "reviewed")
QUESTION_FIELDS = ("id", "category", "question", "expected_answer", "grading", "wrong_answer_to_catch",
                   "volatile", "live_reference", "follow_up_of", "source_url", "verdicts", "changes")
RESULT_FIELDS = ("run_id", "verdict", "group", "judge_verdict", "after_review", "reason", "answer", "tools",
                 "live_output", "elapsed_s")
# The test-set columns a reader sees; `source_url` is a Databook link, kept too.
TEST_SET_COLUMNS = ("category", "question", "expected_answer", "grading", "wrong_answer_to_catch",
                    "volatile", "live_reference", "follow_up_of", "source_url")

LIVE_CHARS = 3000      # what the judge was shown (agent/live_reference.BUDGET)

PUBLIC_RUNS_SQL = """
    SELECT r.id, r.label, r.run_on, r.agent_model, r.judge_model, r.scope, r.git_sha
      FROM eval_runs r
     WHERE r.public
     ORDER BY r.run_on DESC NULLS LAST, r.uploaded_at DESC, r.id DESC
"""

# One row per (run, question, turn); the caller keeps a question's LAST turn (a follow-up
# is judged on its second). `route` only to say whether the router chose the tools.
PUBLIC_RESULTS_SQL = """
    SELECT e.run_id, e.qid, e.turn, e.category, e.verdict, e.route, c.decision
      FROM eval_results e
      JOIN eval_runs r ON r.id = e.run_id AND r.public
      LEFT JOIN eval_judge_checks c ON c.run_id = e.run_id AND c.qid = e.qid
     ORDER BY e.run_id, e.qid, e.turn
"""

PUBLIC_ANSWERS_SQL = """
    SELECT e.run_id, e.turn, e.verdict, e.reason, e.answer, e.tools, e.live_reference AS live_output,
           e.elapsed_s, c.decision
      FROM eval_results e
      JOIN eval_runs r ON r.id = e.run_id AND r.public
      LEFT JOIN eval_judge_checks c ON c.run_id = e.run_id AND c.qid = e.qid
     WHERE e.qid = $1
     ORDER BY r.run_on DESC NULLS LAST, r.uploaded_at DESC, r.id DESC, e.turn
"""

# A merged change to a question: when, and which columns. Never the proposal's text,
# who proposed or approved it, or a note (M8).
PUBLIC_CHANGES_SQL = """
    SELECT p.qid, p.is_new, p.fields, p.decided_at
      FROM eval_proposals p
     WHERE p.status = 'in_main'
     ORDER BY p.decided_at
"""

SQL = (PUBLIC_RUNS_SQL, PUBLIC_RESULTS_SQL, PUBLIC_ANSWERS_SQL, PUBLIC_CHANGES_SQL)


def _json(v):
    """asyncpg returns jsonb as text."""
    return json.loads(v) if isinstance(v, str) else v


def router_state(routes) -> str:
    """Whether the router chose the tools in a run, from what each answer recorded:
    'on' (it decided), 'shadow' (it ran, the chat ignored it), 'off' (it never ran).
    Measured from the run, never from a label (runs 8-14 recorded shadow routes)."""
    live = shadow = False
    for r in map(_json, routes):
        if isinstance(r, dict):
            if r.get("shadow"):
                shadow = True
            else:
                live = True
    return "on" if live else "shadow" if shadow else "off"


def public_verdict(verdict: str, decision: str | None) -> tuple:
    """(verdict after review, whether a person overrode the judge). M8: the page says
    'after review'; who and why stay in the Workspace."""
    after = er.reviewed_verdict(verdict, decision)
    return after, after != verdict


def group(verdict: str) -> str:
    """'right', 'failed' or 'not judged': evalruns' rule, stated in the payload so no page
    re-derives it."""
    return "right" if verdict in ev.RIGHT else "failed" if verdict in ev.FAILED else "not judged"


def last_turns(rows) -> dict:
    """{(run_id, qid): the row of its last turn}, from rows ordered by turn."""
    out = {}
    for r in rows:
        out[(r["run_id"], r["qid"])] = r
    return out


def _counts(verdicts) -> dict:
    tally = {}
    for v in verdicts:
        tally[v] = tally.get(v, 0) + 1
    return ev.summary(tally)


def runs_payload(runs, results) -> list:
    """Each public run with its figures after review, overall and per section (the test
    set's category), newest first. `results`: PUBLIC_RESULTS_SQL rows."""
    last = last_turns(results)
    per_run = {}
    routes = {}
    for r in results:
        routes.setdefault(r["run_id"], []).append(r["route"])
    for (run_id, _qid), r in last.items():
        after, overridden = public_verdict(r["verdict"], r["decision"])
        d = per_run.setdefault(run_id, {"all": [], "cats": {}, "reviewed": 0})
        d["all"].append(after)
        d["cats"].setdefault(r["category"] or "Uncategorised", []).append(after)
        d["reviewed"] += overridden
    out = []
    for run in runs:
        d = per_run.get(run["id"], {"all": [], "cats": {}, "reviewed": 0})
        out.append({
            "id": run["id"], "label": run["label"],
            "run_on": str(run["run_on"]) if run["run_on"] is not None else None,
            "agent_model": run["agent_model"], "judge_model": run["judge_model"], "scope": run["scope"],
            "router": router_state(routes.get(run["id"], [])), "git_sha": run["git_sha"],
            "questions": len(d["all"]), "summary": _counts(d["all"]),
            "by_category": {c: _counts(v) for c, v in sorted(d["cats"].items())},
            "reviewed": d["reviewed"],
        })
    return out


def _changed_columns(fields) -> list:
    return sorted(k for k in (fields or {}) if k in er.EDITABLE)


def questions_payload(test_rows, runs, results, changes) -> list:
    """Every test question as the test set holds it, with its verdict after review in each
    public run ({run_id: {verdict, group, after_review}}) and its merged changes."""
    last = last_turns(results)
    by_q = {}
    for (run_id, qid), r in last.items():
        after, overridden = public_verdict(r["verdict"], r["decision"])
        by_q.setdefault(qid, {})[run_id] = {"verdict": after, "group": group(after), "after_review": overridden}
    ch = {}
    for c in changes:
        ch.setdefault(c["qid"], []).append({
            "on": c["decided_at"].date().isoformat() if c.get("decided_at") is not None else None,
            "new": bool(c["is_new"]), "columns": _changed_columns(_json(c["fields"]))})
    run_ids = [r["id"] for r in runs]
    out = []
    for q in test_rows:
        qid = q.get("id")
        if not qid or er.is_retired(q):     # a retired question is history, not the current set
            continue
        row = {"id": qid}
        row.update({k: q.get(k) or None for k in TEST_SET_COLUMNS})
        row["verdicts"] = {rid: by_q[qid][rid] for rid in run_ids if rid in by_q.get(qid, {})}
        row["changes"] = ch.get(qid, [])
        out.append(row)
    return out


def answers_payload(rows) -> list:
    """One question's answer in each public run (its last turn), newest run first:
    PUBLIC_ANSWERS_SQL rows."""
    last = {}
    for r in rows:
        last[r["run_id"]] = r
    out = []
    for run_id, r in last.items():
        after, overridden = public_verdict(r["verdict"], r["decision"])
        tools = _json(r["tools"])
        out.append({
            "run_id": run_id, "verdict": after, "group": group(after), "judge_verdict": r["verdict"],
            "after_review": overridden,
            "reason": r["reason"], "answer": r["answer"],
            "tools": tools if isinstance(tools, list) else None,
            "live_output": (r["live_output"] or "")[:LIVE_CHARS] or None,
            "elapsed_s": r["elapsed_s"],
        })
    return out
