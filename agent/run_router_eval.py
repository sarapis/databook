#!/usr/bin/env python3
"""Measure the Ask Databook router (router.py) on docs/eval/router-set.csv.

Each row names the area(s) a right route may pick (`areas`, `|`-separated: a
question either area answers well lists both). Labels are the MCP tool groups the
question belongs to; a label the current router has no area for (budget, capital,
council, places, organizations, notices, about: groups not yet in the chat) counts
as `out_of_scope` today, so the same rows measure the router before and after a group
joins (docs/ASK-TOOL-ROUTING-PLAN.md). A follow-up (`follow_up_of`) is
routed with its parent's question as the earlier one, as the chat does.

Reported, per model (docs/ASK-DATABOOK-PROCUREMENT-PLAN.md P0.2):
  - accuracy: the route is one of the row's areas;
  - for each confidence threshold: how many routes are CONFIDENT, and of those
    how many are WRONG (the costly case: the turn would offer the wrong tools;
    below the threshold a turn gets every enabled area's tools instead);
  - calibration: accuracy within confidence buckets;
  - stability over --repeat runs (temperature 0 is not a promise of determinism);
  - latency p50/p95 and cost per question.
Results land in agent/results/<date>-router-<model>.jsonl.

    python3 run_router_eval.py                       # dry run: counts rows, spends nothing
    python3 run_router_eval.py --yes                 # router.MODEL, once
    python3 run_router_eval.py --yes --model gemini-3.5-flash-lite --repeat 3

⚠ Spends real money (about $0.0001 a row on flash-lite).
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import datetime
import json
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gemini_agent  # noqa: E402
import router  # noqa: E402

SET = os.path.join(HERE, "..", "docs", "eval", "router-set.csv")
THRESHOLDS = (0.5, 0.7, 0.8, 0.85, 0.9, 0.95, 0.99)
# The MCP's tool groups (api/mcp_server.py TOOL_GROUPS) plus the router's own area names:
# a label outside both is a typo, never silently "out_of_scope".
GROUPS = {"about", "organizations", "procurement", "technology", "jobs", "budget", "capital",
          "council", "notices", "places"}
# Router v2 routes to the groups themselves. Rows written for v1 carry its area names, which map
# 1:1 onto groups (scope.AREA_GROUP), so every row measures v2 with no relabelling.
AREA_TO_GROUP = {"digital_services": "technology", "civil_service": "jobs", "procurement": "procurement"}
# v1's view (an area per group it answered): kept for the v1 comparison below.
GROUP_AREA = {"technology": "digital_services", "jobs": "civil_service"}
V1_AREAS = ("digital_services", "procurement", "civil_service", "out_of_scope")
BUCKETS = ((0.0, 0.7), (0.7, 0.9), (0.9, 0.95), (0.95, 0.99), (0.99, 1.01))


def load(only=None):
    rows = list(csv.DictReader(open(SET, encoding="utf-8")))
    by_id = {r["id"]: r for r in rows}
    for r in rows:
        labels = set(r["areas"].split("|"))
        assert labels <= GROUPS | set(V1_AREAS), r
        # v2: the groups a right route may name (out_of_scope stays itself).
        r["allowed"] = {AREA_TO_GROUP.get(a, a) for a in labels}
        # v1: a group it has no area for counted as out_of_scope.
        v1 = {GROUP_AREA.get(a, a) for a in labels}
        r["allowed_v1"] = {a if a in V1_AREAS else "out_of_scope" for a in v1}
        r["earlier"] = [by_id[r["follow_up_of"]]["question"]] if r["follow_up_of"] else []
    return [r for r in rows if not only or r["id"] in only]


def _offered(route) -> int:
    """How many tools the turn would offer for this route (scope.route_tools on the server's map)."""
    import scope
    return len(scope.route_tools(route))


async def run(rows, model, repeat, concurrency):
    client = gemini_agent.genai.Client(api_key=gemini_agent.gemini_api_key())
    _load_map()
    slots = asyncio.Semaphore(concurrency)

    async def one(row, n):
        async with slots:
            r = await router.route(client, row["question"], row["earlier"], model=model)
        import scope
        picked = {r.area} if r.area and r.confidence >= scope.CONFIDENCE_THRESHOLD else set()
        if picked and r.second and r.second_confidence >= scope.CONFIDENCE_THRESHOLD:
            picked.add(r.second)
        return {"id": row["id"], "run": n, "areas": row["areas"], "area": r.area, "confidence": r.confidence,
                "second": r.second, "second_confidence": r.second_confidence,
                "right": r.area in row["allowed"],
                # a row's labels are groups that EACH answer it well: covered = a confident pick is one of them
                "covered": bool(picked & row["allowed"]),
                "offered": _offered(r), "elapsed_s": r.elapsed_s, "cost_usd": r.cost_usd, "error": r.error}
    return await asyncio.gather(*(one(row, n) for n in range(repeat) for row in rows))


def _load_map():
    """The server's map, as the tests build it from api/mcp_server.py (nothing switched off)."""
    import scope
    if not scope.groups_loaded():
        sys.path.insert(0, os.path.join(HERE, "tests"))
        import server_map
        scope.load_groups(server_map.payload())


def report(results, rows, model):
    n = len(results)
    ok = [r for r in results if not r["error"]]
    right = sum(r["right"] for r in results)
    print(f"\n== {model}: {n} routes ({len(rows)} rows × {n // len(rows)}), {n - len(ok)} failed")
    print(f"accuracy {right}/{n} = {right / n:.1%}")
    import scope
    t = scope.CONFIDENCE_THRESHOLD
    conf = [r for r in ok if r["confidence"] >= t and r["area"] != "out_of_scope"]
    print(f"at the {t} threshold: {len(conf)} narrowed ({len(conf) / n:.0%}), "
          f"{sum(not r['right'] for r in conf)} to a wrong group, "
          f"{sum(not r['covered'] for r in conf)} with no right group among the picks")
    offered = [r["offered"] for r in results]
    print(f"tools offered per turn: median {statistics.median(offered):.0f}, mean {statistics.mean(offered):.1f}, "
          f"max {max(offered)} (every tool: {len(scope.chat_tools(scope.ENABLED_AREAS))})")
    print("\nthreshold  confident  wrong-while-confident  fallback (both areas' tools)")
    for t in THRESHOLDS:
        conf = [r for r in ok if r["confidence"] >= t and r["area"] != "out_of_scope"]
        wrong = [r for r in conf if not r["right"]]
        print(f"  {t:<8} {len(conf):>4} ({len(conf) / n:.0%})   {len(wrong):>3}"
              f"{'  ' + ', '.join(sorted({w['id'] for w in wrong})) if wrong else ''}"
              f"   {n - len(conf)} ({(n - len(conf)) / n:.0%})")
    print("\ncalibration (all areas)")
    for lo, hi in BUCKETS:
        b = [r for r in ok if lo <= r["confidence"] < hi]
        if b:
            print(f"  [{lo:.2f}, {min(hi, 1):.2f}{']' if hi > 1 else ')'}  n={len(b):>3}  "
                  f"right {sum(r['right'] for r in b) / len(b):.0%}  mean confidence "
                  f"{statistics.mean(r['confidence'] for r in b):.2f}")
    print("\nby expected area")
    for areas in sorted({r["areas"] for r in rows}):
        b = [r for r in results if r["areas"] == areas]
        print(f"  {areas:<30} {sum(r['right'] for r in b)}/{len(b)}")
    wrong = sorted({r["id"] for r in results if not r["right"]})
    if wrong:
        print("\nwrong routes")
        for i in wrong:
            rs = [r for r in results if r["id"] == i]
            q = next(row["question"] for row in rows if row["id"] == i)
            print(f"  {i:<5} expected {rs[0]['areas']:<30} got "
                  + ", ".join(f"{r['area']}@{r['confidence']:.2f}" for r in rs) + f"   {q[:70]}")
    runs = n // len(rows)
    if runs > 1:
        unstable = [row["id"] for row in rows
                    if len({r["area"] for r in results if r["id"] == row["id"]}) > 1]
        print(f"\nstability: {len(rows) - len(unstable)}/{len(rows)} rows routed the same in all {runs} runs"
              + (f" (changed: {', '.join(unstable)})" if unstable else ""))
    lat = sorted(r["elapsed_s"] for r in ok)
    if lat:
        print(f"\nlatency p50 {statistics.median(lat):.2f}s  p95 {lat[int(0.95 * (len(lat) - 1))]:.2f}s  "
              f"max {lat[-1]:.2f}s")
    print(f"cost per question ${statistics.mean(r['cost_usd'] for r in results):.6f}  "
          f"(total ${sum(r['cost_usd'] for r in results):.4f})")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--yes", action="store_true", help="actually run (spends API credit)")
    ap.add_argument("--model", default=router.MODEL)
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--only", help="comma-separated row ids")
    args = ap.parse_args()
    rows = load(set(args.only.split(",")) if args.only else None)
    if not args.yes:
        print(f"{len(rows)} rows × {args.repeat} on {args.model}; dry run, nothing spent (add --yes)")
        return
    results = asyncio.run(run(rows, args.model, args.repeat, args.concurrency))
    out = os.path.join(HERE, "results")
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, f"{datetime.date.today().isoformat()}-router-{args.model}.jsonl")
    with open(path, "w", encoding="utf-8") as fh:
        for r in results:
            fh.write(json.dumps(r) + "\n")
    report(results, rows, args.model)
    print(f"\nresults: {path}")


if __name__ == "__main__":
    main()
