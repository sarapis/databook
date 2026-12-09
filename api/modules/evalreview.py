"""Ask Databook evals, phases 2 and 3 (mockup approved 2026-10-09: Check the judge, Test
questions). Pure rules here; routers/evals.py owns the connections and the gate.

CHECK THE JUDGE. The judge is a model too, so a person checks it: every answer it FAILED,
plus a fixed one in ten it passed (a judge that is too lenient is a defect too), one in two
for a run among the first NEW_MODEL_RUNS with its chat and judge models (owner, ops Q33,
2026-11-17: a new model is when a judge's leniency is least known). Each item
gets one of four decisions, all recorded on THAT run only:
- judge_right     the failure stands;
- judge_wrong     the answer is right: the verdict is overridden for this run;
- question_wrong  the expected answer or grading is mistaken: opens a PROPOSAL (below);
- tool_wrong      a tool printed a wrong or misleading figure: recorded with the answer and
                  its tool outputs, and listed until someone fixes the tool.
Never a change to the test set by itself: that is a proposal's job.

TEST QUESTIONS. The test set (api/seed/eval_test_set.csv) is the record. A change is a
PROPOSAL, and **no one approves their own**: a change written after seeing results is how
a grading quietly bends to fit an answer (B16, B29 and the M/WBE rule in #723 were all
changed after the run that failed them, and only their author checked). When the run that
prompted it names who ran it (`eval_runs.ran_by`), that person may not approve either.
Approved changes reach the CSV through the daily seed PR (scripts/review-seed-pr.py), like
org-matching decisions; `apply` is the one code path that writes them.

THE OWNER'S WORD IN CHAT (owner, 2026-12-05, choosing it over a one-click sign-off: "I want
to be easier to control via Claude"). Claude files a proposal with the agent key under its
own name (AGENT_ACTOR), and may approve it only on the owner's word given in chat, which the
approval quotes verbatim (OWNER_WORD_ACTOR, `owner_word_note`). That is the one approval
without a signed-in second person, and it always says so on the record: no one reads it as a
second reviewer's. A person still never approves their own proposal (`approve_error`).
"""
from __future__ import annotations

import csv
import hashlib
import io
import re

try:
    import evalruns as ev
except ImportError:                                     # pragma: no cover
    from modules import evalruns as ev

SEED_PATH = "api/seed/eval_test_set.csv"

DECISIONS = ("judge_right", "judge_wrong", "question_wrong", "tool_wrong")
REASON_REQUIRED = frozenset({"judge_wrong", "question_wrong", "tool_wrong"})

# The columns a proposal may change. `id` is the key and never changes.
COLUMNS = ("id", "category", "question", "expected_answer", "grading", "source_url",
           "wrong_answer_to_catch", "volatile", "live_reference", "follow_up_of", "retired")
EDITABLE = COLUMNS[1:]
# RETIRING a question (owner, 2026-12-02: an even set across every section,
# docs/eval/EVAL-REBALANCE-2026-12-02.md) is a proposal like any other change: `retired` = "yes".
# The row stays in the file as history; the runners and the public pages skip it, and a
# proposal setting "" brings it back. Rows written before the column read as not retired.
RETIRED = "yes"


def is_retired(row: dict) -> bool:
    return ((row or {}).get("retired") or "").strip().lower() == RETIRED


def live(rows) -> list:
    """The questions the eval asks: every row not retired."""
    return [r for r in rows if not is_retired(r)]
NEW_ID = re.compile(r"^[A-Z][0-9]{2,3}$")
MAX_FIELD = 4000

# open -> approved -> in_main (main's CSV holds it); open -> withdrawn | rejected.
OPEN, APPROVED, IN_MAIN, WITHDRAWN, REJECTED = "open", "approved", "in_main", "withdrawn", "rejected"

