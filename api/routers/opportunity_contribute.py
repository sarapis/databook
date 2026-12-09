""""Add to this entry": ONE contribution flow on an Opportunities entry, for ANY signed-in
person (owner ruling 3; docs/OPPORTUNITIES-PLAN.md §4.2, §5 step 4).

- `GET  /opportunity-contribute/{kind}/{id}`: what this person may add here (the form's
  options: the facts they may correct, the roles, whether the product has an AI-coding
  proposal to confirm, whether they are trusted for each part).
- `POST /opportunity-contribute/{kind}/{id}`: one contribution, `action` one of
    evidence    a sourced note on the contract or solicitation (annotate, field note);
    correct     a fact: the current contract (an upcoming solicitation), the contract that
                replaced it (a renewal), or the category (annotate). An accepted current
                contract goes into `opportunity_link` as REVIEWED (annotate.decide);
    review      a short review of the entry (annotate, target 'opportunity');
    context     context written as a role (annotate, target 'opportunity'; #881's
                pattern: shown with the role, never the name; NEVER trusted: always moderated);
    suggest     an open-source replacement, filed at the entry's product line or
                publisher by assessmentunit.suggest_candidate (never a publisher with
                several lines), into the license-replacements queue;
    assess      confirm or correct the AI-coding proposal for the entry's unit, through
                #942's task store (taskanswers on queue `ai-coding`).

EVERY contribution is MODERATED before it appears, unless the person is TRUSTED for that
part (the existing trust model: published at once, 1 in 10 spot-checked). Each keeps its
source, its author (person id; public credit per their setting) and its date.

⚠ Behind a person through `gate`, never under the edge-cached `/oce/`. The entry is read
from the one list (routers/opportunities.entries), so a unit is never taken from input.
"""
from __future__ import annotations

import logging

import asyncpg
from fastapi import APIRouter, Body, HTTPException, Path, Request

from modules import annotate, assessmentunit as au, dbcreds, reviewqueue as rq, taskanswers as ta
from modules.errfmt import exc_str
from config import Config
from routers.org_admin import gate

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/opportunity-contribute", tags=["Opportunities"])

KIND = r"^(renewal|upcoming)$"
EID = r"^[A-Za-z0-9][A-Za-z0-9\-_.]{2,63}$"
ACTIONS = ("evidence", "correct", "review", "context", "suggest", "assess")
SUGGEST_QUEUE = "license-replacements"
AI_QUEUE = "ai-coding"


async def _person(request: Request):
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(status_code=403, detail="adding to an entry needs a signed-in person")
    return person


async def _entry(kind: str, eid: str) -> dict:
    from routers import opportunities as ro
    data = await ro.entries()
    e = next((x for x in data["entries"] if x["kind"] == kind and x["id"] == eid), None)
    if e is None:
        raise HTTPException(status_code=404, detail="not an entry of the Opportunities list")
    return e


def _own_target(kind: str, eid: str) -> str:
    """The annotation target of the event itself: its contract or its solicitation."""
    return "contract" if kind == "renewal" else "solicitation"


def _fields(kind: str) -> list:
    """The facts a person may correct on this kind of entry."""
    return ["current_contract", "category"] if kind == "upcoming" else ["successor", "category"]


def _ai_unit(e: dict):
    """The ai-coding queue's item id for the entry's unit, when the unit has an UNREVIEWED
    AI proposal to confirm or correct (the queue's own items); else None."""
    ac = e.get("ai_coding") or {}
    if ac.get("provenance") != "ai":
        return None
    return ac.get("product_line") if ac.get("unit") == au.LINE else (e.get("product") or {}).get("publisher")


def _trusted_queue(person, name: str) -> bool:
    from routers import review as rv
    q = rq.REGISTRY.get(name)
    return bool(q) and rv._trusted(person, q)


@router.get("/{kind}/{eid}", summary="What this person may add to an Opportunities entry")
async def options(request: Request, kind: str = Path(..., pattern=KIND), eid: str = Path(..., pattern=EID)):
    person = await _person(request)
    e = await _entry(kind, eid)
    prod = e.get("product") or {}
    return {
        "entry": {"kind": kind, "id": eid, "title": e.get("title"), "product": prod,
                  "ai_proposal": e.get("ai_coding") if _ai_unit(e) else None},
        "fields": _fields(kind), "categories": list(annotate.CATEGORIES),
        "not_digital": annotate.NOT_DIGITAL, "new_purchase": annotate.NEW_PURCHASE,
        "roles": list(annotate.SUBMITTER_ROLES),
        "assessments": list(rq.AiCodingQueue.AMENDS),
        # ruling 5: a suggestion files at a known line or a one-line publisher only
        "can_suggest": prod.get("status") == "line",
        "can_assess": _ai_unit(e) is not None,
        "trusted": {"facts": annotate.trusted_for(person, _own_target(kind, eid)),
                    "review": annotate.trusted_for(person, "opportunity"),
                    "context": False,
                    "suggest": _trusted_queue(person, SUGGEST_QUEUE),
                    "assess": _trusted_queue(person, AI_QUEUE)},
    }


