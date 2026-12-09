"""The artifact chat (design study 2026-11-21, Hub f20b70c9, step B2a): a person describes
a change to one of their own saved TABLES ("only Dept A", "make it a column chart", "hide
the end date") and the table changes, as a new version.

Chosen by the CHARGE (redeem hands over `artifact`), never by the request: service.py runs
this instead of the chat engine when the ticket named an artifact.

How a change is made:
- The model is offered ONE tool, `set_view`, ONLY the settings to change (`remove` takes one away),
  merged onto the current view here (merge_view). It used to be asked for the whole new view,
  and rewrote settings nobody mentioned: live check 2026-11-23, "Remove the caption." also hid
  Agency and sorted latest first, the prompt's own example. It is a STOP tool: the
  turn ends at the call. A view only picks, orders, relabels, filters, sorts and cuts the
  saved rows and picks a chart (artview.py, the same file the api checks with), so no
  model output can add or change a value. Its words (title, caption, column names) may name
  only figures the table shows and add no unit (artview.unbacked_figure, review 2026-11-22
  C1), and every page marks them as written in Ask Databook.
- The reply is composed from the change (artview.describe_view), never written by the
  model, so it cannot carry an invented figure. When the model answers in words instead
  (the request is not a view change), those words are shown only if they carry no figure.
- A view the rules refuse goes back to the model once, with the refusal; a second refusal
  is said in words and changes nothing.
- The version is written by the api at settle, only while the artifact is still at the
  version this turn started from (routers/ask_artifacts.write_chat_version).

No lookups, no web search, no project tools: this engine reads nothing but the artifact.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import time

import artview
import openrouter_agent

log = logging.getLogger("ask")

TIMEOUT_S = 40
MAX_TOKENS = 800
REASONING = {"enabled": False}       # one short structured call: reasoning is time, not quality
HISTORY_TURNS = 6
MAX_QUESTION_CHARS = 2000
STEP_LABEL = "Changing the table…"
NO_CHANGE = "Nothing changed: the table already shows that view. If you asked for something else, try saying it another way."

SET_VIEW = {"type": "function", "function": {
    "name": "set_view",
    "description": "Show the saved table another way. Give ONLY the settings the person asked to change; "
                   "every setting left out stays as it is. To take a setting away, name it in `remove`. "
                   "Values are never edited: a view only chooses which saved rows and columns show, and how.",
    "parameters": {"type": "object", "additionalProperties": False, "properties": {
        "title": {"type": "string", "description": "The table's title, if the person renamed it."},
        "caption": {"type": "string", "description": "A short line shown above the table."},
        "columns": {"type": "array", "items": {"type": "string"},
                    "description": "Column keys to show, in order."},
        "labels": {"type": "object", "additionalProperties": {"type": "string"},
                   "description": "New names for columns: {key: name}."},
        "filters": {"type": "array", "maxItems": artview.MAX_FILTERS, "items": {
            "type": "object", "additionalProperties": False, "required": ["key", "op", "value"], "properties": {
                "key": {"type": "string"}, "op": {"type": "string", "enum": list(artview.FILTER_OPS)},
                "value": {"type": ["string", "number"]}}},
            "description": "Keep only rows passing every filter (the whole list: give the filters already on "
                           "that should stay). eq/ne/contains compare text, ignoring case; gt/gte/lt/lte compare "
                           "numbers."},
        "sort": {"type": "object", "additionalProperties": False, "required": ["key"], "properties": {
            "key": {"type": "string"}, "dir": {"type": "string", "enum": ["asc", "desc"]}}},
        "limit": {"type": "integer", "minimum": 1, "maximum": artview.MAX_ROWS,
                  "description": "Show only the first N rows (after filtering and sorting)."},
        "chart": {"type": ["object", "null"], "additionalProperties": False, "properties": {
            "kind": {"type": "string", "enum": list(artview.CHART_KINDS)},
            "label": {"type": "string", "description": "The column naming each bar."},
            "value": {"type": "string", "description": "A money or number column."}},
            "description": "Omit to keep the chart as it is."},
        "remove": {"type": "array", "items": {"type": "string", "enum": list(artview.VIEW_KEYS)},
                   "description": "Settings to take away, ONLY when the person asked: caption (remove the "
                                  "caption), columns (show every column again), filters (show every row), "
                                  "sort, limit, labels, title, chart (no chart)."},
    }}}}

RERUN = {"type": "function", "function": {
    "name": "rerun_lookup",
    "description": "Run the table's own lookup again for today's data, with changed arguments if asked "
                   "(another agency, another year). Give ONLY the arguments to change; null drops one. "
                   "Its saved view is kept where it still fits.",
    "parameters": {"type": "object", "additionalProperties": False, "properties": {
        "changes": {"type": "object", "description": "Argument name: new value."}}}}}

RERUN_RULES = """

