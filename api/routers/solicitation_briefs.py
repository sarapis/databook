"""Briefs on upcoming technology solicitations, for the signed-in person (owner,
2026-10-08: Workspace only; docs/UPCOMING-SOLICITATIONS-PLAN.md PR 2).
modules/solicitationbriefs.py holds the rules, modules/solicitationscope.py which
solicitations are upcoming and technology.

- `GET  /solicitation-briefs`: the upcoming technology solicitations (the same list as
  /oce/digital-reform/solicitations) with whether each has a draft yet.
- `GET  /solicitation-briefs/{epin}`: one brief: the facts, the AI draft if one was
  made from these facts, what reviewers accepted of volunteers' corrections and notes
  (`annotations`), and the person's own contributions on it with their status
  (`mine`; PR 3b: they are sent through `POST /annotate/solicitation/{epin}`).
- `POST /solicitation-briefs/{epin}/draft`: make the AI draft (once per version of the
  facts; a volunteer, because it costs money).
- `GET  /solicitation-briefs/{epin}/evidence`, `POST …/evidence`, `POST …/evidence/{id}/remove`:
  the volunteer's own answers saved as evidence for the draft's checks and questions
  (PR 3a; Ask is for volunteers).

⚠ Behind a person through `gate`, never under the edge-cached `/oce/` (the briefs are
the Workspace's). ⚠ Not `/review/…`: routers/review.py owns that prefix.
"""
from __future__ import annotations

import asyncio
import datetime
import json
import logging

from fastapi import APIRouter, HTTPException, Path, Request

from modules import grounding
from modules import solicitationbriefs as sb
from modules import solicitationscope as ss
from modules import contractgrain
from modules.errfmt import exc_str
from postgrex import PostgresModelAsync
from routers.org_admin import gate

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/solicitation-briefs", tags=["Solicitation briefs"])

EPIN = r"^[0-9A-Za-z]{6,20}$"
AI_TIMEOUT_S = 25
_ensured = False
_drafting: dict = {}          # epin -> lock: one draft per solicitation at a time


async def _ensure():
    global _ensured
    if not _ensured:
        await PostgresModelAsync.execute(sb.DDL)
        for stmt in [x.strip() for x in sb.EVIDENCE_DDL.split(";") if x.strip()]:
            await PostgresModelAsync.execute(stmt)
        _ensured = True


# Briefs and their evidence are Digital Services' Opportunities task, and a draft costs a model
# call: its MEMBERS work them (docs/ACCESS-MODEL-PLAN.md §4.2), not everyone signed in (D10).
PROJECT = "digital-services"


async def _person(request: Request, role: str):
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(status_code=403, detail="this needs a signed-in person")
    if not person.may("member", project=PROJECT):
        raise HTTPException(status_code=403, detail="this is Digital Services' work: its members do it")
    return person


async def _row(epin: str) -> dict:
    """The upcoming solicitation with its classification, or 404 (not upcoming, or unknown)."""
    rows = await PostgresModelAsync.select_safe(
        f"""SELECT u.*, e.tech_relevant, e.is_license, e.license_product, e.function_category, e.rationale
              FROM ({ss.UPCOMING_SQL}) u
              LEFT JOIN solicitation_enrichment e ON e.epin = u.epin
             WHERE u.epin = $2""", [datetime.date.today(), epin])
    if not rows:
        raise HTTPException(status_code=404, detail="not an upcoming solicitation")
    r = dict(rows[0])
    for k in ("release_date", "due_date"):
        r[k] = r[k].isoformat() if r.get(k) else None
    return r


async def _context(row: dict) -> dict:
    """The deterministic facts around it: notices, possible current contracts, licence family."""
    from routers import oce
    notices = await oce._notices_for_epins([row["epin"]])
    tokens = sb.name_tokens(row.get("name") or "")
    product = (row.get("license_product") or "").strip()
    regex = "|".join(rf"\m{t}\M" for t in tokens)
    rows = await PostgresModelAsync.select_safe(
        sb.candidates_sql(contractgrain.current_sql("WHERE agency = $1"), contractgrain.VALUE),
        [row.get("agency") or "", regex, product]) or []
    contracts = sb.rank_candidates(rows, tokens, product)
    family = None
    if product:
        fam = await PostgresModelAsync.select_safe(
            """SELECT family, slug, sum(contracts)::int AS contracts FROM license_family
                WHERE NOT is_generic AND (lower(family) = lower($1) OR product_norm = lower($1)
                      OR lower(family) LIKE lower($1) || ' %')
                GROUP BY family, slug ORDER BY sum(contracts) DESC LIMIT 1""", [product]) or []
        if fam:
            family = {"family": fam[0]["family"], "slug": fam[0]["slug"], "contracts": fam[0]["contracts"]}
    return {"notices": notices, "contracts": contracts, "family": family, "tokens": tokens}


