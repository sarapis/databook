"""The artifact chat on a saved DOCUMENT (design study 2026-11-21, Hub f20b70c9, step B4):
"tighten the second paragraph", "add this year's figure", "turn it into bullet points".

Chosen through artifact_chat.turn when the charge's artifact is a document (the api's
redeem decides, never the request).

How a change is made:
- The model may look things up first with the open Databook MCP's read-only tools (the
  list comes from the api: `lookup_tools`), at most LOOKUPS a turn. Never web search,
  never project tools, never govoss.cat.
- It then calls ONE of two local STOP tools: `edit_text` (find-and-replace pairs, each of
  which must match the current text exactly once, the site editor's rule) or `set_text`
  (the whole new text). Either may attach tables its lookups returned this turn, or remove
  the document's own tables by id.
- The new text goes through the FIGURE CHECK (grounding.ground) against what may back it:
  the document as it stood (already checked when it was written), its tables, its stored
  evidence and this turn's lookups. A sentence with a figure none of them holds is removed
  and listed, exactly as in the chat.
- Every lookup is a SOURCE (project_tools.CitedSession, as in a project chat): the model
  puts its key ([S1]) after a sentence resting on it; the keys the checked text kept are
  numbered after the document's own marks ([^n], from `sources_max`) and handed to the
  api as `sources_add`, so its Sources list names what a new figure came from.
- The reply is composed from what was done, never the model's words; when it changed
  nothing its words are shown only without a figure (artifact_chat.words_reply).
- The api writes the version at settle (routers/ask_artifacts.write_chat_version), only
  while the document is still at the version this turn started from.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from types import SimpleNamespace

from google.genai import types

import artifact_chat
import citations
import common
import grounding
import openrouter_agent
import project_tools
import steps

log = logging.getLogger("ask")

TIMEOUT_S = 55                   # under the chat service's turn
LOOKUPS = 4
MAX_TEXT_CHARS = 60_000
MAX_PAIRS = 20
REASONING = {"effort": "low"}
SERVERS = {"databook": common.SERVERS["databook"]}
STEP_LABEL = "Changing the text…"

_TABLE_IDS = {"type": "array", "items": {"type": "string"}, "maxItems": 6}

EDIT_TEXT = types.FunctionDeclaration(
    name="edit_text",
    description="Change parts of the document. Each pair's `find` must be copied EXACTLY from the current "
                "text and appear in it exactly once; it is replaced by `replace`. Use this for any change "
                "smaller than a rewrite.",
    parameters_json_schema={"type": "object", "additionalProperties": False, "required": ["pairs"], "properties": {
        "pairs": {"type": "array", "minItems": 1, "maxItems": MAX_PAIRS, "items": {
            "type": "object", "additionalProperties": False, "required": ["find", "replace"],
            "properties": {"find": {"type": "string"}, "replace": {"type": "string"}}}},
        "add_tables": {**_TABLE_IDS, "description": "Ids of tables your lookups returned THIS turn, to attach."},
        "remove_tables": {**_TABLE_IDS, "description": "Ids of the document's own tables to remove."}}})

SET_TEXT = types.FunctionDeclaration(
    name="set_text",
    description="Replace the whole document with a rewrite, in Markdown. Use only when most of it changes.",
    parameters_json_schema={"type": "object", "additionalProperties": False, "required": ["text"], "properties": {
        "text": {"type": "string"},
        "add_tables": {**_TABLE_IDS, "description": "Ids of tables your lookups returned THIS turn, to attach."},
        "remove_tables": {**_TABLE_IDS, "description": "Ids of the document's own tables to remove."}}})

SYSTEM = """You edit ONE saved document for the person who saved it from a Databook chat \
about New York City government. Make the change they ask for, and nothing else.

Rules:
- Every figure (an amount, a count, a date, a percentage) must come from the document as \
it stands, its tables, or a lookup you make now. Never write a figure from memory: a \
sentence with a figure no source holds is removed before anyone sees it.
- You may look things up with your tools, at most {lookups} lookups. Each lookup's \
result starts with a source line such as "[S1] (city) What was looked up — link". After \
each sentence that rests on a lookup, put its key in square brackets, e.g. "... was paid \
$250 [S1]." Never write a source line or a list of sources yourself.
- Then make the change with edit_text (copy each `find` exactly from the text below; it \
must appear once) or, only for a rewrite, set_text. Keep the citation marks like [^1] on \
the sentences you keep. Write Markdown, no HTML.
- When the request cannot be done (it is not an edit of this document), do not call a \
tool: say in one short sentence what you can do. Never write a number then.

Its title is "{title}". The title is NOT part of the text: never put it in a `find`.