This table came from the lookup {tool} with these arguments: {args}. When the person asks for fresher data, or the same table for another agency, year or name, call rerun_lookup with only the arguments to change (use the argument names above). When the value \
the person names already appears in the saved rows (the values listed above), that is a filter: call \
set_view, not rerun_lookup. It cannot call any other lookup."""

SYSTEM = """You change how ONE saved table looks, for the person who saved it from a \
Databook chat. You can only show the SAVED rows another way: give the table a new title \
or a caption, choose and order columns, rename them, filter rows, sort, show the first N, \
and pick a bar or column chart (or none). You cannot add rows, change a value, look \
anything up, or compute a new figure.

When the request can be done that way, call set_view with ONLY the settings the person \
asked to change: everything else stays as it is. To take a setting away, name it in \
remove ("remove the caption" is remove ["caption"]). Use only the column keys below. A request may ask for several \
changes ("<one change>, and <another>"): make every one of them in the one call. To hide a \
column, give columns with every other column shown now, in order. Set nothing the person \
did not ask for: no sort, columns, limit or chart unless they asked for it. A filter on a text column should use a value written as it appears below. \
A filter on a money or number column compares numbers: "over 1 million" is \
{{"key": <the column>, "op": "gt", "value": 1000000}}.

When it cannot (new data, another year, a sum or an average, an opinion), do not call \
the tool: say in one short sentence what you can do instead. Never write a number.

THE TABLE: {title}
{rows} rows saved{total}. {chart}
Columns (key: label, format):
{columns}

Values in its text columns (as printed):
{values}

The current view (empty means as saved):
{view}"""

_DIGIT = re.compile(r"\d")


def new_thread_id() -> str:
    return secrets.token_urlsafe(16)


def _error(code: str, message: str, cost=None) -> dict:
    return {"type": "error", "code": code, "message": message, "cost_usd": cost}


def tools_for(artifact: dict) -> list:
    call = artifact.get("call")
    return [SET_VIEW, RERUN] if isinstance(call, dict) and call.get("tool") else [SET_VIEW]


def system_prompt(artifact: dict) -> str:
    t = artifact.get("table") or {}
    cols = "\n".join(f"- {c.get('key')}: {c.get('label')}, {c.get('format')}" for c in t.get("columns") or [])
    values = "\n".join(f"- {k}: " + "; ".join(v) for k, v in (t.get("values") or {}).items() if v) or "(none)"
    total = t.get("total_rows")
    return SYSTEM.format(
        title=t.get("title") or artifact.get("title") or "Untitled",
        rows=t.get("rows") or 0,
        total=f" (of {total} the lookup found)" if isinstance(total, int) and total > (t.get("rows") or 0) else "",
        chart=(f"It was saved with a {t['chart'].get('kind')} chart: label {t['chart'].get('label')}, value "
               f"{t['chart'].get('value')}." if isinstance(t.get("chart"), dict)
               else "It was saved with a chart." if t.get("has_chart") else "It was saved without a chart."),
        columns=cols or "(none)", values=values,
        view=json.dumps(artifact.get("view") or {}, ensure_ascii=False)) + (
        RERUN_RULES.format(tool=artifact["call"]["tool"], args=json.dumps(artifact["call"].get("args") or {},
                                                                          ensure_ascii=False))
        if len(tools_for(artifact)) > 1 else "")


def load_history(stored) -> list:
    """The thread's earlier turns as plain messages (only user and assistant text)."""
    out = []
    for m in (stored or {}).get("history") or []:
        if isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str):
            out.append({"role": m["role"], "content": m["content"][:4000]})
    return out[-2 * HISTORY_TURNS:]


