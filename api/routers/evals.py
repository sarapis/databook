"""Ask Databook eval runs (modules/evalruns): uploaded by agent/upload_eval.py, read by
the Workspace's Databook Maintenance pages (owner, 2026-10-09).

Who may do what:
- POST /review/evals/runs: the AGENT's own key (`X-Agent-Key` = AGENT_RECORD_KEY, the
  one agent/answer_record.py files answers with), never the machine key: the eval runs
  on a laptop, and the machine key can replace any table through /import-csv. Unset =
  refuse every upload.
- GET: a reviewer of the `evals` unit (its project's reviewers, Databook Maintenance)
  or an admin, as the person's token says (org_admin.gate). `?api_key=` is refused.
- Public (modules/evalpublic, M6): an upload of a `weekly-chat` run is public on the
  Databook Maintenance site; an ADMIN marks any other run public (a model comparison)
  or takes one back. A re-upload never un-marks a run.
- Phases 2-3 (modules/evalreview): Check the judge and Test questions. Every WRITE needs
  a signed-in person (the decision records who), and no one approves their own proposal.
  The one exception is `/agent/...` (owner, 2026-12-05): Claude, with the agent key, files
  proposals as itself and approves only on the owner's word in chat, quoted in the record.
  The daily seed PR reads approved proposals through /review/seed-sync/evals/* (review.py).
Never under /oce/ (edge-cached).
"""
from __future__ import annotations

import datetime
import json
import logging
import os
import sys
from typing import List, Optional

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules"))

# The file's own idiom (routers/review.py): conftest.py mocks the `modules` package.
try:
    import apikey
    import dbcreds
    import evalruns as ev
    import evalreview as er
    import evalpublic as ep
except ImportError:                                     # pragma: no cover
    from modules import apikey
    from modules import dbcreds
    from modules import evalruns as ev
    from modules import evalreview as er
    from modules import evalpublic as ep

from routers.org_admin import gate

import asyncpg

from config import Config
from modules.pgint import INT8_MAX, Int8Id

router = APIRouter(prefix="/review/evals", tags=["Ask Databook evals"])
logger = logging.getLogger(__name__)

KEY_ENV = "AGENT_RECORD_KEY"
UNIT = "evals"
_ready = False


async def _conn():
    global _ready
    conn = await asyncpg.connect(**dbcreds.settings(Config.db))
    if not _ready:
        await conn.execute(ev.DDL)
        await conn.execute(er.DDL)
        _ready = True
    return conn


async def _reader(request: Request):
    if "api_key" in request.query_params:
        raise HTTPException(400, "send the key in a header, never the URL")
    user, person = await gate(request, "person")
    if person is not None and not person.may("reviewer", UNIT):
        raise HTTPException(403, f"this needs the reviewer role for {UNIT} (Databook Maintenance)")
    return user, person


class ResultIn(BaseModel):
    id: str = Field(..., max_length=40)
    turn: int = 1
    category: Optional[str] = Field(None, max_length=200)
    question: Optional[str] = Field(None, max_length=4000)
    verdict: str = Field(..., max_length=40)
    reason: Optional[str] = Field(None, max_length=4000)
    answer: Optional[str] = None
    tools: Optional[list] = None
    route: Optional[dict] = None
    removed: Optional[list] = None
    cost_usd: Optional[float] = None
    elapsed_s: Optional[float] = None
    # The question's expected answer and grading as the uploader's test set held them, so
    # Check the judge shows what the judge was told, not today's (edited) row.
    graded_as: Optional[dict] = None
    # The same-run live figure the judge was shown (agent/live_reference), for M7.
    live_reference: Optional[str] = Field(None, max_length=ep.LIVE_CHARS)


class RunIn(BaseModel):
    run_key: str = Field(..., max_length=300)
    label: str = Field(..., max_length=200)
    run_on: Optional[str] = Field(None, max_length=10)       # YYYY-MM-DD
    agent_model: Optional[str] = Field(None, max_length=200)
    judge_model: Optional[str] = Field(None, max_length=200)
    scope: Optional[str] = Field(None, max_length=40)
    via: Optional[str] = Field(None, max_length=200)
    git_sha: Optional[str] = Field(None, max_length=64)
    ran_by: Optional[str] = Field(None, max_length=200)      # who ran it: they may not approve its proposals
    results: List[ResultIn] = Field(..., max_length=ev.MAX_RESULTS)