DDL = """
ALTER TABLE eval_runs ADD COLUMN IF NOT EXISTS ran_by text;
ALTER TABLE eval_results ADD COLUMN IF NOT EXISTS graded_as jsonb;
CREATE TABLE IF NOT EXISTS eval_proposals (
    id            bigserial PRIMARY KEY,
    qid           text NOT NULL,
    is_new        boolean NOT NULL DEFAULT false,
    fields        jsonb NOT NULL,                 -- only the columns it changes
    base          jsonb,                          -- those columns as they stood when proposed
    reason        text NOT NULL,
    source_run_id bigint REFERENCES eval_runs(id) ON DELETE SET NULL,
    after_results boolean NOT NULL DEFAULT false,
    proposed_by   text NOT NULL,
    proposed_at   timestamptz NOT NULL DEFAULT now(),
    status        text NOT NULL DEFAULT 'open',
    decided_by    text,
    decided_at    timestamptz,
    decision_note text,
    seed_pr       int
);
CREATE INDEX IF NOT EXISTS eval_proposals_qid ON eval_proposals (qid);
CREATE TABLE IF NOT EXISTS eval_judge_checks (
    run_id       bigint NOT NULL REFERENCES eval_runs(id) ON DELETE CASCADE,
    qid          text NOT NULL,
    decision     text NOT NULL,
    reason       text,
    proposal_id  bigint REFERENCES eval_proposals(id) ON DELETE SET NULL,
    decided_by   text NOT NULL,
    decided_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, qid)
);
"""


# ── Check the judge ──────────────────────────────────────────────────────────

# A pass is re-checked 1 in PASS_EVERY; 1 in NEW_MODEL_EVERY while the run's pair of models
# (chat, judge) has fewer than NEW_MODEL_RUNS earlier runs (ops Q33, 2026-11-17).
PASS_EVERY = 10
NEW_MODEL_EVERY = 2
NEW_MODEL_RUNS = 4


def _order(run: dict) -> tuple:
    return (str(run.get("run_on") or ""), str(run.get("uploaded_at") or ""), int(run.get("id") or 0))


def pass_every(run: dict, runs: list[dict]) -> int:
    """How many passes per re-check for `run`: 1 in NEW_MODEL_EVERY while it is among the
    first NEW_MODEL_RUNS runs with its chat model AND judge model (in any scope), else 1 in
    PASS_EVERY. `runs` is every run (it may include `run` itself)."""
    pair = (run.get("agent_model"), run.get("judge_model"))
    earlier = sum(1 for r in runs if (r.get("agent_model"), r.get("judge_model")) == pair
                  and _order(r) < _order(run))
    return NEW_MODEL_EVERY if earlier < NEW_MODEL_RUNS else PASS_EVERY


def spot_checked(run_key: str, qid: str, every: int = PASS_EVERY) -> bool:
    """One in `every` of the answers the judge PASSED, fixed per run and question (a page
    reload, or a second reviewer, sees the same sample)."""
    return int(hashlib.sha256(f"{run_key}:{qid}".encode()).hexdigest(), 16) % every == 0


def in_queue(verdict: str, run_key: str, qid: str, every: int = PASS_EVERY) -> str | None:
    """Why a result is in the run's queue: 'failed', 'spot check', or None. A result
    the judge could not score (`error`) is not the judge's call, so it is not here.
    `every` is pass_every(run, runs)."""
    if verdict in ev.FAILED:
        return "failed"
    if verdict in ev.RIGHT and spot_checked(run_key, qid, every):
        return "spot check"
    return None


def check_error(decision: str, reason: str | None) -> str | None:
    if decision not in DECISIONS:
        return f"decision must be one of {', '.join(DECISIONS)}"
    if decision in REASON_REQUIRED and not (reason or "").strip():
        return "say why: this decision needs a reason"
    return None


def reviewed_verdict(verdict: str, decision: str | None) -> str:
    """The verdict after a person's check: 'judge wrong' turns a failure right (and a
    spot-checked pass wrong). Every other decision leaves the judge's verdict."""
    if decision != "judge_wrong":
        return verdict
    return "correct" if verdict in ev.FAILED else "wrong" if verdict in ev.RIGHT else verdict