THE TEXT (everything between the two lines of dashes, exactly):
----------
{body}
----------

ITS TABLES:
{tables}"""


# The figure check's own note at the end of a checked text ("[1 statement(s) removed: …]"):
# a saved document lists removed sentences apart (api askartifacts.doc_content strips it too).
_REMOVED_NOTE = re.compile(r"\n*\[\d+ statement\(s\) removed:[^\]]*\]\s*$")


def _tables_text(tables: list) -> str:
    out = []
    for t in tables or []:
        if isinstance(t, dict):
            cols = ", ".join(str(c.get("label")) for c in t.get("columns") or [] if isinstance(c, dict))
            out.append(f"- {t.get('id')}: {t.get('title')} ({cols})")
    return "\n".join(out) or "(none)"


def _table_evidence(tables: list) -> list:
    """A table's rows as text, so a figure it holds backs a sentence."""
    out = []
    for t in tables or []:
        if isinstance(t, dict):
            out.append(json.dumps({"title": t.get("title"), "rows": t.get("rows") or [], "tiles": t.get("tiles") or []},
                                  ensure_ascii=False))
    return out


def _marks_max(body: str) -> int:
    return max((int(m) for m in re.findall(r"\[\^(\d{1,4})\]", body or "")), default=0)


def cite_lookups(agent) -> None:
    """Make every lookup this turn a source, keyed S1, S2 … (site_answer.cite_lookups)."""
    ctx = SimpleNamespace(keys=citations.Keys())
    for name, inner in list((getattr(agent, "sessions", None) or {}).items()):
        agent.sessions[name] = project_tools.CitedSession(inner, ctx, "city")


def replace_each_once(text: str, pairs) -> str:
    """Apply find/replace pairs, each of which must match the CURRENT text exactly once
    (the site editor's rule, api modules/sitewrite._replace_once). ValueError otherwise."""
    if not isinstance(pairs, list) or not pairs or len(pairs) > MAX_PAIRS:
        raise ValueError(f"Give between 1 and {MAX_PAIRS} changes.")
    for p in pairs:
        if not isinstance(p, dict) or not isinstance(p.get("find"), str) or not isinstance(p.get("replace"), str):
            raise ValueError("Each change is a find and a replace.")
        n = text.count(p["find"]) if p["find"] else 0
        if n != 1:
            raise ValueError(f"The text to change must appear exactly once; it appears {n} times: "
                             f"{p['find'][:80]!r}")
        text = text.replace(p["find"], p["replace"], 1)
    return text


def _ids(v) -> list:
    return [x for x in v if isinstance(x, str)][:6] if isinstance(v, list) else []


def describe(kind: str, pairs: int, removed: list, added: list, dropped: list) -> str:
    parts = ["Rewrote the text" if kind == "set_text" else
             ("Changed the text in one place" if pairs == 1 else f"Changed the text in {pairs} places")]
    if added:
        parts.append("added " + ("a table" if len(added) == 1 else f"{len(added)} tables"))
    if dropped:
        parts.append("removed " + ("a table" if len(dropped) == 1 else f"{len(dropped)} tables"))
    out = "; ".join(parts) + "."
    if removed:
        n = len(removed)
        out += f" {n} {'sentence was' if n == 1 else 'sentences were'} removed: a figure no source returned."
    return out