def run_date(value: Optional[str]) -> Optional[datetime.date]:
    """`YYYY-MM-DD` -> a date. asyncpg binds a `date` parameter only from a date object:
    a string 500'd every upload on the first deploy (2026-10-09)."""
    if not value:
        return None
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        raise HTTPException(422, f"run_on must be YYYY-MM-DD, not {value!r}")


@router.post("/runs", summary="Upload one eval run's results (replaces an earlier upload of the same run)")
async def upload_run(body: RunIn, x_agent_key: str = Header(None, alias="X-Agent-Key")):
    if not apikey.ok(x_agent_key, None, os.environ.get(KEY_ENV, "")):
        raise HTTPException(401, "agent record key required")
    if not body.results:
        raise HTTPException(422, "a run with no results is not a run")   # never store an empty success
    conn = await _conn()
    try:
        async with conn.transaction():
            run_id = await conn.fetchval(
                "INSERT INTO eval_runs (run_key, label, run_on, agent_model, judge_model, scope, via, git_sha, ran_by, "
                "public) VALUES ($1, $2, $3::date, $4, $5, $6, $7, $8, $9, $10) "
                "ON CONFLICT (run_key) DO UPDATE SET label = EXCLUDED.label, run_on = EXCLUDED.run_on, "
                "agent_model = EXCLUDED.agent_model, judge_model = EXCLUDED.judge_model, scope = EXCLUDED.scope, "
                "via = EXCLUDED.via, git_sha = EXCLUDED.git_sha, ran_by = EXCLUDED.ran_by, "
                "public = eval_runs.public OR EXCLUDED.public, "      # an admin's choice survives a re-upload
                "uploaded_at = now() RETURNING id",
                body.run_key, body.label, run_date(body.run_on), body.agent_model, body.judge_model, body.scope,
                body.via, body.git_sha, body.ran_by, body.label in ep.PUBLIC_LABELS)
            await conn.execute("DELETE FROM eval_results WHERE run_id = $1", run_id)
            # A row asked twice in one file (a re-run appended to it): the last one stands.
            last = {}
            for r in body.results:
                last[(r.id, r.turn)] = r
            await conn.executemany(
                "INSERT INTO eval_results (run_id, qid, turn, category, question, verdict, reason, answer, "
                "tools, route, removed, cost_usd, elapsed_s, graded_as, live_reference) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, $10::jsonb, $11::jsonb, $12, $13, $14::jsonb, $15)",
                [(run_id, r.id, r.turn, r.category, r.question, r.verdict, r.reason,
                  (r.answer or "")[:ev.MAX_ANSWER_CHARS] or None,
                  json.dumps(r.tools) if r.tools is not None else None,
                  json.dumps(r.route) if r.route is not None else None,
                  json.dumps(r.removed) if r.removed is not None else None,
                  r.cost_usd, r.elapsed_s,
                  json.dumps(r.graded_as) if r.graded_as is not None else None,
                  r.live_reference or None) for r in last.values()])
        return {"id": run_id, "results": len(last)}
    finally:
        await conn.close()


def _run_row(r) -> dict:
    d = dict(r)
    verdicts = d.pop("verdicts")
    d["verdicts"] = json.loads(verdicts) if isinstance(verdicts, str) else (verdicts or {})
    d["summary"] = ev.summary(d["verdicts"])
    for k in ("run_on", "uploaded_at"):
        d[k] = str(d[k]) if d.get(k) is not None else None
    d["cost_usd"] = float(d["cost_usd"] or 0)
    return d


class PublicIn(BaseModel):
    public: bool


@router.post("/runs/{run_id}/public", summary="Admin: show a run on the public evals pages, or take it off")
async def set_public(request: Request, run_id: Int8Id, body: PublicIn):
    if "api_key" in request.query_params:
        raise HTTPException(400, "send the key in a header, never the URL")
    await gate(request, "admin")
    conn = await _conn()
    try:
        done = await conn.fetchval("UPDATE eval_runs SET public = $2 WHERE id = $1 RETURNING id", run_id, body.public)
        if done is None:
            raise HTTPException(404, "no such run")
        return {"id": run_id, "public": body.public}
    finally:
        await conn.close()


