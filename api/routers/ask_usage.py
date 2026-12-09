"""Ask Databook usage, for admins (/admin/ask-usage): who asks, what it costs, what was refused.

    GET /restricted/ask-usage                 totals, weeks, days, people, refusals, feedback,
                                              the public site assistants by project
    GET /restricted/ask-usage/people/{id}     one person: their conversations turn by turn
                                              (refused turns included), tickets, ratings

⚠ PRIVATE: people's questions and answers (answer_record.visibility = 'private', every
conversation). Admins only, twice: the app's route carries workspace:admin and every endpoint
here checks the signed-in person's admin grant itself (org_admin.person_gate, no legacy path).
Off the edge-cached /oce/ prefix; every response is no-store.

WHO IS COUNTED, by person id on ask_usage (the one table every question is debited on):
  - the health-check PROBE: scripts/ask-health.sh asks as TEST_PERSON (ASK_HEALTH_PERSON,
    999001), 16 questions a day, and deletes its tickets, answers and conversations after each
    run, so ask_usage is its only trace. Shown on its own line; never in "real use".
  - TEST ids: any other id from TEST_FLOOR up (999004-999013 were the launch's test runs,
    2026-10-06). No account holds one (accounts.person ids are small). Never in "real use".
  - PEOPLE: everyone else, i.e. real use of the signed-in chat.
  - PUBLIC: the project sites' assistants (ask_public_usage). ⚠ A signed-out question is counted
    on TWO rows, its device's and its IP's (the IP row carries no cost; COUNT_PUBLIC_SQL), so
    questions are summed over `person:` and `device:` rows only: summing every row counts it twice.

A refused (out_of_scope) turn files no answer_record: its question is kept only in the
conversation's transcript, so refusals are read from there. A ticket names no conversation,
so a person's tickets are listed beside their conversations, not joined to them.

Names come from the accounts database (person.display_name: the api's GRANT SELECT ON person,
migration 2026_10_01); a person with no account row is shown by number.
"""
from __future__ import annotations

import datetime
import json
import logging
import os
from typing import Optional

from fastapi import APIRouter, HTTPException, Path, Request
from fastapi.responses import JSONResponse

from modules.errfmt import exc_str
from routers import ask
from routers import ask_feedback

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/restricted/ask-usage", tags=["Ask Databook (admin)"])
NO_STORE = {"Cache-Control": "no-store, private"}

PROBE_PERSON = int(os.environ.get("ASK_HEALTH_PERSON", "999001"))   # scripts/ask-health.sh TEST_PERSON
TEST_FLOOR = 999000          # synthetic ids: no account holds one
WEEKS = 26                   # weeks listed
DAYS = 30                    # days listed
LIST_LIMIT = 500             # rows of any one list
TEXT_CHARS = 4000            # characters of one answer in the drill-in

# $1 the probe's id, $2 the test floor. "people" = real use.
WHO_SQL = "CASE WHEN person_id = $1 THEN 'probe' WHEN person_id >= $2 THEN 'test' ELSE 'people' END"

# Every question and its cost, one row per (who, day): the signed-in chat by who, and the
# public assistants on their person:/device: rows (never ip:, which repeats a device's question).
USAGE_CTE = f"""
WITH u AS (
    SELECT {WHO_SQL} AS who, day, questions, cost_usd FROM ask_usage
    UNION ALL
    SELECT 'public', day, questions, cost_usd FROM ask_public_usage WHERE subject NOT LIKE 'ip:%'
)"""

# $3 today (New York).
TOTALS_SQL = USAGE_CTE + """
SELECT who,
       coalesce(sum(questions), 0)::int AS questions,
       coalesce(sum(cost_usd), 0)::float8 AS cost_usd,
       coalesce(sum(questions) FILTER (WHERE day > $3::date - 7), 0)::int AS questions_7d,
       coalesce(sum(cost_usd) FILTER (WHERE day > $3::date - 7), 0)::float8 AS cost_7d,
       coalesce(sum(questions) FILTER (WHERE day > $3::date - 30), 0)::int AS questions_30d,
       coalesce(sum(cost_usd) FILTER (WHERE day > $3::date - 30), 0)::float8 AS cost_30d,
       min(day) AS first_day, max(day) AS last_day
FROM u GROUP BY who
"""

# $3 the first day listed. Weeks start on Monday.
WEEKS_SQL = USAGE_CTE + """
SELECT date_trunc('week', day)::date AS period, who,
       sum(questions)::int AS questions, sum(cost_usd)::float8 AS cost_usd
FROM u WHERE day >= $3 GROUP BY 1, 2 ORDER BY 1 DESC
"""
DAYS_SQL = USAGE_CTE + """
SELECT day AS period, who, sum(questions)::int AS questions, sum(cost_usd)::float8 AS cost_usd
FROM u WHERE day >= $3 GROUP BY 1, 2 ORDER BY 1 DESC
"""