# ── Test questions ───────────────────────────────────────────────────────────

def parse(text: str) -> list:
    """The rows, every column a string: a row written before a later column (retired) reads ""."""
    return [{k: (v if v is not None else "") for k, v in r.items()} for r in csv.DictReader(io.StringIO(text))]


def proposal_error(rows_by_id: dict, qid: str, is_new: bool, fields: dict) -> str | None:
    """Why a proposal cannot be opened, or None. `fields` holds only what it changes."""
    if not isinstance(fields, dict) or not fields:
        return "a proposal changes at least one column"
    bad = sorted(set(fields) - set(EDITABLE))
    if bad:
        return f"not a column a proposal may change: {', '.join(bad)}"
    if any(not isinstance(v, str) or len(v) > MAX_FIELD for v in fields.values()):
        return f"every value is text of at most {MAX_FIELD} characters"
    if "retired" in fields and fields["retired"] not in ("", RETIRED):
        return f'retired is "{RETIRED}" or empty'
    if is_new and fields.get("retired"):
        return "a new question cannot start retired"
    if is_new:
        if not NEW_ID.match(qid or ""):
            return "a new question's id is a capital letter and 2-3 digits (e.g. B32)"
        if qid in rows_by_id:
            return f"{qid} is already a question"
        if not (fields.get("question") or "").strip() or not (fields.get("expected_answer") or "").strip():
            return "a new question needs its question and its expected answer"
        return None
    row = rows_by_id.get(qid)
    if row is None:
        return f"no question {qid}"
    if all((row.get(k) or "") == v for k, v in fields.items()):
        return "nothing changes: every value is already the question's"
    return None


def base_of(row: dict | None, fields: dict) -> dict:
    """The columns a proposal changes, as they stood when it was made (conflict check)."""
    return {k: (row or {}).get(k) or "" for k in fields}


def approve_error(proposal: dict, actor: str, actor_email: str | None, run_ran_by: str | None) -> str | None:
    """The second sign-off. No one approves their own proposal; and a change prompted by a
    run may not be approved by whoever ran it, when the run says who."""
    if proposal.get("status") != OPEN:
        return f"this proposal is {proposal.get('status')}, not open"
    if proposal.get("proposed_by") == actor:
        return "you proposed this change, so another Databook Maintenance reviewer must approve it"
    ran = (run_ran_by or "").strip().lower()
    if ran and ran == (actor_email or "").strip().lower():
        return "you ran the eval that prompted this change, so another reviewer must approve it"
    return None


# Who files and who approves on the agent path (routers/evals.py, `/agent/...`).
AGENT_ACTOR = "agent:claude"
OWNER_WORD_ACTOR = "owner:in-chat"
ACTOR_NAMES = {AGENT_ACTOR: "Claude", OWNER_WORD_ACTOR: "the owner, in chat (relayed by Claude)"}
OWNER_WORD_MAX = 2000


def owner_word_error(said) -> str | None:
    """An approval on the owner's word needs the owner's own words, quoted: never an empty
    or invented 'approved'."""
    said = (said or "").strip() if isinstance(said, str) else ""
    if not said:
        return "quote the owner's words in chat that approve this change"
    if len(said) > OWNER_WORD_MAX:
        return f"quote at most {OWNER_WORD_MAX} characters of the owner's words"
    return None


def owner_word_note(said: str, note: str | None = None) -> str:
    """The decision note an approval on the owner's word carries: the words, verbatim."""
    out = f'Approved on the owner\'s word in chat, relayed by Claude: "{said.strip()}"'
    return f"{out} ({note.strip()})" if (note or "").strip() else out


