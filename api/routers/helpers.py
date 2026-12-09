"""AI helpers' runtime (docs/AI-HELPERS-PLAN.md §3-5): the chat's ticket, run and settle, with a
helper named on the ticket.

  POST /helpers/{key}/ticket      a one-time ticket for one run (signed in, or signed out with
                                  Turnstile), the reader's optional fields and the run it refines
  GET  /helpers/runs/mine         the signed-in person's runs (newest first)
  POST /helpers/runs/{id}/delete  delete one of them, with its private answer record

The chat service redeems and settles a helper ticket through ask.redeem and ask.settle, which
hand it here (`redeem`, `settle`) by the ticket's mode, `helper`: the browser never names the
mode. The api, never the model, builds the cards: a suggestion that is not a real record is
dropped (modules/titlecards), and the run keeps only the codes that were.

⚠ Nothing here writes a follow, a wanted title or anything outside the run (§2): the cards'
buttons are the page's own forms, posted by the person (test_helpers.py).
"""
from __future__ import annotations

import datetime
import json
import logging
import os
import secrets
import sys
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException, Path
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.requests import Request

from postgrex import PostgresModelAsync
from routers import answers, ask

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules"))
try:
    import helpers as hm
    import titlecards as tc
except ImportError:                                     # pragma: no cover
    from modules import helpers as hm
    from modules import titlecards as tc

logger = logging.getLogger("routers.helpers")
router = APIRouter(tags=["AI helpers"])
NO_STORE = {"Cache-Control": "no-store, private"}
_ensured = False
_expired_on: Optional[datetime.date] = None


async def _ensure():
    global _ensured
    if _ensured:
        return
    await ask._ensure()
    await PostgresModelAsync.execute(hm.DDL)
    await PostgresModelAsync.execute(
        f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ask.MCP_ROLE}') THEN "
        f"REVOKE ALL ON {', '.join(hm.TABLES)} FROM {ask.MCP_ROLE}; END IF; END $$")
    left = await PostgresModelAsync.select_safe(ask.STILL_READABLE_SQL, [list(hm.TABLES), ask.MCP_ROLE])
    if left:
        raise RuntimeError(f"{ask.MCP_ROLE} can still read {[r['t'] for r in left]}")
    _ensured = True


async def expire_signed_out() -> int:
    """Decision 5: delete signed-out runs older than RETENTION_DAYS that no rating holds, and
    their private answer records. Run at most once a day per process, from the ticket path."""
    global _expired_on
    day = ask.today()
    if _expired_on == day:
        return 0
    _expired_on = day
    rated = await PostgresModelAsync.select_safe("SELECT to_regclass('ask_feedback') IS NOT NULL AS ok")
    clause = hm.EXPIRE_RATED_CLAUSE if rated and rated[0]["ok"] else ""
    gone = await PostgresModelAsync.select_safe(hm.EXPIRE_SQL.format(rated=clause), [hm.RETENTION_DAYS])
    records = [r["record_id"] for r in gone if r.get("record_id")]
    if records:
        await PostgresModelAsync.execute(hm.EXPIRE_RECORDS_SQL, [records])
    if gone:
        logger.info("helpers: %d signed-out runs past %d days deleted", len(gone), hm.RETENTION_DAYS)
    return len(gone)


# ── the ticket ──────────────────────────────────────────────────────────────

class HelperTicketIn(BaseModel):
    """What Laravel forwards. Signed out: the device cookie's id, the reader's address and the
    Turnstile token (as the front-end chat's PublicIn). `inputs`: the helper's optional fields;
    `refine_of`: the run this one refines."""
    device: Optional[str] = Field(None, pattern=ask.DEVICE_ID)
    ip: Optional[str] = Field(None, min_length=2, max_length=64)
    turnstile: Optional[str] = Field(None, min_length=1, max_length=4096)
    inputs: Optional[dict] = None
    refine_of: Optional[int] = Field(None, ge=1, le=9_000_000_000_000_000)


def _off():
    raise HTTPException(status_code=404, detail="Not Found")