# Everyone who asked (probe and test ids included, each marked), with their conversations and
# their own public-assistant questions. $1 the probe, $2 the test floor.
PEOPLE_SQL = f"""
WITH u AS (
    SELECT person_id, sum(questions)::int AS questions, sum(cost_usd)::float8 AS cost_usd,
           min(day) AS first_day, max(day) AS last_day, count(*)::int AS days
    FROM ask_usage GROUP BY person_id
), p AS (
    SELECT substr(subject, 8)::bigint AS person_id, sum(questions)::int AS public_questions,
           sum(cost_usd)::float8 AS public_cost_usd, min(day) AS public_first, max(day) AS public_last
    FROM ask_public_usage WHERE subject ~ '^person:[0-9]{{1,18}}$' GROUP BY 1
), c AS (
    SELECT person_id, count(*)::int AS conversations, coalesce(sum(turns), 0)::int AS turns
    FROM ask_conversation GROUP BY person_id
), r AS (
    SELECT person_id, count(*)::int AS refused FROM ask_ticket
    WHERE outcome = 'out_of_scope' AND person_id IS NOT NULL GROUP BY person_id
), f AS (
    SELECT person_id, count(*)::int AS ratings FROM ask_feedback GROUP BY person_id
)
SELECT ids.person_id, {WHO_SQL} AS who,
       coalesce(u.questions, 0) AS questions, coalesce(u.cost_usd, 0) AS cost_usd, u.days,
       coalesce(p.public_questions, 0) AS public_questions, coalesce(p.public_cost_usd, 0) AS public_cost_usd,
       least(u.first_day, p.public_first) AS first_day, greatest(u.last_day, p.public_last) AS last_day,
       coalesce(c.conversations, 0) AS conversations, coalesce(c.turns, 0) AS turns,
       coalesce(r.refused, 0) AS refused, coalesce(f.ratings, 0) AS ratings
FROM (SELECT person_id FROM u UNION SELECT person_id FROM p) ids
LEFT JOIN u USING (person_id) LEFT JOIN p USING (person_id) LEFT JOIN c USING (person_id)
LEFT JOIN r USING (person_id) LEFT JOIN f USING (person_id)
ORDER BY ({WHO_SQL} = 'people') DESC, greatest(u.last_day, p.public_last) DESC NULLS LAST, ids.person_id
LIMIT {LIST_LIMIT}
"""

# Refused turns, from the transcripts (the only place their question is kept). $1 the probe.
REFUSALS_SQL = f"""
SELECT c.person_id, c.id AS conversation_id, c.project, (e->>'turn')::int AS turn,
       e->>'question' AS question, e->>'at' AS at
FROM ask_conversation c, jsonb_array_elements(c.transcript) e
WHERE c.person_id <> $1 AND jsonb_typeof(e) = 'object' AND (e->>'out_of_scope') = 'true'
ORDER BY e->>'at' DESC NULLS LAST LIMIT {LIST_LIMIT}
"""
# Refusals by where they happened, from the tickets (public ones keep no question). $1 the probe.
REFUSAL_COUNTS_SQL = """
SELECT mode, coalesce(project, '') AS project, count(*)::int AS refused
FROM ask_ticket WHERE outcome = 'out_of_scope' AND person_id IS DISTINCT FROM $1
GROUP BY 1, 2 ORDER BY 3 DESC
"""

FEEDBACK_SQL = f"""
SELECT id, person_id, kind, conversation_id, turn, artifact_id, artifact_version, rating, reasons,
       comment, status, created_at, snapshot->>'question' AS question, snapshot->>'title' AS title
FROM ask_feedback ORDER BY created_at DESC LIMIT {LIST_LIMIT}
"""

# The project sites' assistants, from their tickets (a ticket survives; usage rows are per day).
PUBLIC_PROJECTS_SQL = """
SELECT coalesce(project, '') AS project, count(*)::int AS tickets,
       count(*) FILTER (WHERE outcome = 'answered')::int AS answered,
       count(*) FILTER (WHERE outcome = 'out_of_scope')::int AS refused,
       count(*) FILTER (WHERE outcome IS NOT NULL AND outcome NOT IN ('answered', 'out_of_scope'))::int AS other,
       count(*) FILTER (WHERE person_id IS NOT NULL)::int AS signed_in,
       coalesce(sum(cost_usd), 0)::float8 AS cost_usd,
       min(created_at) AS first_at, max(created_at) AS last_at
FROM ask_ticket WHERE mode = 'public' AND redeemed_at IS NOT NULL GROUP BY 1 ORDER BY 2 DESC
"""
PUBLIC_QUESTIONS_SQL = f"""
SELECT t.id, coalesce(t.project, '') AS project, t.person_id, t.outcome, t.cost_usd::float8 AS cost_usd,
       t.created_at, a.question
FROM ask_ticket t LEFT JOIN answer_record a ON a.id = t.record_id
WHERE t.mode = 'public' AND t.redeemed_at IS NOT NULL ORDER BY t.created_at DESC LIMIT {LIST_LIMIT}
"""