async def turn(question: str, charge, model: str, emit=None, agent=None, client=None, clock=time.monotonic) -> dict:
    art = charge.artifact or {}
    doc = art.get("doc") or {}
    body = str(doc.get("body_md") or "")
    tables = [t for t in doc.get("tables") or [] if isinstance(t, dict)]
    stored = charge.conversation
    cid = (stored or {}).get("id") or art.get("thread_id") or artifact_chat.new_thread_id()
    turns = int((stored or {}).get("turns") or 0)

    async def send(ev):
        if emit is not None:
            await emit(ev)

    await send({"type": "start", "conversation_id": cid, "turn": turns + 1})
    system = SYSTEM.format(lookups=LOOKUPS, title=art.get("title") or "Untitled", body=body[:MAX_TEXT_CHARS],
                           tables=_tables_text(tables))
    if agent is None:
        agent = openrouter_agent.OpenRouterAgent(
            model=model, client=client or openrouter_agent.shared_client(),
            allow=frozenset(art.get("lookup_tools") or ()), system=system, stop_tools=[EDIT_TEXT, SET_TEXT],
            max_tool_calls=LOOKUPS, servers=SERVERS, reasoning=REASONING, max_iterations=LOOKUPS + 2)

    async def on_tool(ev):
        if ev.get("type", "tool") != "tool":
            return
        out = {"type": "step", "phase": ev["phase"], "tool": ev["name"],
               "label": steps.label(ev["name"], ev.get("args"))}
        if ev["phase"] == "end":
            out["ok"] = bool(ev.get("ok"))
        await send(out)

    t0 = clock()
    agent.deadline = t0 + TIMEOUT_S
    await send({"type": "step", "phase": "start", "tool": "edit_text", "label": STEP_LABEL})

    async def run():
        async with agent:
            cite_lookups(agent)
            return await agent.ask(question, history=artifact_chat.load_history(stored), on_event=on_tool)

    try:
        a = await asyncio.wait_for(run(), timeout=TIMEOUT_S)
    except asyncio.TimeoutError:
        spent = getattr(agent, "incurred_usd", None)
        return artifact_chat._error("timeout", "That took too long. Try a smaller change.", spent() if callable(spent) else None)
    except Exception as e:  # noqa: BLE001 - the reader gets a plain error, the log the detail
        log.error("artifact document chat failed: %s: %s", type(e).__name__, e)
        spent = getattr(agent, "incurred_usd", None)
        return artifact_chat._error("failed", "Something went wrong making that change. Try again.",
                                    spent() if callable(spent) else None)

    lookups = [n for n, _ in a.tool_calls if n not in ("edit_text", "set_text")]
    stop = (a.stop_reason or "")[5:] if (a.stop_reason or "").startswith("stop:") else None
    args = next((x for n, x in reversed(a.tool_calls) if n == stop), None) if stop else None
    edit, removed = None, []
    if not stop:
        reply = artifact_chat.words_reply(a.raw)
    else:
        try:
            if stop == "edit_text":
                new_text = replace_each_once(body, (args or {}).get("pairs"))
            else:
                new_text = str((args or {}).get("text") or "")
                if not new_text.strip():
                    raise ValueError("The new text is empty.")
            if len(new_text) > MAX_TEXT_CHARS:
                raise ValueError("The new text is too long.")
            new_tables = {t.get("id"): t for t in (a.artifacts or []) if isinstance(t, dict)}
            added = [new_tables[i] for i in _ids((args or {}).get("add_tables")) if i in new_tables]
            own = {t.get("id") for t in tables}
            dropped = [i for i in _ids((args or {}).get("remove_tables")) if i in own]
            # The figure check: the document as it stood, its tables, its stored evidence, and
            # this turn's lookups may back a figure; nothing else.
            evidence = ([body] + [e for e in doc.get("evidence") or [] if isinstance(e, str)]
                        + _table_evidence(tables) + _table_evidence(added)
                        + [grounding.evidence_text(r) for r in a.tool_results if isinstance(r, str)])
            g = await asyncio.to_thread(grounding.ground, new_text, evidence)
            removed = [{"sentence": citations.strip(s.lstrip("-*• ")).strip(), "figures": f} for s, f in g.removed]
            # The keys the checked text kept, numbered after every mark the document has.
            start = max(int(doc.get("sources_max") or 0), _marks_max(body))
            checked, sources_add = citations.number(_REMOVED_NOTE.sub("", g.answer).rstrip(),
                                                    citations.sources_in(a.tool_results), start=start)
            if checked.strip() == body.strip() and not added and not dropped:
                reply = "That leaves the text as it was." if not removed else (
                    "Nothing was changed: every changed sentence carried a figure no source returned.")
            else:
                edit = {"id": art.get("id"), "base_version": art.get("head_version"), "doc": {
                    "body_md": checked, "removed": removed, "tables_add": added, "tables_remove": dropped,
                    "sources_add": sources_add,
                    "evidence_add": [grounding.evidence_text(r) for r in a.tool_results if isinstance(r, str)]}}
                reply = describe(stop, len((args or {}).get("pairs") or []), removed, added, dropped)
        except ValueError as e:
            reply = f"I couldn't make that change: {e}"
    await send({"type": "step", "phase": "end", "tool": "edit_text", "label": STEP_LABEL, "ok": edit is not None})
    elapsed = round(clock() - t0, 2)
    history = (artifact_chat.load_history(stored) + [{"role": "user", "content": question},
                                                     {"role": "assistant", "content": reply}])[-2 * artifact_chat.HISTORY_TURNS:]
    return {"type": "answer", "conversation_id": cid, "turn": turns + 1, "answer": reply,
            "removed": removed, "out_of_scope": False, "tools": lookups + ([stop] if stop else []), "model": model,
            "elapsed_s": elapsed, "cost_usd": a.cost_usd, "usage": a.usage, "artifacts": [], "sources": [],
            "limited": bool(a.limited), "_history": history, "_artifact_edit": edit,
            "_timings": a.timings if isinstance(a.timings, dict) else None}