async def _subjects(key: str, person, body: HelperTicketIn, day) -> dict:
    """Who this run counts against, today, and what they have left (the smaller of the device's
    and the network's when signed out)."""
    if person is not None:
        subj, ip_subj, cap = hm.subject(key, "person", person.id), None, hm.cap(key, "person")
        left, ip_left = max(0, cap - await ask._public_used(subj, day)), None
    else:
        if not body.device or not body.ip:
            raise HTTPException(status_code=400, detail="a signed-out reader needs a device and an ip")
        subj = hm.subject(key, "device", ask.subject_hash("device", body.device, day).split(":", 1)[1])
        ip_subj = hm.subject(key, "ip", ask.subject_hash("ip", body.ip, day).split(":", 1)[1])
        cap = hm.cap(key, "device")
        left = max(0, cap - await ask._public_used(subj, day))
        ip_left = max(0, hm.cap(key, "ip") - await ask._public_used(ip_subj, day))
    return {"subject": subj, "ip_subject": ip_subj, "cap": cap,
            "left": left if ip_left is None else min(left, ip_left),
            "ip_exhausted": ip_left is not None and ip_left <= 0 < left}


def _cap_message(signed_in: bool, cap: int) -> str:
    if signed_in:
        return f"You have used this {cap} times today. You can use it again tomorrow."
    return f"This device has used this {cap} times today. Sign in to use it more, or come back tomorrow."


@router.post("/helpers/{key}/ticket", summary="A one-time ticket for one AI helper run")
async def ticket(request: Request, body: HelperTicketIn, key: str = Path(..., pattern=hm.KEY)):
    h = hm.get(key)
    if h is None or not hm.signed_in_on():
        _off()
    person = await ask._public_reader(request)
    if person is None:
        if not hm.public_on() or "public" not in h["audience"]:
            return ask._refuse("sign_in", "Sign in to use this.", 403)
        if not os.environ.get("TURNSTILE_SECRET", "").strip():
            return ask._refuse("not_configured", "This is open to signed-in readers only right now.", 503)
    elif "signed_in" not in h["audience"]:
        _off()
    if not os.environ.get(ask.KEY_ENV, "").strip():
        return ask._refuse("not_configured", "This is not switched on yet.", 503)
    try:
        inputs = hm.clean_inputs(key, body.inputs)
    except ValueError as e:
        return ask._refuse("bad_input", str(e), 422)
    await _ensure()
    await expire_signed_out()
    day = ask.today()
    st = await _subjects(key, person, body, day)
    # The cheap refusals first: none of them spends the reader's Turnstile token.
    spent = await ask._spent_today(day)
    ceiling = ask.daily_ceiling_usd()
    if spent >= ceiling:
        ask._ceiling_hit(day, spent)
        return ask._refuse("ceiling_reached", "This has reached today's limit. It opens again tomorrow.")
    helper_spent = await PostgresModelAsync.select_safe(hm.HELPER_SPENT_SQL, [day])
    if helper_spent and float(helper_spent[0]["spent"]) >= hm.ceiling_share() * ceiling:
        return ask._refuse("ceiling_reached", "This has reached today's limit. It opens again tomorrow.")
    if st["ip_exhausted"]:
        return ask._refuse("ip_exhausted", "Many runs have come from this network today. "
                                           "Sign in to use it more, or come back tomorrow.")
    if st["left"] <= 0:
        return ask._refuse("quota_exhausted", _cap_message(person is not None, st["cap"]))
    if body.refine_of is not None:
        prior = await PostgresModelAsync.select_safe(
            hm.OWN_RUN_SQL, [body.refine_of, key, None if person is None else person.id, st["subject"]])
        if not prior:
            return ask._refuse("run_gone", "That earlier search is not here any more. Start a new one.", 409)
        if int(prior[0]["round"]) > h["max_refinements"]:
            return ask._refuse("refinements_used",
                               f"You can change a search {h['max_refinements']} times. Start a new one.", 409)
    if person is None:
        if not body.turnstile:
            return ask._refuse("turnstile_required", "Confirm you are a person to use this.", 400)
        if not await ask.verify_turnstile(body.turnstile, body.ip):
            return ask._refuse("turnstile_failed", "We could not confirm you are a person. Try again.", 403)
    token = secrets.token_urlsafe(32)
    await PostgresModelAsync.execute(
        "INSERT INTO ask_ticket (token_hash, person_id, expires_at, daily_cap, unlimited, models, "
        "mode, subject, ip_subject, helper, helper_input, helper_refine) "
        "VALUES ($1, $2, now() + make_interval(secs => $3), $4, false, $5::text[], 'helper', $6, $7, $8, $9::jsonb, $10)",
        [ask.ticket_hash(token), None if person is None else person.id, ask.TICKET_TTL_S, st["cap"],
         [ask.DEFAULT_MODEL], st["subject"], st["ip_subject"], key, json.dumps(inputs), body.refine_of])
    return JSONResponse({"ticket": token, "expires_in": ask.TICKET_TTL_S, "runs_left": st["left"],
                         "signed_in": person is not None}, headers={"Cache-Control": "no-store"})