@router.get("/runs", summary="Every uploaded eval run, newest first, with its verdict counts")
async def list_runs(request: Request):
    await _reader(request)
    conn = await _conn()
    try:
        return {"runs": [_run_row(r) for r in await conn.fetch(ev.RUNS_SQL)]}
    finally:
        await conn.close()


async def _results(conn, run_id: int) -> dict:
    rows = await conn.fetch(
        "SELECT qid, turn, category, question, verdict, reason FROM eval_results "
        "WHERE run_id = $1 ORDER BY qid, turn", run_id)
    # A follow-up row is judged on its second turn: one verdict per question, the last turn's.
    out = {}
    for r in rows:
        out[r["qid"]] = dict(r)
    return out


@router.get("/compare", summary="How each question moved from run A to run B")
async def compare_runs(request: Request, a: int = Query(..., ge=1, le=INT8_MAX),
                       b: int = Query(..., ge=1, le=INT8_MAX)):
    await _reader(request)
    conn = await _conn()
    try:
        runs = {r["id"]: _run_row(r) for r in await conn.fetch(ev.RUNS_SQL) if r["id"] in (a, b)}
        if a not in runs or b not in runs:
            raise HTTPException(404, "no such run")
        rows = ev.compare(await _results(conn, a), await _results(conn, b))
        counts = {}
        for r in rows:
            counts[r["kind"]] = counts.get(r["kind"], 0) + 1
        return {"a": runs[a], "b": runs[b], "counts": counts, "rows": rows}
    finally:
        await conn.close()


@router.get("/runs/{run_id}", summary="One run's results")
async def get_run(request: Request, run_id: Int8Id):
    await _reader(request)
    conn = await _conn()
    try:
        runs = [_run_row(r) for r in await conn.fetch(ev.RUNS_SQL) if r["id"] == run_id]
        if not runs:
            raise HTTPException(404, "no such run")
        rows = await conn.fetch(
            "SELECT qid, turn, category, question, verdict, reason, answer, tools, route, cost_usd, elapsed_s "
            "FROM eval_results WHERE run_id = $1 ORDER BY qid, turn", run_id)
        results = []
        for r in rows:
            d = dict(r)
            for k in ("tools", "route"):
                if isinstance(d.get(k), str):
                    d[k] = json.loads(d[k])
            results.append(d)
        return {"run": runs[0], "results": results}
    finally:
        await conn.close()


# ── Phases 2-3: Check the judge, Test questions (modules/evalreview) ─────────

TEST_SET = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "seed", "eval_test_set.csv")


def test_set_text() -> str:
    """The test set as the box's checkout holds it (api/seed is bind-mounted): what the
    pages show, and the base every proposal is checked against."""
    with open(TEST_SET, encoding="utf-8", newline="") as fh:
        return fh.read()


def _rows_by_id() -> dict:
    return {r["id"]: r for r in er.parse(test_set_text()) if r.get("id")}


async def _writer(request: Request):
    """A reviewer who is a signed-in PERSON: a decision records who made it, and the
    second sign-off compares people, so the legacy no-token path may read but not write."""
    _, person = await _reader(request)
    if person is None:
        raise HTTPException(403, "sign in: a decision records who made it")
    return person


async def _names(actors) -> dict:
    """{"person:7": "Ana Diaz"} for the pages, from the accounts database. A decision row
    stores the stable id; a name that cannot be read leaves the id showing."""
    ids = sorted({int(a.split(":", 1)[1]) for a in actors if a and a.startswith("person:") and a[7:].isdigit()})
    if not ids:
        return {}
    out = {}
    try:
        from routers.org_admin import _useridentity
        pool = await _useridentity()._accounts()
        async with pool.acquire() as acc:
            for r in await acc.fetch("SELECT id, display_name FROM person WHERE id = ANY($1::bigint[])", ids):
                if r["display_name"]:
                    out[f"person:{r['id']}"] = r["display_name"]
    except (OSError, asyncpg.PostgresError) as exc:
        logger.warning("evals: person names unavailable, ids shown: %s", exc)
    return out


def _jsonish(v):
    return json.loads(v) if isinstance(v, str) else v


def _proposal_row(r) -> dict:
    d = dict(r)
    for k in ("fields", "base"):
        d[k] = _jsonish(d.get(k)) or {}
    for k in ("proposed_at", "decided_at"):
        d[k] = d[k].isoformat() if d.get(k) is not None else None
    return d