async def _cached(epin: str, sha: str):
    rows = await PostgresModelAsync.select_safe(
        "SELECT draft, removed, model, created_at FROM solicitation_brief WHERE epin = $1 AND input_sha256 = $2",
        [epin, sha])
    if not rows:
        return None
    r = rows[0]
    d = r["draft"] if isinstance(r["draft"], dict) else json.loads(r["draft"])
    return {**d, "removed": r["removed"] if isinstance(r["removed"], list) else json.loads(r["removed"] or "[]"),
            "model": r["model"], "made_at": r["created_at"].isoformat() if r.get("created_at") else None}


@router.get("", summary="Upcoming technology solicitations, for the Workspace")
async def list_briefs(request: Request):
    await _person(request, "person")
    await _ensure()
    from routers import oce
    data = await oce.get_upcoming_tech_solicitations("tech")
    if not data.get("available"):
        return data
    drafted = {r["epin"] for r in await PostgresModelAsync.select_safe(
        "SELECT DISTINCT epin FROM solicitation_brief") or []}
    return {**data, "rows": [{**r, "drafted": r["epin"] in drafted} for r in data["rows"]]}


@router.get("/{epin}", summary="One upcoming solicitation's brief: facts, and the AI draft if made")
async def get_brief(request: Request, epin: str = Path(..., pattern=EPIN)):
    person = await _person(request, "person")
    await _ensure()
    row = await _row(epin)
    ctx = await _context(row)
    sha = sb.input_hash(row, ctx)
    draft = await _cached(epin, sha)
    accepted, mine = await _annotations(epin, person.id)
    return {"solicitation": row, "context": ctx, "draft": draft, "input_sha256": sha,
            "questions": sb.questions(draft) if draft else [],
            "annotations": accepted, "mine": mine}


async def _annotations(epin: str, person_id: int):
    """Accepted corrections and notes (annotate.for_solicitation), and this person's own
    submissions on it. A failure leaves the brief whole and says so (None), at ERROR:
    it hides every reviewed correction on every brief (test_degradation_levels' rule)."""
    import asyncpg
    from modules import annotate, useridentity
    from routers import annotations as ann
    try:
        conn = await ann._conn()
    except Exception as e:  # noqa: BLE001 - the brief stands without them
        logger.error("solicitation-briefs: annotations for %s unavailable: %s", epin, exc_str(e))
        return None, None
    try:
        try:
            pool = await useridentity._accounts()
            async with pool.acquire() as acc:
                accepted = await annotate.for_solicitation(conn, epin, acc)
        except (OSError, asyncpg.PostgresError):
            # No accounts database: everyone is credited anonymously (the default).
            accepted = await annotate.for_solicitation(conn, epin, None)
        mine = [m for m in await annotate.mine(conn, person_id)
                if m["target_kind"] == "solicitation" and m["target_id"] == epin]
        return accepted, mine
    except Exception as e:  # noqa: BLE001
        logger.error("solicitation-briefs: annotations for %s unavailable: %s", epin, exc_str(e))
        return None, None
    finally:
        await conn.close()


@router.post("/{epin}/draft", summary="Make the AI draft (once per version of the facts)")
async def make_draft(request: Request, epin: str = Path(..., pattern=EPIN)):
    await _person(request, "volunteer")
    return await draft_for(epin)


async def draft_for(epin: str) -> dict:
    """Make (or read) the AI draft for one upcoming solicitation: once per version of its
    facts. Shared by the Workspace's POST and the draft-ahead job
    (draft_opportunity_briefs.py), which is how the public Opportunities entries get
    their briefs before anyone opens them (plan step 3)."""
    await _ensure()
    row = await _row(epin)
    ctx = await _context(row)
    sha = sb.input_hash(row, ctx)
    lock = _drafting.setdefault(epin, asyncio.Lock())
    async with lock:
        hit = await _cached(epin, sha)
        if hit:
            return {"draft": hit, "generated": False, "questions": sb.questions(hit)}
        try:
            d = await asyncio.wait_for(sb.draft(row, ctx, grounding.ground), timeout=AI_TIMEOUT_S)
        except Exception as e:  # noqa: BLE001 - the page shows the facts and says the draft failed
            # Nothing cached: the next request tries again.
            logger.warning("solicitation-briefs: draft for %s failed: %s", epin, exc_str(e))
            return {"draft": None, "generated": False, "unavailable": True}
        removed = d.pop("removed", [])
        await PostgresModelAsync.execute(
            """INSERT INTO solicitation_brief (epin, input_sha256, draft, removed, model, prompt_version)
               VALUES ($1, $2, $3::jsonb, $4::jsonb, $5, $6) ON CONFLICT (epin, input_sha256) DO NOTHING""",
            [epin, sha, json.dumps(d), json.dumps(removed), sb.MODEL, sb.PROMPT_VERSION])
        logger.info("solicitation-briefs: draft made for %s (%d sentence(s) removed by the grounding check)",
                    epin, len(removed))
        made = await _cached(epin, sha)
        return {"draft": made, "generated": True, "questions": sb.questions(made)}


