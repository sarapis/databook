"""Ask Databook eval runs, kept where the Databook Maintenance project can read them
(owner, 2026-10-09; Workspace › Databook Maintenance › Ask Databook evals).

Until now a run's results were a JSONL file on whoever ran agent/run_eval.py, and
telling DRIFT (a question wrong in both of two runs: the data or the expectation
moved) from a REGRESSION (right before, wrong now) took a hand-run control and a
person reading both files (P3, 2026-10-09). agent/upload_eval.py sends a run here;
the Workspace pages read it. Nothing here runs a model or spends credit.

One owner for what a verdict COUNTS as, so every page and the release check agree:
- right: `correct`, `declined_correctly`;
- failed: `wrong`, `partial`, `declined_wrongly`;
- not judged: anything else (`error`, a live reference that did not load).
"""
from __future__ import annotations

RIGHT = frozenset({"correct", "declined_correctly"})
FAILED = frozenset({"wrong", "partial", "declined_wrongly"})

DDL = """
CREATE TABLE IF NOT EXISTS eval_runs (
    id           bigserial PRIMARY KEY,
    run_key      text UNIQUE NOT NULL,          -- the results file's stem: one upload per run, re-uploads replace it
    label        text NOT NULL,
    run_on       date,
    agent_model  text,
    judge_model  text,
    scope        text,
    via          text,
    git_sha      text,
    uploaded_at  timestamptz DEFAULT now()
);
CREATE TABLE IF NOT EXISTS eval_results (
    run_id       bigint NOT NULL REFERENCES eval_runs(id) ON DELETE CASCADE,
    qid          text NOT NULL,
    turn         int NOT NULL DEFAULT 1,
    category     text,
    question     text,
    verdict      text NOT NULL,
    reason       text,
    answer       text,
    tools        jsonb,
    route        jsonb,
    removed      jsonb,
    cost_usd     double precision,
    elapsed_s    double precision,
    PRIMARY KEY (run_id, qid, turn)
);
-- Public on the Databook Maintenance site (modules/evalpublic, M6): the weekly runs and
-- the model comparisons. Everything else stays in the Workspace.
ALTER TABLE eval_runs ADD COLUMN IF NOT EXISTS public boolean NOT NULL DEFAULT false;
-- The same-run live figure the judge was shown (agent/live_reference), for M7.
ALTER TABLE eval_results ADD COLUMN IF NOT EXISTS live_reference text;
"""

# A run's figures, computed in SQL from its results (never stored twice).
RUNS_SQL = """
    SELECT r.id, r.run_key, r.label, r.run_on, r.agent_model, r.judge_model, r.scope, r.via,
           r.git_sha, r.uploaded_at, r.public, s.questions, s.cost_usd, s.unpriced,
           coalesce(v.verdicts, '{}'::jsonb) AS verdicts
      FROM eval_runs r
      -- two separate aggregates: one join of both would multiply the rows
      LEFT JOIN LATERAL (
            SELECT count(*) AS questions, coalesce(sum(cost_usd), 0) AS cost_usd,
                   count(*) FILTER (WHERE cost_usd IS NULL) AS unpriced
              FROM eval_results WHERE run_id = r.id
      ) s ON true
      LEFT JOIN LATERAL (
            SELECT jsonb_object_agg(verdict, n) AS verdicts
              FROM (SELECT verdict, count(*) AS n FROM eval_results WHERE run_id = r.id GROUP BY verdict) g
      ) v ON true
     ORDER BY r.run_on DESC NULLS LAST, r.uploaded_at DESC, r.id DESC
"""

MAX_RESULTS = 2000
MAX_ANSWER_CHARS = 20_000


def summary(verdicts: dict) -> dict:
    """{verdict: count} -> what the pages state: right, failed, not judged, and the
    right share over the JUDGED questions (a not-judged one is no evidence either way)."""
    right = sum(n for v, n in verdicts.items() if v in RIGHT)
    failed = sum(n for v, n in verdicts.items() if v in FAILED)
    unjudged = sum(n for v, n in verdicts.items() if v not in RIGHT and v not in FAILED)
    judged = right + failed
    return {"right": right, "failed": failed, "wrong": verdicts.get("wrong", 0), "not_judged": unjudged,
            "right_share": (right / judged) if judged else None}


def kind(a: str | None, b: str | None) -> str:
    """How one question moved from run A to run B."""
    if a is None or b is None:
        return "only in one run"
    if a not in RIGHT | FAILED or b not in RIGHT | FAILED:
        return "not judged"
    if a in RIGHT and b in RIGHT:
        return "same" if a == b else "changed, still right"
    if a in RIGHT:
        return "regression"
    if b in RIGHT:
        return "fixed"
    return "drift"


# What a reader looks at first: what got worse, then what persists, then the rest.
ORDER = ["regression", "drift", "not judged", "fixed", "only in one run", "changed, still right", "same"]


def compare(a: dict, b: dict) -> list:
    """`a`, `b`: {qid: result dict with at least `verdict`} for two runs. Every
    question in either run, with its kind; questions right and identical in both
    are kept (kind `same`) so a page can count them, and sort last."""
    out = []
    for qid in sorted(set(a) | set(b)):
        ra, rb = a.get(qid), b.get(qid)
        out.append({
            "qid": qid,
            "question": (rb or ra or {}).get("question"),
            "category": (rb or ra or {}).get("category"),
            "a": ra.get("verdict") if ra else None, "a_reason": ra.get("reason") if ra else None,
            "b": rb.get("verdict") if rb else None, "b_reason": rb.get("reason") if rb else None,
            "kind": kind(ra.get("verdict") if ra else None, rb.get("verdict") if rb else None),
        })
    out.sort(key=lambda r: (ORDER.index(r["kind"]), r["qid"]))
    return out