# ── redeem (from ask.redeem, by the ticket's mode) ──────────────────────────

# As ask.REDEEM_PUBLIC_SQL, for a HELPER ticket: burn it, debit the network (signed out) under
# its cap, then the subject under its cap, only if the network's landed.
REDEEM_HELPER_SQL = """
WITH t AS (
    UPDATE ask_ticket SET redeemed_at = now(), day = $2
    WHERE token_hash = $1 AND redeemed_at IS NULL AND expires_at > now() AND mode = 'helper'
    RETURNING id, person_id, subject, ip_subject
), i AS (
    INSERT INTO ask_public_usage (subject, day, questions)
    SELECT ip_subject, $2, 1 FROM t WHERE ip_subject IS NOT NULL
    ON CONFLICT (subject, day) DO UPDATE SET questions = ask_public_usage.questions + 1
    WHERE ask_public_usage.questions < $4::int
    RETURNING questions
), u AS (
    INSERT INTO ask_public_usage (subject, day, questions)
    SELECT subject, $2, 1 FROM t WHERE t.ip_subject IS NULL OR EXISTS (SELECT 1 FROM i)
    ON CONFLICT (subject, day) DO UPDATE SET questions = ask_public_usage.questions + 1
    WHERE ask_public_usage.questions < $3::int
    RETURNING questions
)
SELECT t.id, t.person_id, t.ip_subject, u.questions, (SELECT questions FROM i) AS ip_questions
FROM t LEFT JOIN u ON true
"""


def _json(v):
    return json.loads(v) if isinstance(v, str) else v


async def redeem(body, day, live: dict):
    """A HELPER ticket: one run on the default model, no conversation. Every refusal before the
    burn costs the reader nothing."""
    key = live.get("helper")
    h = hm.get(key)
    if h is None or not hm.signed_in_on() or (live.get("person_id") is None and not hm.public_on()):
        return ask._refuse("helper_off", "This is not available right now.", 409)
    if body.conversation_id or (body.model or ask.DEFAULT_MODEL) != ask.DEFAULT_MODEL:
        return ask._refuse("helper_one_run", "This runs one search at a time.", 409)
    signed_in = live.get("ip_subject") is None
    cap = int(live.get("daily_cap") or hm.cap(key, "person" if signed_in else "device"))
    ip_cap = hm.cap(key, "ip")
    prior = None
    if live.get("helper_refine"):
        rows = await PostgresModelAsync.select_safe(
            hm.OWN_RUN_SQL, [live["helper_refine"], key, live.get("person_id"), live.get("subject")])
        if not rows:
            return ask._refuse("run_gone", "That earlier search is not here any more. Start a new one.", 409)
        r = rows[0]
        prior = {"run_id": r["id"], "requests": list(_json(r["earlier"]) or []) + [r["request"]],
                 "keys": list(r["card_keys"] or []), "round": int(r["round"])}
    rows = await PostgresModelAsync.select_safe(REDEEM_HELPER_SQL, [ask.ticket_hash(body.ticket), day, cap, ip_cap])
    if not rows:
        return ask._refuse("ticket_invalid", "This run's ticket has expired. Try again.", 409)
    r = rows[0]
    if r["ip_subject"] is not None and r["ip_questions"] is None:
        return ask._refuse("ip_exhausted", "Many runs have come from this network today. "
                                           "Sign in to use it more, or come back tomorrow.", 409)
    if r["questions"] is None:
        return ask._refuse("quota_exhausted", _cap_message(signed_in, cap), 409)
    return {"charge_id": r["id"], "person_id": r["person_id"], "mode": "helper",
            "questions_left": max(0, cap - int(r["questions"])), "conversation": None,
            "model": ask.DEFAULT_MODEL, "models": [ask.DEFAULT_MODEL],
            "helper": key, "helper_input": _json(live.get("helper_input")) or {}, "helper_prior": prior,
            "refinements_left": h["max_refinements"] - (prior["round"] if prior else 0)}