# One person.
PERSON_CONVERSATIONS_SQL = f"""
SELECT id, title, project, model, created_at, updated_at, archived_at, artifact_id, turns, transcript
FROM ask_conversation WHERE person_id = $1 ORDER BY updated_at DESC LIMIT {LIST_LIMIT}
"""
PERSON_ANSWERS_SQL = """
SELECT id, conversation_id, turn, cost_usd::float8 AS cost_usd, model, visibility, client
FROM answer_record WHERE person_id = $1
"""
PERSON_TICKETS_SQL = f"""
SELECT id, mode, project, created_at, redeemed_at, settled_at, outcome, cost_usd::float8 AS cost_usd,
       tools, web, refunded, record_id
FROM ask_ticket WHERE person_id = $1 AND redeemed_at IS NOT NULL ORDER BY created_at DESC LIMIT {LIST_LIMIT}
"""
PERSON_USAGE_SQL = """
SELECT day, questions, cost_usd::float8 AS cost_usd FROM ask_usage WHERE person_id = $1 ORDER BY day DESC
"""
PERSON_FEEDBACK_SQL = f"""
SELECT id, kind, conversation_id, turn, artifact_id, artifact_version, rating, reasons, comment, status,
       created_at FROM ask_feedback WHERE person_id = $1 ORDER BY created_at DESC LIMIT {LIST_LIMIT}
"""

NAMES_SQL = "SELECT id, display_name FROM person WHERE id = ANY($1::bigint[])"


def _iso(v):
    return v.isoformat() if isinstance(v, (datetime.date, datetime.datetime)) else v


def _row(r) -> dict:
    return {k: _iso(v) for k, v in dict(r).items()}


def _transcript(raw) -> list:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return []
    return [e for e in raw or [] if isinstance(e, dict)]


def real_use(totals: dict) -> dict:
    """What people asked: the signed-in chat's real people plus the public assistants. The
    probe and the test ids are never in it."""
    keys = ("questions", "cost_usd", "questions_7d", "cost_7d", "questions_30d", "cost_30d")
    return {k: sum((totals.get(w) or {}).get(k, 0) or 0 for w in ("people", "public")) for k in keys}


def _series(rows) -> list:
    """{period, people, public, test, probe: {questions, cost_usd}}, newest first."""
    out: dict = {}
    for r in rows:
        p = out.setdefault(_iso(r["period"]), {"period": _iso(r["period"])})
        p[r["who"]] = {"questions": r["questions"] or 0, "cost_usd": r["cost_usd"] or 0.0}
    return sorted(out.values(), key=lambda p: p["period"], reverse=True)


async def summary(conn, day: datetime.date) -> dict:
    """Everything the usage page shows but the drill-in, from one connection."""
    totals = {r["who"]: _row(r) for r in await conn.fetch(TOTALS_SQL, PROBE_PERSON, TEST_FLOOR, day)}
    for who in ("people", "public", "test", "probe"):
        totals.setdefault(who, {"who": who, "questions": 0, "cost_usd": 0.0, "questions_7d": 0, "cost_7d": 0.0,
                                "questions_30d": 0, "cost_30d": 0.0, "first_day": None, "last_day": None})
    weeks_from = day - datetime.timedelta(days=day.weekday() + 7 * (WEEKS - 1))
    days_from = day - datetime.timedelta(days=DAYS - 1)
    raw = {w: totals[w] for w in totals}
    return {
        "day": day.isoformat(),
        "probe_person": PROBE_PERSON,
        "test_floor": TEST_FLOOR,
        "totals": raw,
        "real_use": real_use(raw),
        "all": {k: sum((raw[w].get(k) or 0) for w in raw) for k in ("questions", "cost_usd")},
        "weeks": _series(await conn.fetch(WEEKS_SQL, PROBE_PERSON, TEST_FLOOR, weeks_from)),
        "days": _series(await conn.fetch(DAYS_SQL, PROBE_PERSON, TEST_FLOOR, days_from)),
        "people": [_row(r) for r in await conn.fetch(PEOPLE_SQL, PROBE_PERSON, TEST_FLOOR)],
        "refusals": [_row(r) for r in await conn.fetch(REFUSALS_SQL, PROBE_PERSON)],
        "refusal_counts": [_row(r) for r in await conn.fetch(REFUSAL_COUNTS_SQL, PROBE_PERSON)],
        "feedback": [dict(_row(r), reasons=list(r["reasons"] or [])) for r in await conn.fetch(FEEDBACK_SQL)],
        "public_projects": [_row(r) for r in await conn.fetch(PUBLIC_PROJECTS_SQL)],
        "public_questions": [_row(r) for r in await conn.fetch(PUBLIC_QUESTIONS_SQL)],
    }


