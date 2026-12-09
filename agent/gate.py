"""The chat service's side of the sign-in gate: every question arrives with a
one-time ticket (X-Ask-Ticket) that the api issued to a signed-in person.

  redeem(ticket)  → Charge(charge_id, person_id, questions_left, conversation, model, models, mode),
                    debiting today's quota; the api says which model this turn runs on
                    and which models the person may use (service.py enforces both)
  settle(...)     → the answer filed PRIVATE (its record id), or the question refunded;
                    a PUBLIC charge (the front-end chat) never sends a conversation

The api owns people, quotas and records (api/routers/ask.py); the service holds
only ASK_AGENT_KEY, which those two endpoints accept and nothing else does.

ASK_GATE=off skips both (no person, no quota, nothing filed). It exists ONLY for
measuring the container on a laptop (run_eval.py --via-service);
api/tests/test_ask_agent_deploy.py fails if the prod compose ever sets it.
"""
from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass

import httpx

log = logging.getLogger("ask")

# A settle the api did not take (unreachable, or a 5xx) is tried again, so the cost
# and the record are not lost to one blip (review 2026-11-10 L11). The reader's final
# event waits for the settle, so the waits stay short: at most 1 + 3 s more. A 4xx is
# never retried (409: already settled; the api's SETTLE_SQL settles a charge once, so
# a retry after a lost 200 cannot charge twice).
SETTLE_RETRY_WAITS_S = (1.0, 3.0)
# Re-review 2026-11-23 C4: when those fail too (the api restarting, or another settle holding the
# filing for its 2 minutes), the settle is kept in memory and tried again in the background, past
# the claim, so the record is not lost. The reader is not kept waiting for it.
LATE_SETTLE_WAITS_S = (30.0, 90.0, 150.0)
_sleep = asyncio.sleep
_late_tasks: set = set()


class Refused(Exception):
    """The api said no: the reader sees `message`; `code` is for the page."""
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


@dataclass
class Charge:
    charge_id: int | None
    person_id: int | None
    questions_left: int | None
    conversation: dict | None = None     # a follow-up's stored conversation, from the api
    model: str | None = None             # the model key this turn runs on (the api's choice)
    models: list | None = None           # the model keys this person may use; None = gate off
    mode: str = "workspace"              # "public": the front-end chat's ticket (one question, kept nowhere)
    project: str | None = None           # a project chat's project (its site's slug); None = No project
    project_name: str | None = None
    project_lookups: int | None = None   # the project chat's lookup budget (the api's)
    web_lookups: int | None = None       # web search's budget; None = this person may not search the web
    site_parts: list | None = None       # a site's public assistant: the whole site, read by the api (site_answer.py)
    artifact: dict | None = None         # the artifact chat (B2a): the person's own artifact, as it stands
    # The one-chat view (docs/ONE-CHAT-PLAN.md S0): how the api chose this question's topic.
    # "first" | "fresh" (a new topic), "hour" (the latest topic, within the hour), "check" (the
    # latest topic, if topic.decide says SAME); None = a chat the page named (the list view).
    topic: str | None = None
    topic_check: dict | None = None      # "check" only: the latest topic's title and last exchange
    # An AI helper's run (docs/AI-HELPERS-PLAN.md; mode "helper"): which helper, the reader's
    # optional fields and the earlier run it refines, all from the api's redeem.
    helper: str | None = None
    helper_input: dict | None = None
    helper_prior: dict | None = None


TOPICS = ("first", "fresh", "hour", "check")


def gate_off() -> bool:
    return os.environ.get("ASK_GATE", "api").strip().lower() == "off"


def configured() -> bool:
    return gate_off() or bool(os.environ.get("ASK_API_URL") and os.environ.get("ASK_AGENT_KEY"))


def _url(path: str) -> str:
    return os.environ["ASK_API_URL"].rstrip("/") + path


def _headers() -> dict:
    return {"X-Ask-Agent-Key": os.environ["ASK_AGENT_KEY"]}