PROPOSALS_SQL = ("SELECT p.*, r.label AS source_run_label, r.ran_by AS source_run_ran_by "
                 "FROM eval_proposals p LEFT JOIN eval_runs r ON r.id = p.source_run_id ")


class CheckIn(BaseModel):
    decision: str = Field(..., max_length=40)
    reason: Optional[str] = Field(None, max_length=4000)
    fields: Optional[dict] = None          # question_wrong: the columns to change


class ProposalIn(BaseModel):
    qid: str = Field(..., max_length=10)
    is_new: bool = False
    fields: dict
    reason: str = Field(..., min_length=1, max_length=4000)


class DecideIn(BaseModel):
    note: Optional[str] = Field(None, max_length=4000)


class ApproveBatchIn(BaseModel):
    # The ids the reviewer saw on the sign-off page; each is still checked on its own.
    ids: list[int] = Field(..., min_length=1, max_length=200)


async def _open_proposal(conn, person, qid: str, is_new: bool, fields: dict, reason: str,
                         source_run_id: Optional[int] = None) -> int:
    rows = _rows_by_id()
    if isinstance(fields, dict):           # a browser's textarea sends CRLF
        fields = {k: v.replace("\r\n", "\n").strip() if isinstance(v, str) else v for k, v in fields.items()}
    if not is_new and isinstance(fields, dict) and qid in rows:
        # A form sends every column: keep only what it changes (the conflict check then
        # watches only those).
        fields = {k: v for k, v in fields.items() if k not in rows[qid] or (rows[qid].get(k) or "") != v}
    err = er.proposal_error(rows, qid, is_new, fields)
    if err:
        raise HTTPException(422, err)
    if not (reason or "").strip():
        raise HTTPException(422, "say why the question should change")
    dup = await conn.fetchval("SELECT id FROM eval_proposals WHERE qid = $1 AND status = 'open'", qid)
    if dup:
        raise HTTPException(409, f"{qid} already has an open proposal (#{dup}): decide or withdraw it first")
    # After results: the question has been scored in an uploaded run, so whoever writes
    # the change has seen how answers fared against it.
    after = bool(source_run_id) or bool(await conn.fetchval(
        "SELECT 1 FROM eval_results WHERE qid = $1 LIMIT 1", qid))
    return await conn.fetchval(
        "INSERT INTO eval_proposals (qid, is_new, fields, base, reason, source_run_id, after_results, proposed_by) "
        "VALUES ($1, $2, $3::jsonb, $4::jsonb, $5, $6, $7, $8) RETURNING id",
        qid, is_new, json.dumps(fields), json.dumps(er.base_of(rows.get(qid), fields)), reason.strip(),
        source_run_id, after, person.actor)


@router.get("/judge", summary="Check the judge: one run's failed answers plus a sample of its passes (1 in 10; 1 in 2 for a new model)")
async def judge_queue(request: Request, run: Optional[int] = Query(None, ge=1, le=INT8_MAX)):
    await _reader(request)
    conn = await _conn()
    try:
        runs = [_run_row(r) for r in await conn.fetch(ev.RUNS_SQL)]
        if not runs:
            return {"run": None, "runs": [], "items": [], "tool_reports": []}
        chosen = next((r for r in runs if r["id"] == run), None) if run else runs[0]
        if chosen is None:
            raise HTTPException(404, "no such run")
        every = er.pass_every(chosen, runs)
        chosen["pass_every"] = every
        rows = await conn.fetch(
            "SELECT e.qid, e.turn, e.category, e.question, e.verdict, e.reason, e.answer, e.tools, e.route, "
            "e.graded_as, c.decision, c.reason AS check_reason, c.decided_by, c.decided_at, c.proposal_id "
            "FROM eval_results e LEFT JOIN eval_judge_checks c ON c.run_id = e.run_id AND c.qid = e.qid "
            "WHERE e.run_id = $1 ORDER BY e.qid, e.turn", chosen["id"])
        last = {}
        for r in rows:                   # a follow-up is judged on its last turn
            last[r["qid"]] = dict(r)
        qs = _rows_by_id()
        items = []
        for qid, d in last.items():
            why = er.in_queue(d["verdict"], chosen["run_key"], qid, every)
            if not why:
                continue
            for k in ("tools", "route", "graded_as"):
                d[k] = _jsonish(d.get(k))
            now = qs.get(qid) or {}
            d["why"] = why
            d["grading_now"] = {k: now.get(k) for k in ("expected_answer", "grading", "wrong_answer_to_catch")}
            d["decided_at"] = d["decided_at"].isoformat() if d.get("decided_at") else None
            d["reviewed_verdict"] = er.reviewed_verdict(d["verdict"], d.get("decision"))
            items.append(d)
        items.sort(key=lambda d: (d.get("decision") is not None, d["why"] != "failed", d["qid"]))
        reports = [dict(r, decided_at=r["decided_at"].isoformat()) for r in await conn.fetch(
            "SELECT c.run_id, r.label, c.qid, c.reason, c.decided_by, c.decided_at FROM eval_judge_checks c "
            "JOIN eval_runs r ON r.id = c.run_id WHERE c.decision = 'tool_wrong' ORDER BY c.decided_at DESC LIMIT 50")]
        names = await _names([d.get("decided_by") for d in items] + [t["decided_by"] for t in reports])
        for d in items + reports:
            d["decided_by_name"] = names.get(d.get("decided_by")) or d.get("decided_by")
        return {"run": chosen, "runs": [{k: r[k] for k in ("id", "label", "run_on", "scope")} for r in runs],
                "items": items, "to_check": sum(1 for d in items if not d.get("decision")),
                "tool_reports": reports}
    finally:
        await conn.close()