# ── settle (from ask.settle, by the ticket's mode) ──────────────────────────

class SuggestionIn(BaseModel):
    key: str = Field(..., max_length=12)
    why: Optional[str] = Field(None, max_length=600)


class HelperOutIn(BaseModel):
    """What the chat service ran: the request, the model's suggestions (keys and grounded why
    lines) and note. Checked here: only keys that are real records become cards."""
    request: str = Field(..., max_length=hm.REQUEST_CHARS + 100)
    suggestions: List[SuggestionIn] = Field(default_factory=list, max_length=20)
    note: Optional[str] = Field(None, max_length=1500)
    removed: list = Field(default_factory=list, max_length=50)
    prompt_sha: Optional[str] = Field(None, max_length=64)


async def _may_refund(row: dict) -> bool:
    cap = ask.refund_cap()
    if cap is None or not row.get("subject"):
        return True
    n = await PostgresModelAsync.select_safe(hm.FAILED_TODAY_SQL, [row["subject"], row["day"]])
    return (n[0]["n"] if n else 0) <= cap


async def resolve_cards(key: str, suggestions: list) -> tuple[list, dict]:
    """(cards, whys): the suggestions that are real records, in the model's order, each built
    from its record (titlecards), at most the helper's max. Anything else is dropped."""
    h = hm.get(key) or {}
    codes, whys = [], {}
    for s in suggestions:
        c = tc.clean_code(s.get("key") if isinstance(s, dict) else getattr(s, "key", None))
        if c and c not in codes:
            codes.append(c)
            why = (s.get("why") if isinstance(s, dict) else getattr(s, "why", None)) or ""
            if why.strip():
                whys[c] = " ".join(why.split())[:400]
    codes = codes[:max(int(h.get("max_cards", 8)) * 2, 1)]
    if not codes:
        return [], {}
    rows = await PostgresModelAsync.select_safe(tc.CARDS_SQL, [codes])
    cards = tc.ordered(rows, codes)
    # A title nobody holds is not a suggestion (titlecards.MIN_PEOPLE), whatever the model said.
    cards = [c for c in cards if (c.get("people") or 0) >= tc.MIN_PEOPLE][:int(h.get("max_cards", 8))]
    return cards, {c["code"]: whys[c["code"]] for c in cards if c["code"] in whys}