async def redeem(ticket: str | None, client: httpx.AsyncClient, conversation_id: str | None = None,
                 model: str | None = None) -> Charge:
    """For a follow-up, the api hands back the conversation, but only if the
    ticket's own person holds it (else `conversation_expired`, and no question
    is spent). The service never names whose conversation to load. `model`: the
    reader's choice for a new conversation, which the api refuses
    (`model_not_allowed`) unless the ticket's person may use it."""
    if gate_off():
        return Charge(None, None, None, model=model)
    if not ticket:
        raise Refused("no_ticket", "Sign in to ask.")
    body = {"ticket": ticket}
    if conversation_id:
        body["conversation_id"] = conversation_id
    if model:
        body["model"] = model
    try:
        r = await client.post(_url("/ask/redeem"), json=body, headers=_headers(), timeout=10)
    except httpx.HTTPError as e:
        log.error("ask: redeem unreachable: %s", type(e).__name__)
        raise Refused("unavailable", "Ask Databook can't check your sign-in right now. Try again shortly.")
    if r.status_code == 200:
        b = r.json()
        if b.get("mode") == "helper":
            # Its own engine (helper_run.py), chosen by the charge: one run, the default model.
            return Charge(b["charge_id"], b.get("person_id"), b.get("questions_left"), None, "default", ["default"],
                          "helper", helper=b.get("helper") if isinstance(b.get("helper"), str) else None,
                          helper_input=b.get("helper_input") if isinstance(b.get("helper_input"), dict) else {},
                          helper_prior=b.get("helper_prior") if isinstance(b.get("helper_prior"), dict) else None)
        # An api that names no models (an older api mid-deploy) allows the default only.
        return Charge(b["charge_id"], b["person_id"], b.get("questions_left"), b.get("conversation"),
                      b.get("model") or "default", list(b.get("models") or ["default"]),
                      "public" if b.get("mode") == "public" else "workspace",
                      b.get("project") or None, b.get("project_name") or None, b.get("project_lookups"),
                      b.get("web_lookups") if isinstance(b.get("web_lookups"), int) and b["web_lookups"] > 0 else None,
                      b.get("site_parts") if b.get("mode") == "public" and isinstance(b.get("site_parts"), list) else None,
                      b.get("artifact") if b.get("mode") != "public" and isinstance(b.get("artifact"), dict) else None,
                      b.get("topic") if b.get("topic") in TOPICS and b.get("mode") != "public" else None,
                      b.get("topic_check") if b.get("topic") == "check" and isinstance(b.get("topic_check"), dict)
                      else None)
    if r.status_code == 409:
        b = r.json()
        raise Refused(b.get("code", "refused"), b.get("detail", "This question can't be asked right now."))
    log.error("ask: redeem answered %s", r.status_code)    # a wrong key or a broken api: someone must look
    raise Refused("unavailable", "Ask Databook can't check your sign-in right now. Try again shortly.")