@router.post("/judge/{run_id}/{qid}", summary="Record a person's check of one judged answer")
async def judge_check(request: Request, run_id: Int8Id, qid: str, body: CheckIn):
    person = await _writer(request)
    err = er.check_error(body.decision, body.reason)
    if err:
        raise HTTPException(422, err)
    conn = await _conn()
    try:
        runs = [dict(r) for r in await conn.fetch(
            "SELECT id, run_key, run_on, uploaded_at, agent_model, judge_model FROM eval_runs")]
        run = next((r for r in runs if r["id"] == run_id), None)
        verdict = await conn.fetchval(
            "SELECT verdict FROM eval_results WHERE run_id = $1 AND qid = $2 ORDER BY turn DESC LIMIT 1", run_id, qid)
        if run is None or verdict is None:
            raise HTTPException(404, "no such result")
        if not er.in_queue(verdict, run["run_key"], qid, er.pass_every(run, runs)):
            raise HTTPException(409, "this answer is not in the run's queue to check")
        async with conn.transaction():
            proposal_id = None
            if body.decision == "question_wrong":
                proposal_id = await _open_proposal(conn, person, qid, False, body.fields or {}, body.reason,
                                                   source_run_id=run_id)
            await conn.execute(
                "INSERT INTO eval_judge_checks (run_id, qid, decision, reason, proposal_id, decided_by) "
                "VALUES ($1, $2, $3, $4, $5, $6) ON CONFLICT (run_id, qid) DO UPDATE SET decision = EXCLUDED.decision, "
                "reason = EXCLUDED.reason, proposal_id = coalesce(EXCLUDED.proposal_id, eval_judge_checks.proposal_id), "
                "decided_by = EXCLUDED.decided_by, decided_at = now()",
                run_id, qid, body.decision, (body.reason or "").strip() or None, proposal_id, person.actor)
        return {"ok": True, "proposal_id": proposal_id}
    finally:
        await conn.close()


@router.get("/questions", summary="The test set, each question's latest verdict, and every proposal")
async def questions(request: Request):
    _, person = await _reader(request)
    conn = await _conn()
    try:
        latest = {r["qid"]: dict(r) for r in await conn.fetch(
            "SELECT DISTINCT ON (e.qid) e.qid, e.verdict, r.id AS run_id, r.label FROM eval_results e "
            "JOIN eval_runs r ON r.id = e.run_id "
            "ORDER BY e.qid, r.run_on DESC NULLS LAST, r.uploaded_at DESC, e.turn DESC")}
        proposals = [_proposal_row(r) for r in await conn.fetch(PROPOSALS_SQL + "ORDER BY p.id DESC LIMIT 500")]
        me, email = (person.actor, person.email) if person is not None else (None, None)
        names = {**er.ACTOR_NAMES, **await _names([p["proposed_by"] for p in proposals]
                                                    + [p.get("decided_by") for p in proposals])}
        for p in proposals:
            p["proposed_by_name"] = names.get(p["proposed_by"]) or p["proposed_by"]
            p["decided_by_name"] = names.get(p.get("decided_by")) or p.get("decided_by")
            p["may_approve"] = me is not None and er.approve_error(p, me, email, p.get("source_run_ran_by")) is None
            p["mine"] = me is not None and p["proposed_by"] == me
        rows = []
        for q in er.parse(test_set_text()):
            if q.get("id"):
                rows.append(dict(q, latest=latest.get(q["id"]),
                                 open_proposal=next((p["id"] for p in proposals
                                                     if p["qid"] == q["id"] and p["status"] == er.OPEN), None)))
        return {"questions": rows, "proposals": proposals, "me": me, "columns": list(er.EDITABLE)}
    finally:
        await conn.close()


