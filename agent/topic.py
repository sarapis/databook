"""S0's topic check (docs/ONE-CHAT-PLAN.md §7.3, owner decision 4, 2026-11-24).

In the one-chat view a person never picks a chat. The api picks the candidate: their latest
Databook topic. Within an hour of its last question the new question simply continues it (no
call). After an hour the api hands that topic's title and last exchange to the chat service,
and THIS one cheap call decides: the same topic, or a new one.

Why the costs are lopsided: S0 has no recall, so a wrong JOIN carries stale lookups into an
unrelated answer (slower, and it can mislead), while a wrong SPLIT only loses "what about
their budget?" context, which the person repairs with "Same topic as before". So anything
short of a clear SAME (a failure, a timeout, an unreadable reply) is NEW.

The call goes to the provider that answers the question itself (OpenRouter, the chat's
default model, reasoning off): no new processor of people's questions. It sends the new
question, the topic's title and its last question and answer (cut to LAST_ANSWER_CHARS),
nothing else. What is logged is the verdict alone (`label`), never any of that text.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass

import openrouter_agent

log = logging.getLogger("ask")

TIMEOUT_S = 6.0
MAX_TOKENS = 5
LAST_ANSWER_CHARS = 600
LAST_QUESTION_CHARS = 400
TITLE_CHARS = 120
REASONING = {"enabled": False}       # one word out; DeepSeek's reasoning would be most of the wait

INSTRUCTION = """You sort questions sent to Ask Databook, a chat about New York City government data. \
A person is coming back to the chat after a break. Decide whether their new question CONTINUES the \
earlier conversation shown, or starts a NEW subject. Do not answer the question.

Reply SAME when the new question only makes sense with the earlier exchange (it says "it", "they", \
"that contract", "those", "what about..."), or asks about the same agency, vendor, contract, program, \
title or figures. Reply NEW when it would make sense to someone who never saw the earlier exchange and \
is about something else. When unsure, reply NEW.

Reply with exactly one word: SAME or NEW."""

LABELS = ("check_same", "check_new", "check_failed")


@dataclass
class Verdict:
    same: bool
    cost_usd: float = 0.0
    elapsed_s: float = 0.0
    error: str | None = None

    @property
    def label(self) -> str:
        """The content-free verdict the ticket keeps (ask_ticket.timings "topic")."""
        if self.error:
            return "check_failed"
        return "check_same" if self.same else "check_new"


def _cut(value, n: int) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def prompt(question: str, check: dict) -> str:
    return ("Earlier conversation: " + _cut(check.get("title"), TITLE_CHARS) + "\n"
            "Its last question: " + _cut(check.get("question"), LAST_QUESTION_CHARS) + "\n"
            "Its last answer: " + _cut(check.get("answer"), LAST_ANSWER_CHARS) + "\n\n"
            "New question: " + _cut(question, 1000))


def parse(text: str) -> bool:
    """True for SAME, False for NEW; raises ValueError on anything else."""
    word = (text or "").strip().split()
    word = word[0].strip(".,:;!\"'*").upper() if word else ""
    if word == "SAME":
        return True
    if word == "NEW":
        return False
    raise ValueError("not SAME or NEW")


async def decide(question: str, check: dict, model: str, agent=None, clock=time.monotonic) -> Verdict:
    """Never raises: a failure is a NEW topic with `error` set (the cheaper mistake)."""
    t0 = clock()
    v = Verdict(same=False)
    if agent is None:
        agent = openrouter_agent.OpenRouterAgent(model=model, client=openrouter_agent.shared_client(),
                                                 reasoning=REASONING)
    body = agent._body([{"role": "system", "content": INSTRUCTION},
                        {"role": "user", "content": prompt(question, check)}], [], False)
    body["max_tokens"] = MAX_TOKENS
    body["reasoning"] = dict(REASONING)
    body["temperature"] = 0
    agent.deadline = clock() + TIMEOUT_S
    try:
        data = await asyncio.wait_for(agent._model_call(agent._complete(body)), timeout=TIMEOUT_S)
        usage = data.get("usage") or {}
        cost = usage.get("cost")
        if not isinstance(cost, (int, float)):
            cost = openrouter_agent.charged_usd(model, {"input_tokens": usage.get("prompt_tokens") or 0,
                                                        "output_tokens": usage.get("completion_tokens") or 0})
        v.cost_usd = float(cost)
        v.same = parse((data["choices"][0]["message"].get("content") or ""))
    except asyncio.TimeoutError:
        v.error = "timeout"
        v.cost_usd = _cut_off(agent, model)
    except Exception as e:  # noqa: BLE001 - a failed check is a new topic, never a failed question
        v.error = type(e).__name__
        v.same = False
    v.elapsed_s = round(clock() - t0, 3)
    if v.error:
        log.warning("ask topic check failed (%s): starting a new topic", v.error)
    return v


def _cut_off(agent, model) -> float:
    """A call the timeout cut off is charged its worst case, never nothing (as chat._incurred)."""
    cut = getattr(agent, "cut_off_usd", None)
    try:
        return float(cut()) if callable(cut) else 0.0
    except Exception:  # noqa: BLE001
        return 0.0