@router.post("/{kind}/{eid}", summary="Add one contribution to an Opportunities entry")
async def contribute(request: Request, kind: str = Path(..., pattern=KIND), eid: str = Path(..., pattern=EID),
                     payload: dict = Body(...)):
    person = await _person(request)
    action = (payload.get("action") or "").strip()
    if action not in ACTIONS:
        raise HTTPException(400, f"choose what you are adding: one of {', '.join(ACTIONS)}")
    e = await _entry(kind, eid)
    conn = await asyncpg.connect(**dbcreds.settings(Config.db))
    try:
        if action in ("evidence", "correct", "review", "context"):
            out = await _annotation(conn, person, kind, eid, action, payload)
        elif action == "suggest":
            out = await _suggest(conn, person, e, payload)
        else:
            out = await _assess(conn, person, e, payload)
    except (annotate.Invalid, ta.Invalid, ValueError) as exc:
        raise HTTPException(429 if "an hour" in str(exc) else 400, str(exc))
    except annotate.RateLimited as exc:
        raise HTTPException(429, str(exc))
    finally:
        await conn.close()
    if out.get("trusted"):
        _refresh()
    return {"ok": True, "action": action, "kind": kind, "id": eid, "submission": out}


async def _annotation(conn, person, kind, eid, action, payload) -> dict:
    if action in ("review", "context"):
        target_kind, target_id = "opportunity", f"{kind}:{eid}"
        value = annotate.OPPORTUNITY_REVIEW if action == "review" else (payload.get("role") or "")
        if action == "context" and value not in annotate.SUBMITTER_ROLES:
            raise annotate.Invalid(f"say who you are writing as: one of {', '.join(annotate.SUBMITTER_ROLES)}")
        field = "note"
        # Context is NEVER trusted (#881): a reviewer reads every one before it shows.
        trusted = action == "review" and annotate.trusted_for(person, target_kind)
    else:
        target_kind, target_id = _own_target(kind, eid), eid
        field = "note" if action == "evidence" else (payload.get("field") or "")
        if action == "correct" and field not in _fields(kind):
            raise annotate.Invalid(f"on this entry you may correct: {', '.join(_fields(kind))}")
        value = payload.get("value") if action == "correct" else None
        trusted = annotate.trusted_for(person, target_kind)
    res = await annotate.submit(conn, person.id, target_id, field,
                                {"value": value, "body": payload.get("body") or "",
                                 "source_url": payload.get("source_url") or ""},
                                target_kind=target_kind, trusted=trusted)
    return {"id": res["id"], "status": res["status"], "trusted": bool(res["trusted"]),
            "store": "annotation", "target_kind": target_kind, "field": field}


async def _suggest(conn, person, e, payload) -> dict:
    """assessmentunit.suggest_candidate files it at the ENTRY's unit (taken from the list,
    never from input); a trusted person's suggestion is accepted at once through the
    queue's own decision (taskanswers.count_directly: spot-checked like every trusted
    answer), else it waits in the license-replacements queue."""
    prod = e.get("product") or {}
    if prod.get("status") != "line":
        raise ValueError("this entry's product line is not known, so a suggestion has nowhere to be filed")
    got = await au.suggest_candidate(
        conn, candidate=payload.get("candidate") or "", url=payload.get("url") or "",
        why=payload.get("why") or "", author=f"person:{person.id}",
        product_line=prod.get("product_line") or "", publisher=prod.get("publisher") or "",
        confidence=payload.get("confidence") or "partial", licence=payload.get("licence") or "")
    trusted = _trusted_queue(person, SUGGEST_QUEUE)
    if trusted:
        await ta.count_directly(conn, SUGGEST_QUEUE, got["item_id"], person.id, rq.ACCEPT, None,
                                (payload.get("why") or "").strip()[:2000], payload.get("url") or "",
                                record=rq.record, make_decision=rq.Decision)
    return {"status": "accepted" if trusted else "pending", "trusted": trusted, "store": "candidate",
            "item_id": got["item_id"], "unit": got["unit"], "publisher": got["publisher"],
            "product_line": got["product_line"]}


async def _assess(conn, person, e, payload) -> dict:
    """Confirm or correct the unit's AI-coding proposal through #942's task store: the
    ai-coding queue's own item, verbs and values (AiCodingQueue.AMENDS)."""
    item_id = _ai_unit(e)
    if not item_id:
        raise ValueError("this product has no AI-coding proposal to confirm or correct yet")
    q = rq.REGISTRY[AI_QUEUE]
    choice = (payload.get("assessment") or "").strip()
    verb, value = (rq.ACCEPT, None) if choice == "accept" else (rq.AMEND, choice)
    if verb == rq.AMEND and choice not in rq.AiCodingQueue.AMENDS:
        raise ValueError(f"choose one of: accept, {', '.join(rq.AiCodingQueue.AMENDS)}")
    items = {i.item_id for i in await q.fetch(conn, limit=10000)}
    if item_id not in items:
        raise ValueError("this product's AI-coding proposal is already decided")
    raw = (payload.get("source_url") or "").strip()
    source = rq.clean_link_url(raw) if raw else ""
    if raw and not source:
        raise ValueError("the source must be an http(s) link")
    note = (payload.get("note") or "").strip()[:2000]
    trusted = _trusted_queue(person, AI_QUEUE)
    if trusted:
        res = await ta.count_directly(conn, AI_QUEUE, item_id, person.id, verb, value, note, source,
                                      record=rq.record, make_decision=rq.Decision)
    else:
        res = await ta.submit(conn, AI_QUEUE, item_id, person.id, verb, value, note, source)
    return {"id": res["id"], "status": res["status"], "trusted": trusted, "store": "task_answer",
            "item_id": item_id}


def _refresh():
    """A trusted contribution is live: the list's in-process cache and the Products payload
    are rebuilt on the next read instead of after their TTL."""
    try:
        from routers import opportunities as ro
        ro._cache.clear()
        from routers import licenses as lic
        lic.clear_cache()
    except Exception as exc:  # noqa: BLE001 - the TTLs still expire them
        logger.warning("[opportunity-contribute] caches not cleared: %s", exc_str(exc))