@router.post("/proposals", summary="Propose a change to a test question, or a new one")
async def propose(request: Request, body: ProposalIn):
    person = await _writer(request)
    conn = await _conn()
    try:
        return {"id": await _open_proposal(conn, person, body.qid.strip(), body.is_new, body.fields, body.reason)}
    finally:
        await conn.close()


@router.post("/proposals/{proposal_id}/{action}", summary="Approve, reject or withdraw a proposal")
async def decide_proposal(request: Request, proposal_id: Int8Id, action: str, body: DecideIn):
    if action not in ("approve", "reject", "withdraw"):
        raise HTTPException(404, "approve, reject or withdraw")
    person = await _writer(request)
    conn = await _conn()
    try:
        async with conn.transaction():
            r = await conn.fetchrow(PROPOSALS_SQL + "WHERE p.id = $1 FOR UPDATE OF p", proposal_id)
            if r is None:
                raise HTTPException(404, "no such proposal")
            p = _proposal_row(r)
            if action == "withdraw":
                if p["proposed_by"] != person.actor:
                    raise HTTPException(403, "only whoever proposed a change may withdraw it")
                if p["status"] != er.OPEN:
                    raise HTTPException(409, f"this proposal is {p['status']}, not open")
                status = er.WITHDRAWN
            elif action == "approve":
                err = er.approve_error(p, person.actor, person.email, p.get("source_run_ran_by"))
                if err:
                    raise HTTPException(409 if p["status"] != er.OPEN else 403, err)
                status = er.APPROVED
            else:
                if p["status"] != er.OPEN:
                    raise HTTPException(409, f"this proposal is {p['status']}, not open")
                if p["proposed_by"] == person.actor:
                    raise HTTPException(403, "withdraw your own proposal instead of rejecting it")
                if not (body.note or "").strip():
                    raise HTTPException(422, "say why it is rejected")
                status = er.REJECTED
            await conn.execute(
                "UPDATE eval_proposals SET status = $2, decided_by = $3, decided_at = now(), decision_note = $4 "
                "WHERE id = $1", proposal_id, status, person.actor, (body.note or "").strip() or None)
        return {"ok": True, "status": status}
    finally:
        await conn.close()


@router.post("/proposals/approve-batch", summary="Approve several open proposals at once")
async def approve_batch(request: Request, body: ApproveBatchIn):
    """The sign-off page's "Approve every retirement" (owner, 2026-12-04: 77 retirements,
    one action). NOT a way around the second sign-off: every id goes through the same
    er.approve_error as decide_proposal (no one approves their own, nor a change their run
    prompted), each row locked FOR UPDATE. A refused id is reported and the rest go ahead."""
    person = await _writer(request)
    ids = list(dict.fromkeys(body.ids))
    if any(i < 1 or i > INT8_MAX for i in ids):
        raise HTTPException(422, "proposal ids are positive integers")
    results = {}
    conn = await _conn()
    try:
        async with conn.transaction():
            for pid in ids:
                r = await conn.fetchrow(PROPOSALS_SQL + "WHERE p.id = $1 FOR UPDATE OF p", pid)
                if r is None:
                    results[pid] = "no such proposal"
                    continue
                p = _proposal_row(r)
                err = er.approve_error(p, person.actor, person.email, p.get("source_run_ran_by"))
                if err:
                    results[pid] = err
                    continue
                await conn.execute(
                    "UPDATE eval_proposals SET status = $2, decided_by = $3, decided_at = now(), decision_note = NULL "
                    "WHERE id = $1", pid, er.APPROVED, person.actor)
                results[pid] = er.APPROVED
        approved = [i for i in ids if results[i] == er.APPROVED]
        return {"approved": approved, "refused": {str(i): results[i] for i in ids if results[i] != er.APPROVED}}
    finally:
        await conn.close()


