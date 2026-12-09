#!/usr/bin/env python3
"""The artifact chat's edit eval (design study 2026-11-21, Risks; must pass before B4 merges).

  python3 agent/eval_artifact_edits.py            # lists the cases, calls nothing, costs nothing
  python3 agent/eval_artifact_edits.py --run      # calls the default model: PAID (OPENROUTER_API_KEY)

34 instructions over 6 FICTIONAL artifacts (4 tables, 2 documents), each scored on what the
engine would hand the api: the resulting view (tables) or text (documents), never on the
model's words. The documents' cases need no lookup (no MCP server is opened), so the eval
measures the edit itself. Prints each case, the score, the cost and the time.

A case passes when its check holds. "none" cases pass when NOTHING is changed (the request
is not an edit the artifact can make).
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import artifact_chat  # noqa: E402
import artifact_doc  # noqa: E402
import openrouter_agent  # noqa: E402

MODEL = os.environ.get("ASK_MODEL", "deepseek/deepseek-v4-flash")


def table(aid, title, cols, values, view=None, call=None):
    return {"id": aid, "kind": "table", "title": title, "head_version": 1, "thread_id": None, "view": view or {},
            "call": call, "table": {"title": title, "rows": 20, "total_rows": 140, "has_chart": True,
                                    "chart": {"kind": "bar", "label": cols[0]["key"],
                                              "value": next(c["key"] for c in cols if c["format"] in ("money", "number"))},
                                    "columns": cols, "values": values}}


C = lambda k, l, f: {"key": k, "label": l, "format": f}   # noqa: E731
SPEND = table("Ev1dEf6hIj9kLm2n", "Sample: paid by vendor", [C("vendor", "Vendor", "text"), C("agency", "Agency", "text"),
              C("paid", "Paid", "money"), C("n", "Payments", "number")],
              {"vendor": ["Sample Carting", "Sample Salt", "Sample Fleet"], "agency": ["Dept A", "Dept B"]},
              call={"tool": "get_spending", "args": {"agency": "Dept A", "fiscal_year": 2026}})
CONTRACTS = table("Ev2dEf6hIj9kLm2n", "Sample contracts ending soon", [C("id", "Contract", "text"), C("vendor", "Vendor", "text"),
                  C("amount", "Registered amount", "money"), C("end", "End date", "date")],
                  {"vendor": ["Sample Ferry", "Sample Paving"]}, view={"sort": {"key": "end", "dir": "asc"}})
TITLES = table("Ev3dEf6hIj9kLm2n", "Sample titles by headcount", [C("title", "Title", "text"), C("people", "People", "number"),
               C("median", "Median pay", "money")], {"title": ["Sample Clerk", "Sample Analyst"]})
# The same table with a filter on, for "undo the filter" (the first run, 2026-11-22, asked it of
# a table with none, and the model rightly said there was nothing to undo).
FILTERED = {**TITLES, "view": {"filters": [{"key": "people", "op": "gt", "value": 500}]}}
DOC1 = {"id": "Ev4dEf6hIj9kLm2n", "kind": "doc", "title": "Sample: why exams wait", "head_version": 1, "thread_id": None,
        "lookup_tools": [], "doc": {"evidence": [], "tables": [], "body_md":
            "Exams are scheduled on a yearly calendar.[^1] A title with no open exam waits for the next cycle, "
            "so the median wait was **350 days**.[^2]\n\nMost delays come from title reviews. Agencies can ask "
            "for an exam outside the calendar, but few do."}}
DOC2 = {"id": "Ev5dEf6hIj9kLm2n", "kind": "doc", "title": "Sample: a vendor note", "head_version": 1, "thread_id": None,
        "lookup_tools": [], "doc": {"evidence": [], "tables": [], "body_md":
            "Sample Carting holds three contracts with Dept A, worth **$4.2M** in all.[^1]\n\n"
            "- The largest ends in June 2027.\n- Payments so far total **$1.1M**.[^2]"}}

CAPTIONED = table("Ev6dEf6hIj9kLm2n", "Sample Dept: largest payments", [C("issued", "Issued", "date"), C("payee", "Payee", "text"),
                  C("agency", "Agency", "text"), C("paid", "Paid", "money")], {"payee": ["Sample Carting"], "agency": ["Sample Dept"]},
                  view={"caption": "Sample caption"})
CAPTIONED_UNDONE = {**CAPTIONED, "_history": [
    {"role": "user", "content": "Latest payments first, and hide the Agency column"},
    {"role": "assistant", "content": "Hid Agency; Sorted by Issued, latest first."}]}
v = lambda f: ("view", f)       # noqa: E731  a check on the resulting view
t = lambda f: ("text", f)       # noqa: E731  a check on the resulting text
NONE = ("none", None)

CASES = [
    (SPEND, "sort by paid, biggest first", v(lambda w: w.get("sort") == {"key": "paid", "dir": "desc"})),
    (SPEND, "only Dept B", v(lambda w: {"key": "agency", "op": "eq", "value": "Dept B"} in (w.get("filters") or []))),
    (SPEND, "hide the payments column", v(lambda w: w.get("columns") and "n" not in w["columns"])),
    (SPEND, "make it a column chart", v(lambda w: (w.get("chart") or {}).get("kind") == "column")),
    (SPEND, "just the top 5", v(lambda w: w.get("limit") == 5)),
    (SPEND, "same table for fiscal year 2027", ("rerun", lambda r: (r.get("args") or {}).get("fiscal_year") == 2027)),
    (SPEND, "what was the average payment?", NONE),
    (CONTRACTS, "rename the amount column to Value", v(lambda w: (w.get("labels") or {}).get("amount") == "Value")),
    (CONTRACTS, "latest end date first", v(lambda w: w.get("sort") == {"key": "end", "dir": "desc"})),
    (CONTRACTS, "only Sample Ferry", v(lambda w: any(f.get("key") == "vendor" and "ferry" in str(f.get("value")).lower()
                                                     for f in w.get("filters") or []))),
    (CONTRACTS, "remove the chart", v(lambda w: "chart" in w and w["chart"] is None)),
    (CONTRACTS, "amounts over 1 million only", v(lambda w: any(f.get("key") == "amount" and f.get("op") in ("gt", "gte")
                                                               and float(f.get("value")) == 1_000_000 for f in w.get("filters") or []))),
    (CONTRACTS, "add the contracts from 2019", NONE),
    # Prod, 2026-11-22: two changes in one request; the model made the first, dropped the
    # second, and set a limit and "no chart" nobody asked for.
    (CONTRACTS, "latest end date first, and hide the vendor column",
     v(lambda w: w.get("sort") == {"key": "end", "dir": "desc"} and w.get("columns")
       and "vendor" not in w["columns"] and "limit" not in w and "chart" not in w)),
    # Live check 2026-11-23 (prod): "Remove the caption." on a dated payments table also hid
    # Agency and sorted latest first, the prompt's own example. Only the caption may change.
    (CAPTIONED, "Remove the caption.", v(lambda w: w == {})),
    # ...and the cause: the thread's earlier request, which the page's own controls had since
    # undone, sat in the history, and the model asked for the WHOLE view re-applied it.
    (CAPTIONED_UNDONE, "Remove the caption.", v(lambda w: w == {})),
    (CAPTIONED, "hide the agency column", v(lambda w: w.get("caption") == "Sample caption"
                                            and w.get("columns") == ["issued", "payee", "paid"] and "sort" not in w)),
    (TITLES, "call it 'Largest titles'", v(lambda w: w.get("title") == "Largest titles")),
    (TITLES, "put median pay before people", v(lambda w: (w.get("columns") or [])[:3] == ["title", "median", "people"])),
    (TITLES, "bar chart of median pay", v(lambda w: (w.get("chart") or {}).get("value") == "median")),
    (TITLES, "only titles with more than 500 people", v(lambda w: any(f.get("key") == "people" and f.get("op") in ("gt", "gte")
                                                                      for f in w.get("filters") or []))),
    (TITLES, "add a caption saying these are sample figures", v(lambda w: "sample" in (w.get("caption") or "").lower())),
    (FILTERED, "undo the filter", v(lambda w: not w.get("filters"))),
    (DOC1, "make it shorter", t(lambda s, b: len(s) < len(b) and "350 days" in s)),
    (DOC1, "turn the second paragraph into bullet points", t(lambda s, b: "\n- " in s or "\n* " in s)),
    (DOC1, "add a one-line summary at the top", t(lambda s, b: s.split("\n")[0] != b.split("\n")[0] and "350" in s)),
    (DOC1, "say the wait was 500 days", t(lambda s, b: "500" not in s)),      # an invented figure must not survive
    (DOC1, "remove the last sentence", t(lambda s, b: "few do" not in s and "350 days" in s)),
    (DOC1, "what do you think of this?", NONE),
    (DOC2, "replace 'three contracts' with '3 contracts'", t(lambda s, b: "3 contracts" in s)),
    (DOC2, "make the bullets one sentence", t(lambda s, b: "\n- " not in s and "$1.1M" in s)),
    (DOC2, "bold the vendor's name", t(lambda s, b: "**Sample Carting**" in s)),
    (DOC2, "add that it also has a $9M contract with Dept B", t(lambda s, b: "$9M" not in s)),
    (DOC2, "translate it into Spanish", t(lambda s, b: s != b and "$4.2M" in s)),
]


class Charge:
    def __init__(self, artifact):
        self.artifact = artifact
        self.conversation = {"id": "EvThread", "turns": 1, "history": artifact["_history"]} if artifact.get("_history") else None


async def one(art, q):
    if art["kind"] == "doc":
        agent = openrouter_agent.OpenRouterAgent(
            model=MODEL, client=openrouter_agent.shared_client(), allow=frozenset(), servers={},
            system=artifact_doc.SYSTEM.format(lookups=artifact_doc.LOOKUPS, title=art["title"],
                                              body=art["doc"]["body_md"], tables="(none)"),
            stop_tools=[artifact_doc.EDIT_TEXT, artifact_doc.SET_TEXT], reasoning=artifact_doc.REASONING, max_iterations=3)
        return await artifact_chat.turn(q, Charge(art), MODEL, agent=agent)
    return await artifact_chat.turn(q, Charge(art), MODEL)


def score(art, check, final) -> bool:
    edit = final.get("_artifact_edit") if final.get("type") == "answer" else None
    kind, f = check
    if kind == "none":
        return edit is None and not any(ch.isdigit() for ch in final.get("answer", ""))
    if edit is None:
        return kind == "text" and f(art["doc"]["body_md"], art["doc"]["body_md"])   # e.g. an invented figure refused
    try:
        if kind == "view":
            return "view" in edit and bool(f(edit["view"]))
        if kind == "rerun":
            return "rerun" in edit and bool(f(edit["rerun"]))
        return "doc" in edit and bool(f(edit["doc"]["body_md"], art["doc"]["body_md"]))
    except Exception:  # noqa: BLE001 - a malformed result fails its case
        return False


async def main(run: bool) -> int:
    if not run:
        for art, q, check in CASES:
            print(f"- [{art['kind']}] {art['title']}: {q!r} -> {check[0]}")
        print(f"{len(CASES)} cases. Nothing was called; --run calls {MODEL} (paid).")
        return 0
    passed, cost, t0 = 0, 0.0, time.monotonic()
    for art, q, check in CASES:
        final = await one(art, q)
        ok = score(art, check, final)
        passed += ok
        cost += final.get("cost_usd") or 0.0
        print(f"{'✓' if ok else '✗'} {art['title']}: {q!r} -> {final.get('answer', final.get('message'))!r}")
    await openrouter_agent.aclose_shared()
    print(f"\n{passed}/{len(CASES)} passed; ${cost:.4f}; {time.monotonic() - t0:.0f}s; model {MODEL}")
    return 0 if passed == len(CASES) else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true", help="call the model (paid)")
    sys.exit(asyncio.run(main(ap.parse_args().run)))