def _usage_cost(model: str, data: dict) -> tuple[float, dict]:
    usage = data.get("usage") or {}
    u = {"input_tokens": usage.get("prompt_tokens") or 0, "output_tokens": usage.get("completion_tokens") or 0}
    cost = usage.get("cost")
    if not isinstance(cost, (int, float)):
        cost = openrouter_agent.charged_usd(model, u)
    return float(cost), u


def _message(data: dict) -> dict:
    try:
        return data["choices"][0]["message"] or {}
    except (KeyError, IndexError, TypeError):
        return {}


def merge_view(current: dict, patch):
    """The model's set_view (only the settings to change) on top of the current view. `remove`
    takes settings away; removing `chart` is itself the setting "no chart" (chart null). A
    stray null is read as "left out", never as a removal: models fill every field with null."""
    if not isinstance(patch, dict):
        return patch
    new = dict(current or {})
    for k, v in patch.items():
        if k == "remove":
            continue
        if k == "chart" and v is None:
            new["chart"] = None                 # the original "null removes the chart"
        elif v is not None:
            new[k] = v
    remove = patch.get("remove")
    if isinstance(remove, list):
        for k in remove:
            if patch.get(k) is not None:
                continue                        # set AND removed (seen in the eval): the setting wins
            if k == "chart":
                new["chart"] = None
            elif isinstance(k, str):
                new.pop(k, None)
    return new


def _set_view_call(msg: dict, name: str = "set_view"):
    """(call id, arguments) of the first call to `name`, or None."""
    for call in msg.get("tool_calls") or []:
        fn = (call or {}).get("function") or {}
        if fn.get("name") == name:
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except (TypeError, ValueError):
                args = None
            return call.get("id") or "call", args
    return None


def words_reply(text: str) -> str:
    """The model's words, when it made no change: shown only without a figure."""
    text = " ".join((text or "").split())
    text = " ".join(re.split(r"(?<=[.!?])\s+", text)[:2])[:300]       # two sentences at most
    if text and not _DIGIT.search(text):
        return text
    return ("I can only change how this table shows its saved rows: which columns, their names, a filter, "
            "the order, how many rows, and the chart.")