async def person_detail(conn, person_id: int) -> dict:
    """One person's conversations (every turn as they saw it, a refused one included, with its
    answer's cost), tickets, days and ratings."""
    answers = {(r["conversation_id"], r["turn"]): r for r in await conn.fetch(PERSON_ANSWERS_SQL, person_id)
               if r["conversation_id"]}
    by_id = {r["id"]: r for r in answers.values()}
    conversations = []
    for c in await conn.fetch(PERSON_CONVERSATIONS_SQL, person_id):
        turns = []
        for e in _transcript(c["transcript"]):
            rec = by_id.get(e.get("record_id")) or answers.get((c["id"], e.get("turn")))
            turns.append({
                "turn": e.get("turn"), "at": e.get("at"),
                "question": str(e.get("question") or ""),
                "answer": str(e.get("answer") or "")[:TEXT_CHARS],
                "answer_chars": len(str(e.get("answer") or "")),
                "tools": [str(t)[:80] for t in e.get("tools") or [] if t][:50],
                "out_of_scope": bool(e.get("out_of_scope")),
                "limited": bool(e.get("limited")),
                "record_id": e.get("record_id"),
                "cost_usd": rec["cost_usd"] if rec else None,
                "model": rec["model"] if rec else None,
            })
        conversations.append({k: _iso(c[k]) for k in ("id", "title", "project", "model", "created_at", "updated_at",
                                                       "archived_at", "artifact_id", "turns")} | {"transcript": turns})
    return {
        "person_id": person_id,
        "who": "probe" if person_id == PROBE_PERSON else "test" if person_id >= TEST_FLOOR else "people",
        "conversations": conversations,
        "tickets": [dict(_row(r), tools=list(r["tools"] or [])) for r in await conn.fetch(PERSON_TICKETS_SQL, person_id)],
        "usage": [_row(r) for r in await conn.fetch(PERSON_USAGE_SQL, person_id)],
        "feedback": [dict(_row(r), reasons=list(r["reasons"] or [])) for r in await conn.fetch(PERSON_FEEDBACK_SQL, person_id)],
    }


async def names(ids) -> Optional[dict]:
    """{person id: display name} from the accounts database; None when it cannot be read
    (the page then shows numbers and says so)."""
    ids = sorted({int(i) for i in ids if i is not None and int(i) < TEST_FLOOR})
    if not ids:
        return {}
    try:
        from modules import useridentity
        pool = await useridentity._accounts()
        async with pool.acquire() as acc:
            rows = await acc.fetch(NAMES_SQL, ids)
        return {int(r["id"]): (r["display_name"] or "").strip()[:200] for r in rows}
    except Exception as e:  # noqa: BLE001 - names are a label: the figures stand without them
        logger.warning("ask usage: names unavailable: %s", exc_str(e))
        return None


def _ok(body: dict) -> JSONResponse:
    return JSONResponse(body, headers=NO_STORE)


async def _admin(request: Request):
    from routers.org_admin import person_gate
    _, person = await person_gate(request, "admin")
    return person


async def _conn():
    """The ask tables and ask_feedback made sure of, then a connection."""
    await ask._ensure()
    return await ask_feedback._conn()


@router.get("", summary="Admins: Ask Databook usage, cost, refusals and feedback")
async def usage(request: Request):
    await _admin(request)
    conn = await _conn()
    try:
        body = await summary(conn, ask.today())
    finally:
        await conn.close()
    ids = [p["person_id"] for p in body["people"]] + [f["person_id"] for f in body["feedback"]] \
        + [r["person_id"] for r in body["refusals"]] + [q["person_id"] for q in body["public_questions"]]
    body["names"] = await names(ids)
    return _ok(body)


@router.get("/people/{person_id}", summary="Admins: one person's Ask conversations, tickets and ratings")
async def person(request: Request, person_id: int = Path(..., ge=1, le=9_000_000_000_000)):
    await _admin(request)
    conn = await _conn()
    try:
        body = await person_detail(conn, person_id)
    finally:
        await conn.close()
    if not (body["conversations"] or body["tickets"] or body["usage"] or body["feedback"]):
        raise HTTPException(status_code=404, detail="no Ask use by this person", headers=NO_STORE)
    got = await names([person_id])
    body["name"] = (got or {}).get(person_id)
    body["names_available"] = got is not None
    return _ok(body)