# ── The owner's word in chat (owner, 2026-12-05) ─────────────────────────────

class AgentProposalIn(ProposalIn):
    source_run_id: Optional[int] = Field(None, ge=1, le=INT8_MAX)
    # The owner's words in chat approving THIS change, verbatim. Absent = the proposal stays
    # open for a reviewer (or a later /agent/proposals/{id}/approve).
    owner_said: Optional[str] = Field(None, max_length=2000)   # = er.OWNER_WORD_MAX (test_eval_review)
    note: Optional[str] = Field(None, max_length=4000)
    # An open proposal for the same question that this one REPLACES (its text went stale):
    # withdrawn on the owner's word, in the same transaction. Needs owner_said.
    replaces: Optional[int] = Field(None, ge=1, le=INT8_MAX)


class OwnerWordIn(BaseModel):
    owner_said: str = Field(..., min_length=1, max_length=2000)   # = er.OWNER_WORD_MAX (test_eval_review)
    note: Optional[str] = Field(None, max_length=4000)


class _Agent:
    actor = er.AGENT_ACTOR


def _agent(x_agent_key: Optional[str]):
    """The agent key (AGENT_RECORD_KEY, the one eval uploads use). Unset = refuse."""
    if not apikey.ok(x_agent_key, None, os.environ.get(KEY_ENV, "")):
        raise HTTPException(401, "agent record key required")
    return _Agent()


async def _decide_on_owner_word(conn, proposal_id: int, said: str, note: Optional[str],
                                status: str = er.APPROVED, qid: Optional[str] = None) -> None:
    """Approve (or, replacing it, withdraw) one open proposal on the owner's quoted word."""
    err = er.owner_word_error(said)
    if err:
        raise HTTPException(422, err)
    r = await conn.fetchrow(PROPOSALS_SQL + "WHERE p.id = $1 FOR UPDATE OF p", proposal_id)
    if r is None:
        raise HTTPException(404, "no such proposal")
    if r["status"] != er.OPEN:
        raise HTTPException(409, f"this proposal is {r['status']}, not open")
    if qid is not None and r["qid"] != qid:
        raise HTTPException(409, f"proposal #{proposal_id} is for {r['qid']}, not {qid}")
    await conn.execute(
        "UPDATE eval_proposals SET status = $2, decided_by = $3, decided_at = now(), decision_note = $4 "
        "WHERE id = $1", proposal_id, status, er.OWNER_WORD_ACTOR, er.owner_word_note(said, note))


async def _approve_on_owner_word(conn, proposal_id: int, said: str, note: Optional[str]) -> None:
    await _decide_on_owner_word(conn, proposal_id, said, note)


@router.post("/agent/proposals", summary="Claude: propose a change (and approve it on the owner's word in chat)")
async def agent_propose(body: AgentProposalIn, x_agent_key: str = Header(None, alias="X-Agent-Key")):
    agent = _agent(x_agent_key)
    if body.owner_said is not None and er.owner_word_error(body.owner_said):
        raise HTTPException(422, er.owner_word_error(body.owner_said))
    if body.replaces is not None and body.owner_said is None:
        raise HTTPException(422, "replacing an open proposal needs the owner's words")
    conn = await _conn()
    try:
        async with conn.transaction():
            if body.replaces is not None:
                await _decide_on_owner_word(conn, body.replaces, body.owner_said,
                                            "replaced by a re-drafted proposal", er.WITHDRAWN, body.qid.strip())
            pid = await _open_proposal(conn, agent, body.qid.strip(), body.is_new, body.fields, body.reason,
                                       source_run_id=body.source_run_id)
            if body.owner_said is not None:
                await _approve_on_owner_word(conn, pid, body.owner_said, body.note)
        return {"id": pid, "status": er.APPROVED if body.owner_said is not None else er.OPEN}
    finally:
        await conn.close()


@router.post("/agent/proposals/{proposal_id}/approve", summary="Claude: approve an open proposal on the owner's word in chat")
async def agent_approve(proposal_id: Int8Id, body: OwnerWordIn, x_agent_key: str = Header(None, alias="X-Agent-Key")):
    _agent(x_agent_key)
    conn = await _conn()
    try:
        async with conn.transaction():
            await _approve_on_owner_word(conn, proposal_id, body.owner_said, body.note)
        return {"ok": True, "status": er.APPROVED}
    finally:
        await conn.close()