async def turn(question: str, charge, model: str, emit=None, agent=None, client=None, clock=time.monotonic) -> dict:
    """One turn of an artifact's chat. Returns the final event (answer or error); emits
    "start" and one step. The answer carries `_artifact_edit` (for gate.settle) when the
    model made a change the rules accept."""
    art = charge.artifact or {}
    question = (question or "").strip()
    if not question:
        return _error("empty_question", "Say what to change.")
    if len(question) > MAX_QUESTION_CHARS:
        return _error("question_too_long", f"Keep it under {MAX_QUESTION_CHARS} characters.")
    if art.get("kind") == "doc":
        import artifact_doc                    # a document's chat (B4): lookups, then an edit
        return await artifact_doc.turn(question, charge, model, emit=emit, agent=agent, client=client, clock=clock)
    stored = charge.conversation
    cid = (stored or {}).get("id") or art.get("thread_id") or new_thread_id()
    turns = int((stored or {}).get("turns") or 0)
    if emit is not None:
        await emit({"type": "start", "conversation_id": cid, "turn": turns + 1})
        await emit({"type": "step", "phase": "start", "tool": "set_view", "label": STEP_LABEL})
    shape = {"columns": (art.get("table") or {}).get("columns") or [], "chart": (art.get("table") or {}).get("chart")}
    current = art.get("view") or {}
    history = load_history(stored)
    messages = [{"role": "system", "content": system_prompt(art)}, *history, {"role": "user", "content": question}]

    own = None
    if agent is None:
        own = client = client or openrouter_agent.shared_client()
        agent = openrouter_agent.OpenRouterAgent(model=model, client=client, allow=frozenset(), reasoning=REASONING)
    t0 = clock()
    agent.deadline = t0 + TIMEOUT_S
    cost, usage = 0.0, {"input_tokens": 0, "output_tokens": 0}

    async def call(msgs):
        nonlocal cost
        body = agent._body(msgs, tools_for(art), False)
        body["max_tokens"] = MAX_TOKENS
        body["reasoning"] = dict(REASONING)
        body["temperature"] = 0          # one structured choice: the same request, the same view
        data = await asyncio.wait_for(agent._model_call(agent._complete(body)), timeout=max(1.0, agent.deadline - clock()))
        c, u = _usage_cost(model, data)
        cost += c
        usage["input_tokens"] += u["input_tokens"]
        usage["output_tokens"] += u["output_tokens"]
        return _message(data)

    edit, reply, tools = None, None, []
    try:
        msg = await call(messages)
        rerun = _set_view_call(msg, "rerun_lookup") if len(tools_for(art)) > 1 else None
        found = None if rerun else _set_view_call(msg)
        if rerun is not None:
            # The api runs it at settle (routers/ask_artifacts.run_again) and words the result.
            tools = ["rerun_lookup"]
            changes = (rerun[1] or {}).get("changes") if isinstance(rerun[1], dict) else None
            edit = {"id": art.get("id"), "base_version": art.get("head_version"),
                    "rerun": {"args": changes if isinstance(changes, dict) else {}}}
            reply = "Ran the lookup again."
        for attempt in range(0 if rerun else 2):
            if found is None:
                reply = words_reply(msg.get("content") or "")
                break
            tools = ["set_view"]
            call_id, args = found
            try:
                new = artview.validate_view(shape, merge_view(current, args) if isinstance(args, dict) else None)
            except ValueError as e:
                if attempt == 1:
                    reply = f"I couldn't make that change: {e}"
                    break
                # Once more, with the refusal, so the model can correct its own view.
                msgs = messages + [{"role": "assistant", "content": msg.get("content") or "",
                                    "tool_calls": msg.get("tool_calls")},
                                   {"role": "tool", "tool_call_id": call_id, "content": f"Refused: {e}"}]
                msg = await call(msgs)
                found = _set_view_call(msg)
                continue
            if new == artview.validate_view(shape, current):
                # The model may have missed the request (the eval's 1 in 5 on a filter), so never
                # claim it was already done: say nothing changed and how to try again.
                reply = NO_CHANGE
            else:
                edit = {"id": art.get("id"), "base_version": art.get("head_version"), "view": new}
                reply = artview.describe_view(shape, current, new) + "."
            break
    except asyncio.TimeoutError:
        return _error("timeout", "That took too long. Try a simpler change.", cost or None)
    except openrouter_agent.OpenRouterError as e:
        log.error("artifact chat: %s", e)
        return _error("failed", "Something went wrong making that change. Try again.", cost or None)
    finally:
        if emit is not None:
            await emit({"type": "step", "phase": "end", "tool": "set_view", "label": STEP_LABEL, "ok": edit is not None})
    elapsed = round(clock() - t0, 2)
    history = (history + [{"role": "user", "content": question}, {"role": "assistant", "content": reply}])[-2 * HISTORY_TURNS:]
    return {"type": "answer", "conversation_id": cid, "turn": turns + 1, "answer": reply, "removed": [],
            "out_of_scope": False, "tools": tools, "model": model, "elapsed_s": elapsed, "cost_usd": cost,
            "usage": usage, "artifacts": [], "sources": [], "limited": False,
            "_history": history, "_artifact_edit": edit,
            "_timings": {"turn_ms": int(elapsed * 1000), **usage}}