# ── research: evidence (PR 3a) ──────────────────────────────────────────────

from pydantic import BaseModel, Field  # noqa: E402


class EvidenceIn(BaseModel):
    record_id: int = Field(..., ge=1, le=2_147_483_647)
    question_id: str = Field(..., min_length=3, max_length=40, pattern=r"^s-[0-9a-f]{6,32}$")


async def _evidence(person_id: int, epin: str) -> list:
    rows = await PostgresModelAsync.select_safe(
        """SELECT e.id, e.question_id, e.question_text, e.answer_record_id, e.saved_at,
                  a.question AS answer_question
             FROM solicitation_evidence e
             LEFT JOIN answer_record a ON a.id = e.answer_record_id
            WHERE e.person_id = $1 AND e.epin = $2 AND e.removed_at IS NULL
            ORDER BY e.saved_at""", [person_id, epin]) or []
    return [{"id": r["id"], "question_id": r["question_id"], "question_text": r["question_text"],
             "record_id": r["answer_record_id"], "answer_question": r["answer_question"],
             "saved_at": r["saved_at"].isoformat()} for r in rows]


async def evidence_of(conn, person_id: int, limit: int) -> list:
    """The person's own saved evidence on any solicitation, newest first: the /my dashboard's
    activity (routers/review.py). ⚠ Read here, by the store's owner, never around it
    (test_opportunities_workspace.py)."""
    if not await conn.fetchval("SELECT to_regclass('solicitation_evidence') IS NOT NULL"):
        return []
    return [dict(r) for r in await conn.fetch(
        """SELECT epin, question_text, saved_at FROM solicitation_evidence
            WHERE person_id = $1 AND removed_at IS NULL
            ORDER BY saved_at DESC LIMIT $2""", person_id, limit)]


@router.get("/{epin}/evidence", summary="Your saved evidence for this solicitation")
async def list_evidence(request: Request, epin: str = Path(..., pattern=EPIN)):
    person = await _person(request, "volunteer")
    await _ensure()
    return {"evidence": await _evidence(person.id, epin)}


@router.post("/{epin}/evidence", summary="Save one of your own Ask answers as evidence for a check or question")
async def save_evidence(body: EvidenceIn, request: Request, epin: str = Path(..., pattern=EPIN)):
    person = await _person(request, "volunteer")
    await _ensure()
    from routers import answers
    await answers._ensure()
    own = await PostgresModelAsync.select_safe(
        "SELECT id FROM answer_record WHERE id = $1 AND person_id = $2", [body.record_id, person.id])
    if not own:
        # Someone else's answer reads exactly like a missing one.
        raise HTTPException(status_code=404, detail="no such answer")
    # The question must be one a draft of THIS solicitation asked (any version of it:
    # evidence outlives a redraft, keyed on the question's own text).
    drafts = await PostgresModelAsync.select_safe(
        "SELECT draft FROM solicitation_brief WHERE epin = $1 ORDER BY created_at DESC", [epin]) or []
    q = None
    for d in drafts:
        dd = d["draft"] if isinstance(d["draft"], dict) else json.loads(d["draft"])
        q = next((x for x in sb.questions(dd) if x["id"] == body.question_id), None)
        if q:
            break
    if q is None:
        raise HTTPException(status_code=404, detail="no such question for this solicitation")
    await PostgresModelAsync.execute(
        """INSERT INTO solicitation_evidence (person_id, epin, question_id, question_text, answer_record_id)
           VALUES ($1, $2, $3, $4, $5) ON CONFLICT DO NOTHING""",
        [person.id, epin, q["id"], q["text"], body.record_id])
    return {"evidence": await _evidence(person.id, epin)}


@router.post("/{epin}/evidence/{evidence_id}/remove", summary="Remove a piece of your evidence")
async def remove_evidence(request: Request, epin: str = Path(..., pattern=EPIN),
                          evidence_id: int = Path(..., ge=1, le=2_147_483_647)):
    person = await _person(request, "volunteer")
    await _ensure()
    rows = await PostgresModelAsync.select_safe(
        """UPDATE solicitation_evidence SET removed_at = now()
            WHERE id = $1 AND person_id = $2 AND epin = $3 AND removed_at IS NULL RETURNING id""",
        [evidence_id, person.id, epin])
    if not rows:
        raise HTTPException(status_code=404, detail="no such evidence")
    return {"evidence": await _evidence(person.id, epin)}