def _records(text: str) -> list:
    """The file's records as raw text, header first, each with its own line ending. A
    record ends where the quotes so far are balanced, so a quoted newline stays inside it."""
    out, buf = [], ""
    for line in text.splitlines(keepends=True):
        buf += line
        if buf.count('"') % 2 == 0:
            out.append(buf)
            buf = ""
    if buf:
        out.append(buf)
    return out


def _render(row: dict, header: list, ending: str) -> str:
    s = io.StringIO()
    csv.writer(s, lineterminator=ending).writerow([row.get(c, "") or "" for c in header])
    return s.getvalue()


def apply(text: str, proposals: list) -> dict:
    """main's CSV + approved proposals -> the CSV to commit. Every record no proposal
    touches keeps its bytes. A proposal whose columns no longer read as they did when it
    was made is a CONFLICT and is left out (someone else changed that question since).
    Returns {content, applied: [ids], conflicts: [{id, qid, reason}], already: [ids]}."""
    recs = _records(text)
    if not recs:
        raise ValueError("the test set is empty")
    header = next(csv.reader([recs[0]]))
    ending = "\r\n" if recs[0].endswith("\r\n") else "\n"
    rows = []                                   # [qid, raw, parsed]
    for raw in recs[1:]:
        parsed = next(csv.DictReader(io.StringIO(recs[0] + raw)), None)
        rows.append([(parsed or {}).get("id"), raw, parsed])
    at = {r[0]: i for i, r in enumerate(rows) if r[0]}
    applied, conflicts, already = [], [], []
    for p in sorted(proposals, key=lambda p: p["id"]):
        fields, qid = p["fields"], p["qid"]
        if p.get("is_new"):
            if qid in at:
                cur = rows[at[qid]][2]
                if all((cur.get(k) or "") == v for k, v in fields.items()):
                    already.append(p["id"])
                else:
                    conflicts.append({"id": p["id"], "qid": qid, "reason": f"{qid} already exists with other values"})
                continue
            row = {c: "" for c in header}
            row.update(fields, id=qid)
            if rows and not rows[-1][1].endswith(("\n", "\r")):
                rows[-1][1] += ending
            rows.append([qid, _render(row, header, ending), row])
            at[qid] = len(rows) - 1
            applied.append(p["id"])
            continue
        if qid not in at:
            conflicts.append({"id": p["id"], "qid": qid, "reason": f"{qid} is no longer in the test set"})
            continue
        i = at[qid]
        cur = rows[i][2]
        if all((cur.get(k) or "") == v for k, v in fields.items()):
            already.append(p["id"])
            continue
        moved = [k for k, v in (p.get("base") or {}).items() if (cur.get(k) or "") != v]
        if moved:
            conflicts.append({"id": p["id"], "qid": qid,
                              "reason": f"changed since it was proposed: {', '.join(moved)}"})
            continue
        new = dict(cur, **fields)
        end = "\r\n" if rows[i][1].endswith("\r\n") else "\n" if rows[i][1].endswith("\n") else ""
        rows[i] = [qid, _render(new, header, end or ending).rstrip("\r\n") + end, new]
        applied.append(p["id"])
    return {"content": recs[0] + "".join(r[1] for r in rows), "applied": applied,
            "conflicts": conflicts, "already": already}


def held(text: str, proposal: dict) -> bool:
    """Does this CSV hold the proposal's values (so it is in main)?"""
    row = {r.get("id"): r for r in parse(text)}.get(proposal["qid"])
    return row is not None and all((row.get(k) or "") == v for k, v in proposal["fields"].items())


# ── Phase 4: the release check ───────────────────────────────────────────────
#
# One readout on the Runs page: does this run meet the bar, and did anything get worse
# than its baseline? The bars are P3's acceptance (docs/ASK-DATABOOK-PROCUREMENT-PLAN.md:
# 0 wrong, at least 90% correct or properly qualified, the other rows unchanged) plus the
# weekly eval's own floor (docs/ASK-DATABOOK-OPENROUTER-PLAN.md: at least 90% judged).
# Every verdict is the one AFTER a person's check (reviewed_verdict): a judge mistake a
# reviewer overrode does not block a release, and one nobody looked at still counts.
# It is a readout, not a gate: nothing reads it to switch anything on.