async def settle(body, row: dict, cost, uncounted: bool, refunded, record_id, background: BackgroundTasks) -> dict:
    """A helper charge's settle: the cost counted, a failed run given back, the answer filed
    privately, the run stored with its cards. Each step is its own statement and the charge stays
    open until the last, as ask.settle's (a retry finishes it)."""
    await _ensure()
    out_in: Optional[HelperOutIn] = None
    if body.helper is not None:
        try:
            out_in = HelperOutIn.model_validate(body.helper)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=f"a helper's run could not be read: {type(e).__name__}")
    tick = await PostgresModelAsync.select_safe(
        "SELECT helper, helper_input, helper_refine, person_id, subject FROM ask_ticket WHERE id = $1", [body.charge_id])
    t = tick[0] if tick else {}
    key = t.get("helper")
    if body.record is not None and body.record.tools:
        await PostgresModelAsync.execute(ask.TOOLS_SQL, [body.charge_id, sorted(set(body.record.tools))[:50]])
    timings = ask.clean_timings(body.timings)
    if timings is not None:
        await PostgresModelAsync.execute(ask.TIMINGS_SQL, [body.charge_id, json.dumps(timings)])
    if uncounted:
        refunded = body.outcome == "failed" and await _may_refund(row)
        await PostgresModelAsync.execute(
            ask.COUNT_PUBLIC_SQL, [row["subject"], row["day"], cost or 0, 1 if refunded else 0, refunded,
                                   body.charge_id, row.get("ip_subject")])
    cards, whys, run_id = [], {}, None
    if body.outcome in ("answered", "out_of_scope") and out_in is not None and key:
        if body.outcome == "answered":
            cards, whys = await resolve_cards(key, [s.model_dump() for s in out_in.suggestions])
        if body.outcome == "answered" and record_id is None:
            if not await PostgresModelAsync.select_safe(ask.CLAIM_FILING_SQL, [body.charge_id]):
                raise HTTPException(status_code=503, detail="the answer is still being filed")
            try:
                filed = await answers.file_answer(
                    out_in.request, hm.answer_text(out_in.note or "", cards, whys),
                    body.record.model if body.record else ask.DEFAULT_MODEL,
                    body.record.tools if body.record else [], f"helper:{key}", background,
                    person_id=row.get("person_id"), visibility="private", removed=out_in.removed,
                    cost_usd=body.cost_usd)
            except BaseException:
                await PostgresModelAsync.execute(ask.UNCLAIM_FILING_SQL, [body.charge_id])
                raise
            record_id = filed["id"]
            await PostgresModelAsync.execute(ask.FILED_SQL, [body.charge_id, record_id])
        prior = None
        if t.get("helper_refine"):
            p = await PostgresModelAsync.select_safe(
                "SELECT id, request, earlier, round FROM helper_run WHERE id = $1", [t["helper_refine"]])
            prior = p[0] if p else None
        earlier = (list(_json(prior["earlier"]) or []) + [prior["request"]]) if prior else []
        output = {"suggestions": [{"key": c["code"], "why": whys.get(c["code"])} for c in cards],
                  "note": out_in.note, "removed": out_in.removed,
                  "dropped": [s.key for s in out_in.suggestions if s.key not in {c["code"] for c in cards}][:20]}
        saved = await PostgresModelAsync.select_safe(
            hm.SAVE_RUN_SQL,
            [key, body.charge_id, out_in.prompt_sha, body.record.model if body.record else None, out_in.request,
             json.dumps(_json(t.get("helper_input")) or {}), json.dumps(earlier), prior["id"] if prior else None,
             (int(prior["round"]) + 1) if prior else 1, body.outcome, json.dumps(output),
             [c["code"] for c in cards], body.cost_usd, row.get("person_id"),
             None if row.get("person_id") is not None else row.get("subject"), record_id])
        run_id = saved[0]["id"] if saved else None
    if body.outcome != "answered" or record_id is not None:
        await PostgresModelAsync.execute(ask.SETTLE_DONE_SQL, [body.charge_id])
    h = hm.get(key) or {}
    return {"record_id": record_id, "refunded": bool(refunded), "saved": False, "run_id": run_id,
            "cards": [{**c, "why": whys.get(c["code"])} for c in cards],
            "refusal": h.get("refusal") if body.outcome == "out_of_scope" else None}


# ── a person's own runs ─────────────────────────────────────────────────────

@router.get("/helpers/runs/mine", summary="The signed-in person's AI helper runs")
async def mine(request: Request):
    person = await ask._person(request)
    await _ensure()
    rows = await PostgresModelAsync.select_safe(hm.MINE_SQL, [person.id])
    return JSONResponse({"runs": [{"id": r["id"], "helper": r["helper"], "request": r["request"],
                                   "round": r["round"], "outcome": r["outcome"],
                                   "cards": list(r["card_keys"] or []),
                                   "created_at": r["created_at"].isoformat()} for r in rows]}, headers=NO_STORE)


@router.post("/helpers/runs/{run_id}/delete", summary="Delete one of your AI helper runs")
async def delete_mine(request: Request, run_id: int = Path(..., ge=1, le=9_000_000_000_000_000)):
    person = await ask._person(request)
    await _ensure()
    gone = await PostgresModelAsync.select_safe(hm.DELETE_MINE_SQL, [run_id, person.id])
    if not gone:
        raise HTTPException(status_code=404, detail="no such run")
    if gone[0].get("record_id"):
        await PostgresModelAsync.execute(
            "DELETE FROM answer_record WHERE id = $1 AND person_id = $2 AND visibility = 'private'",
            [gone[0]["record_id"], person.id])
    return JSONResponse({"deleted": True}, headers=NO_STORE)


async def forget_person(person_id: int) -> int:
    """Clearing one's AI history or deleting the account deletes one's helper runs (their private
    answer records go with ask.forget_person's)."""
    await _ensure()
    return len(await PostgresModelAsync.select_safe(hm.FORGET_SQL, [person_id]))