@router.get("/release", summary="The release check: does a run meet the bar, and did anything regress?")
async def release(request: Request, run: Optional[int] = Query(None, ge=1, le=INT8_MAX),
                  baseline: Optional[int] = Query(None, ge=1, le=INT8_MAX)):
    """Phase 4 (modules/evalreview.release_check). Without `run`, the newest full run and
    the previous run of its series; `baseline=0` is not accepted, so "no baseline" is
    only ever the default's finding, never a choice that hides a regression."""
    await _reader(request)
    conn = await _conn()
    try:
        runs = [_run_row(r) for r in await conn.fetch(ev.RUNS_SQL)]
        if not runs:
            return {"run": None, "baseline": None, "runs": []}
        by_id = {r["id"]: r for r in runs}
        if run is None:
            run, d_base = er.default_pair(runs, len(_rows_by_id()))
            baseline = baseline or d_base
        if run not in by_id or (baseline is not None and baseline not in by_id):
            raise HTTPException(404, "no such run")
        if baseline == run:
            raise HTTPException(422, "a run is not its own baseline")

        async def verdicts(run_id):
            return {q: r["verdict"] for q, r in (await _results(conn, run_id)).items()}

        async def decisions(run_id):
            return {r["qid"]: r["decision"] for r in await conn.fetch(
                "SELECT qid, decision FROM eval_judge_checks WHERE run_id = $1", run_id)}

        pending = {r["qid"]: r["status"] for r in await conn.fetch(
            "SELECT qid, status FROM eval_proposals WHERE status IN ('open', 'approved')")}
        check = er.release_check(
            await verdicts(run), await verdicts(baseline) if baseline else None, await decisions(run),
            await decisions(baseline) if baseline else None, pending)
        brief = lambda r: {k: r.get(k) for k in ("id", "label", "run_on", "scope", "agent_model", "questions")}
        return dict(check, run=brief(by_id[run]), baseline=brief(by_id[baseline]) if baseline else None,
                    runs=[brief(r) for r in runs])
    finally:
        await conn.close()


# ── The daily seed PR (scripts/review-seed-pr.py via review.py's /seed-sync/evals/*) ──

async def seed_plan(content: str) -> dict:
    """READ-ONLY: main's test set (sent) + every approved proposal -> the file to commit."""
    conn = await _conn()
    try:
        approved = [_proposal_row(r) for r in await conn.fetch(
            PROPOSALS_SQL + "WHERE p.status = 'approved' ORDER BY p.id")]
    finally:
        await conn.close()
    out = er.apply(content, approved)
    names = await _names([p["proposed_by"] for p in approved] + [p["decided_by"] for p in approved])
    out["proposals"] = [{"id": p["id"], "qid": p["qid"], "is_new": p["is_new"], "reason": p["reason"],
                         "proposed_by": names.get(p["proposed_by"]) or p["proposed_by"],
                         "decided_by": names.get(p["decided_by"]) or p["decided_by"],
                         "columns": sorted(p["fields"])} for p in approved if p["id"] in out["applied"]]
    out["path"] = er.SEED_PATH
    out["changed"] = out["content"] != content
    return out


async def seed_mark(content: str) -> dict:
    """Mark `in_main` each approved proposal main's file (sent) already holds."""
    conn = await _conn()
    try:
        approved = [_proposal_row(r) for r in await conn.fetch(PROPOSALS_SQL + "WHERE p.status = 'approved'")]
        done = [p["id"] for p in approved if er.held(content, p)]
        if done:
            await conn.execute("UPDATE eval_proposals SET status = 'in_main' WHERE id = ANY($1::bigint[])", done)
        return {"marked": done, "still_pending": len(approved) - len(done)}
    finally:
        await conn.close()


async def seed_pr(pr: int, ids: list) -> int:
    conn = await _conn()
    try:
        res = await conn.execute("UPDATE eval_proposals SET seed_pr = $1 WHERE id = ANY($2::bigint[]) "
                                 "AND status = 'approved'", pr, [int(i) for i in ids])
        return int(res.split()[-1])
    finally:
        await conn.close()