BARS = (
    # key, label, the bar as words
    ("wrong", "Wrong answers", "0"),
    ("right_share", "Correct or properly qualified", "at least 90% of judged"),
    ("regressions", "Regressions against the baseline", "0"),
    ("judged", "Questions the judge could score", "at least 90%"),
)
RIGHT_SHARE_MIN = 0.90
JUDGED_MIN = 0.90
FULL_RUN_SHARE = 0.5          # a default run covers at least half the test set (not a smoke run)


def default_pair(runs: list, test_set_size: int) -> tuple:
    """(run id, baseline id) when nobody picked: the newest FULL run, and the newest older
    run in the same series (same label) as its baseline. `runs` is newest first."""
    full = [r for r in runs if (r.get("questions") or 0) >= FULL_RUN_SHARE * max(test_set_size, 1)]
    if not full:
        return (runs[0]["id"] if runs else None), None
    run = full[0]
    older = [r for r in full[1:] if r["label"] == run["label"]]
    return run["id"], (older[0]["id"] if older else None)


def release_check(results: dict, baseline: dict | None, checks: dict, baseline_checks: dict | None = None,
                  pending: dict | None = None) -> dict:
    """`results`/`baseline`: {qid: verdict} (the last turn's); `checks`: {qid: decision}
    for that run. Returns each bar with its value, whether it is met, and the questions
    behind it, plus what a reader should know (overridden, unchecked failures, questions
    with a change pending)."""
    after = {q: reviewed_verdict(v, checks.get(q)) for q, v in results.items()}
    base_after = ({q: reviewed_verdict(v, (baseline_checks or {}).get(q)) for q, v in baseline.items()}
                  if baseline is not None else None)
    s = ev.summary(_tally(after.values()))
    n = len(after)
    judged = s["right"] + s["failed"]
    wrong = sorted(q for q, v in after.items() if v == "wrong")
    failed = sorted(q for q, v in after.items() if v in ev.FAILED)
    regress = (sorted(q for q in after if q in base_after and ev.kind(base_after[q], after[q]) == "regression")
               if base_after is not None else None)
    bars = [
        {"key": "wrong", "value": len(wrong), "met": not wrong, "questions": wrong},
        {"key": "right_share", "value": s["right_share"], "right": s["right"], "judged": judged,
         "met": s["right_share"] is not None and s["right_share"] >= RIGHT_SHARE_MIN, "questions": failed},
        {"key": "regressions", "value": None if regress is None else len(regress),
         "met": None if regress is None else not regress, "questions": regress or []},
        {"key": "judged", "value": (judged / n) if n else None, "judged": judged, "of": n,
         "met": bool(n) and judged / n >= JUDGED_MIN,
         "questions": sorted(q for q, v in after.items() if v not in ev.RIGHT | ev.FAILED)},
    ]
    for b, (key, label, need) in zip(bars, BARS):
        b.update(label=label, need=need)
    decided = [b["met"] for b in bars if b["met"] is not None]
    # Any bar missed is "not met"; all four met is "met"; met so far but with no baseline to
    # compare against is "no baseline" (a regression cannot be ruled out, nor claimed).
    status = "not met" if not all(decided) else "met" if len(decided) == len(bars) else "no baseline"
    return {
        "status": status,
        "bars": bars,
        "overridden": sorted(q for q, v in results.items() if after[q] != v),
        # A failure nobody has checked may be the judge's mistake: Check the judge first.
        "unchecked": sorted(q for q in failed if not checks.get(q)),
        "pending_change": sorted(q for q in failed if q in (pending or {})),
        "questions": n,
    }


def _tally(verdicts) -> dict:
    out = {}
    for v in verdicts:
        out[v] = out.get(v, 0) + 1
    return out