async def settle(charge: Charge, final: dict, question: str, client: httpx.AsyncClient,
                 reply: dict | None = None) -> int | None:
    """File the answer (private) or refund; returns the record id. Never raises:
    the reader already has their answer, so a failure here is logged, not shown.
    `reply`: filled with the api's whole answer (the artifact chat reads whether its
    version was written)."""
    if gate_off() or charge.charge_id is None:
        return None
    if final.get("type") == "answer" and final.get("out_of_scope"):
        body = {"charge_id": charge.charge_id, "outcome": "out_of_scope", "cost_usd": final.get("cost_usd")}
    elif final.get("type") == "answer":
        body = {"charge_id": charge.charge_id, "outcome": "answered", "cost_usd": final.get("cost_usd"),
                "record": {"question": question, "answer": final["answer"], "model": final["model"],
                           "tools": final.get("tools", []),
                           "removed": final.get("removed", []),
                           "sources": final.get("sources", []),     # the api pins their site versions
                           "conversation_id": None if charge.mode != "workspace" else final.get("conversation_id"),
                           "turn": None if charge.mode != "workspace" else final.get("turn")}}
    else:
        body = {"charge_id": charge.charge_id, "outcome": "failed", "cost_usd": final.get("cost_usd")}
    if (charge.mode == "workspace" and final.get("type") == "answer" and final.get("conversation_id")
            and "_history" in final):
        # The turn, saved to the person's conversation (the api takes the person from the charge).
        body["conversation"] = {
            "id": final["conversation_id"], "turn": final["turn"], "history": final["_history"],
            "entry": {"question": question, "answer": final["answer"], "removed": final.get("removed", []),
                      "out_of_scope": bool(final.get("out_of_scope")), "tools": final.get("tools", []),
                      "artifacts": final.get("artifacts", []), "limited": bool(final.get("limited")),
                      "sources": final.get("sources", [])}}
        if charge.model:
            body["conversation"]["model"] = charge.model    # kept with the conversation from its first turn
    edit = final.get("_artifact_edit")
    if (final.get("type") == "answer" and isinstance(edit, dict) and charge.artifact
            and edit.get("id") == charge.artifact.get("id")):
        # The artifact chat's change: the api checks it again and writes the version (B2a).
        body["artifact"] = {"id": edit["id"], "base_version": edit["base_version"],
                            **({"rerun": edit["rerun"]} if edit.get("rerun") is not None else
                               {"doc": edit["doc"]} if edit.get("doc") is not None else {"view": edit.get("view")})}
    if charge.mode == "helper" and final.get("type") == "answer" and isinstance(final.get("_helper"), dict):
        # The helper's run: its request, suggestions and note; the api builds the cards (routers/helpers.py).
        body["helper"] = final["_helper"]
    if isinstance(final.get("_timings"), dict):
        # Where the turn's time went: numbers, tool and server names only (chat._timings).
        body["timings"] = final["_timings"]
    for attempt, wait in enumerate((0.0,) + SETTLE_RETRY_WAITS_S):
        if wait:
            await _sleep(wait)
        last = attempt == len(SETTLE_RETRY_WAITS_S)
        try:
            r = await client.post(_url("/ask/settle"), json=body, headers=_headers(), timeout=30)
            if r.status_code == 200:
                got = r.json()
                if reply is not None and isinstance(got, dict):
                    reply.update(got)
                return got.get("record_id")
            if r.status_code < 500:
                log.error("ask: settle answered %s for charge %s", r.status_code, charge.charge_id)
                return None
            if last:
                log.error("ask: settle answered %s for charge %s; trying again later", r.status_code, charge.charge_id)
                _schedule_late(body)
                return None
            log.warning("ask: settle answered %s for charge %s; trying again", r.status_code, charge.charge_id)
        except httpx.HTTPError as e:
            if last:
                log.error("ask: settle unreachable for charge %s: %s; trying again later", charge.charge_id, type(e).__name__)
                _schedule_late(body)
                return None
            log.warning("ask: settle unreachable for charge %s: %s; trying again", charge.charge_id,
                        type(e).__name__)
    return None


def _schedule_late(body: dict) -> None:
    """C4: the same settle, tried again in the background (LATE_SETTLE_WAITS_S)."""
    try:
        task = asyncio.get_running_loop().create_task(_late_settle(body))
    except RuntimeError:                       # no loop: nothing to schedule on
        return
    _late_tasks.add(task)
    task.add_done_callback(_late_tasks.discard)


async def _late_settle(body: dict) -> None:
    for wait in LATE_SETTLE_WAITS_S:
        await _sleep(wait)
        try:
            async with httpx.AsyncClient() as client:
                r = await client.post(_url("/ask/settle"), json=body, headers=_headers(), timeout=30)
        except httpx.HTTPError:
            continue
        if r.status_code < 500:
            (log.info if r.status_code == 200 else log.error)(
                "ask: late settle answered %s for charge %s", r.status_code, body.get("charge_id"))
            return
    log.error("ask: settle for charge %s lost after its late retries", body.get("charge_id"))
