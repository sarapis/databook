"""Score an AI helper against its eval suite (docs/AI-HELPERS-PLAN.md §5; owner decision 3: a
helper's answers are judged and improved like chat answers).

    python helper_eval.py --suite job-finder OUT.json [--model M] [--status all]

The suite is agent/helper_evals/<suite>.csv, one row per case:
  id, status (proposed | approved), kind (suggest | refuse), request, education, min_pay, exam_ok,
  expect_any (title codes, |-separated: at least one must be suggested), forbid (codes that must
  not be), note.
It is NOT the chat's eval_test_set.csv (that set changes only through reviewed proposals); a
case reaches it from the review queue's "Make it a test case" and is `proposed` until a second
person marks it `approved`. By default only approved cases score; --status all runs drafts too.

Each case runs through helper_run.run (the helper's own prompt, tools and lookup cap) with no
ticket and nothing filed, so run it where the agent runs (OPENROUTER_API_KEY, DATABOOK_MCP_URL).
Scores per case: hit (an expected code suggested), forbidden (a forbidden code suggested),
removed (grounding removed a sentence), refused (off_purpose). A suggest case passes on a hit
with no forbidden code; a refuse case passes only when refused.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

FIELDS = ("id", "status", "kind", "request", "education", "min_pay", "exam_ok", "expect_any", "forbid", "note")
KINDS = ("suggest", "refuse")
STATUSES = ("proposed", "approved")


def suite_path(suite: str) -> str:
    return os.path.join(HERE, "helper_evals", f"{suite}.csv")


def codes(cell: str) -> set:
    return {c.strip().upper() for c in (cell or "").split("|") if c.strip()}


def load(suite: str, status: str = "approved") -> list[dict]:
    with open(suite_path(suite), encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return [r for r in rows if status == "all" or r.get("status") == status]


def inputs(row: dict) -> dict:
    out = {}
    if (row.get("min_pay") or "").strip().isdigit():
        out["min_pay"] = int(row["min_pay"])
    if row.get("education"):
        out["education"] = row["education"].strip()
    if row.get("exam_ok") in ("0", "1"):
        out["exam_ok"] = row["exam_ok"] == "1"
    return out


def score(row: dict, event: dict) -> dict:
    """One case's score from the run's answer event (helper_run.run's shape)."""
    h = event.get("_helper") or {}
    got = [s.get("key") for s in h.get("suggestions") or [] if isinstance(s, dict)]
    refused = bool(event.get("out_of_scope"))
    expected, forbidden = codes(row.get("expect_any")), codes(row.get("forbid"))
    hit = sorted(expected & set(got))
    bad = sorted(forbidden & set(got))
    if event.get("type") != "answer":
        ok = False
    elif row.get("kind") == "refuse":
        ok = refused
    else:
        ok = bool(hit) and not bad and not refused
    return {"id": row.get("id"), "kind": row.get("kind"), "ok": ok, "got": got, "hit": hit, "forbidden": bad,
            "refused": refused, "removed": len(event.get("removed") or []), "error": event.get("code"),
            "tools": event.get("tools"), "cost_usd": event.get("cost_usd"), "elapsed_s": event.get("elapsed_s")}


def summary(scores: list[dict]) -> dict:
    n = len(scores)
    by = {k: [s for s in scores if s["kind"] == k] for k in KINDS}
    return {"cases": n, "passed": sum(s["ok"] for s in scores),
            "suggest_hit": f"{sum(s['ok'] for s in by['suggest'])}/{len(by['suggest'])}",
            "refuse_ok": f"{sum(s['ok'] for s in by['refuse'])}/{len(by['refuse'])}",
            "with_forbidden": sum(bool(s["forbidden"]) for s in scores),
            "with_removed": sum(bool(s["removed"]) for s in scores),
            "errors": sum(bool(s["error"]) for s in scores),
            "cost_usd": round(sum(s["cost_usd"] or 0 for s in scores), 4)}


async def main(args) -> None:
    import gate
    import helper_run
    import service
    rows = load(args.suite, args.status)
    if not rows:
        sys.exit(f"no {args.status} cases in {suite_path(args.suite)}")
    out = []
    for r in rows:
        charge = gate.Charge(0, None, None, mode="helper", helper=args.suite, helper_input=inputs(r))
        ev = await helper_run.run(r["request"], charge, args.model or service.MODEL)
        s = score(r, ev)
        out.append(s)
        print(f"{s['id']}: {'pass' if s['ok'] else 'FAIL'} got {s['got']} hit {s['hit']}"
              f"{' forbidden ' + str(s['forbidden']) if s['forbidden'] else ''}", flush=True)
        json.dump({"suite": args.suite, "scores": out}, open(args.out, "w", encoding="utf-8"), indent=1)
    result = {"suite": args.suite, "model": args.model or service.MODEL, "summary": summary(out), "scores": out}
    json.dump(result, open(args.out, "w", encoding="utf-8"), indent=1)
    print(json.dumps(result["summary"]))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--suite", default="job-finder")
    p.add_argument("out")
    p.add_argument("--model", default=None)
    p.add_argument("--status", default="approved", choices=("approved", "proposed", "all"))
    asyncio.run(main(p.parse_args()))
