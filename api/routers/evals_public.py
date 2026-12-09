"""The PUBLIC Ask Databook evals: what the Databook Maintenance site's Evals and Test
questions pages read (docs/PROJECT-SITE-DATABOOK-MAINTENANCE.md P2; owner M2, M6-M8).

Read-only, no credential, edge-cacheable (/oce/). Every rule about what may be shown is
modules/evalpublic's: only runs marked public, verdicts after review with no names, the
chat's answers to TEST questions. It reads only `eval_*` tables and the test set, never
`answer_record`, `ask_conversation` or a ticket (test_public_evals.py).
"""
from __future__ import annotations

import logging
import os
import sys

from fastapi import APIRouter, HTTPException, Path

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules"))

try:
    import evalpublic as ep
    import evalreview as er
except ImportError:                                     # pragma: no cover
    from modules import evalpublic as ep
    from modules import evalreview as er

from routers.evals import _conn, test_set_text

router = APIRouter(prefix="/oce/evals", tags=["Ask Databook evals (public)"])
logger = logging.getLogger(__name__)


@router.get("/public", summary="The public eval runs, newest first, each with its figures after review")
async def public_runs():
    conn = await _conn()
    try:
        runs = await conn.fetch(ep.PUBLIC_RUNS_SQL)
        results = await conn.fetch(ep.PUBLIC_RESULTS_SQL)
    finally:
        await conn.close()
    # How many questions the test set holds now: the site's Home states it (a run may
    # have asked fewer, e.g. the Digital Services scope).
    return {"runs": [{k: r[k] for k in ep.RUN_FIELDS} for r in ep.runs_payload(runs, results)],
            "test_questions": sum(1 for q in er.parse(test_set_text()) if q.get("id"))}


@router.get("/public/questions", summary="Every test question, with its verdict after review in each public run")
async def public_questions():
    conn = await _conn()
    try:
        runs = await conn.fetch(ep.PUBLIC_RUNS_SQL)
        results = await conn.fetch(ep.PUBLIC_RESULTS_SQL)
        changes = await conn.fetch(ep.PUBLIC_CHANGES_SQL)
    finally:
        await conn.close()
    shaped = ep.runs_payload(runs, results)
    qs = ep.questions_payload(er.parse(test_set_text()), shaped, results, changes)
    return {"runs": [{k: r[k] for k in ep.RUN_FIELDS} for r in shaped],
            "questions": [{k: q[k] for k in ep.QUESTION_FIELDS} for q in qs]}


@router.get("/public/questions/{qid}", summary="One test question, and the chat's answer to it in each public run")
async def public_question(qid: str = Path(..., pattern=r"^[A-Z][0-9]{2,3}$")):
    row = next((q for q in er.parse(test_set_text()) if q.get("id") == qid), None)
    if row is None:
        raise HTTPException(404, "no such test question")
    conn = await _conn()
    try:
        runs = await conn.fetch(ep.PUBLIC_RUNS_SQL)
        results = await conn.fetch(ep.PUBLIC_RESULTS_SQL)
        changes = await conn.fetch(ep.PUBLIC_CHANGES_SQL)
        answers = await conn.fetch(ep.PUBLIC_ANSWERS_SQL, qid)
    finally:
        await conn.close()
    shaped = ep.runs_payload(runs, results)
    q = ep.questions_payload([row], shaped, results, [c for c in changes if c["qid"] == qid])[0]
    return {"runs": [{k: r[k] for k in ep.RUN_FIELDS} for r in shaped],
            "question": {k: q[k] for k in ep.QUESTION_FIELDS},
            "answers": [{k: a[k] for k in ep.RESULT_FIELDS} for a in ep.answers_payload(answers)]}
