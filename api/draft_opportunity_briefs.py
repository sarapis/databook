"""Draft the AI briefs AHEAD, so public Opportunities entries are not empty (plan step 3).

    docker compose run --rm --no-deps -T --entrypoint python api draft_opportunity_briefs.py
    docker compose run --rm --no-deps -T --entrypoint python api draft_opportunity_briefs.py --apply --renewals 100

docs/OPPORTUNITIES-PLAN.md §5 step 3: "Briefs are drafted ahead for every technology
solicitation and the soonest renewals, about $0.01 each, so entries aren't empty."

WHAT IT DRAFTS (each through the SAME function the Workspace uses, so a brief is made
once per version of its facts and never twice):
  - every upcoming technology solicitation without a draft for its current facts:
    routers/solicitation_briefs.draft_for (flash-lite + the grounding check);
  - the `--renewals N` soonest contracts of the Renewal Review Queue without AI
    research questions: routers/contract_review._ai_questions_for.
Both are shown PUBLICLY on the entry page, marked AI (owner ruling 1).

⚠ It COSTS MONEY (a Gemini call per brief, ~COST_EACH): the default is a dry run that
says how many it would make and the estimated cost, and writes nothing. `--max` caps a
run. It stops after MAX_FAILURES failures in a row (a missing key, a quota) and exits
non-zero when it was asked to draft and drafted nothing.

The lists are read from the running api (OPPORTUNITY_API, default http://api:8000), as
build_opportunity_links.py reads them.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "modules"))

from modules import autoload  # noqa: E402,F401 - loads env.yaml into Config

API = os.environ.get("OPPORTUNITY_API", "http://api:8000")
UA = "databook-opportunity-briefs/1 (+https://databook.nyc)"
# The plan's figure per brief (flash-lite, ~1.2k tokens out). An ESTIMATE for the dry
# run's arithmetic, not a measurement: the billing console is the record.
COST_EACH = 0.01
MAX_FAILURES = 3


def _get(path):
    req = urllib.request.Request(API + path, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)


def plan(renewals: int) -> dict:
    """{"upcoming": [epin...], "renewal": [contract_id...]}: what this run would draft."""
    sols = _get("/oce/digital-reform/solicitations")
    if not sols.get("available"):
        raise SystemExit("solicitations are not classified yet: nothing to draft")
    epins = [r["epin"] for r in sols.get("rows") or [] if r.get("epin")]
    cids = []
    if renewals > 0:
        d = _get(f"/oce/opportunities?kind=renewal&sort=soonest&limit={min(renewals, 500)}")
        cids = [e["id"] for e in d.get("rows") or []][:renewals]
    return {"upcoming": epins, "renewal": cids}


async def _have(epins, cids) -> tuple:
    """(epins with ANY draft, contract ids with ANY AI questions): skipped by a dry run's
    count. The apply path asks the shared function, which also skips a current one."""
    from postgrex import PostgresModelAsync
    have_s, have_r = set(), set()
    try:
        have_s = {r["epin"] for r in await PostgresModelAsync.select_safe(
            "SELECT DISTINCT epin FROM solicitation_brief WHERE epin = ANY($1::text[])", [list(epins)]) or []}
    except Exception:  # noqa: BLE001 - a fresh database: nothing drafted yet
        pass
    try:
        have_r = {r["contract_id"] for r in await PostgresModelAsync.select_safe(
            "SELECT DISTINCT contract_id FROM review_question_ai WHERE contract_id = ANY($1::text[])",
            [list(cids)]) or []}
    except Exception:  # noqa: BLE001
        pass
    return have_s, have_r


async def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="make the drafts (costs money; default: report only)")
    ap.add_argument("--renewals", type=int, default=100, help="the N soonest renewals to draft (default 100)")
    ap.add_argument("--max", type=int, default=300, help="at most this many model calls in one run")
    args = ap.parse_args(argv)
    todo = plan(args.renewals)
    have_s, have_r = await _have(todo["upcoming"], todo["renewal"])
    new_s = [e for e in todo["upcoming"] if e not in have_s]
    new_r = [c for c in todo["renewal"] if c not in have_r]
    n = min(len(new_s) + len(new_r), args.max)
    print(f"upcoming technology solicitations {len(todo['upcoming'])} ({len(new_s)} without a draft); "
          f"soonest renewals {len(todo['renewal'])} ({len(new_r)} without AI questions); "
          f"this run: up to {n} model call(s), estimated ${n * COST_EACH:.2f} at ${COST_EACH} each")
    if not args.apply:
        print("dry run: nothing drafted, nothing written")
        return 0
    from routers import solicitation_briefs as sbr
    from routers import contract_review as crv
    made = failed = streak = calls = 0
    for kind, ids in (("upcoming", new_s), ("renewal", new_r)):
        for eid in ids:
            if calls >= args.max:
                break
            calls += 1
            try:
                if kind == "upcoming":
                    out = await sbr.draft_for(eid)
                    ok = bool(out.get("draft"))
                else:
                    await crv._ensure()
                    data = _get(f"/oce/digital-reform/review/{eid}")
                    out = await crv._ai_questions_for(data) if data.get("contract") else {"unavailable": True}
                    ok = not out.get("unavailable")
            except Exception as exc:  # noqa: BLE001 - one failure is reported, the run goes on
                print(f"  {kind} {eid}: failed: {exc}")
                ok = False
            if ok:
                made, streak = made + 1, 0
            else:
                failed, streak = failed + 1, streak + 1
                if streak >= MAX_FAILURES:
                    print(f"{MAX_FAILURES} failures in a row: stopping (a key, a quota?)")
                    break
        if streak >= MAX_FAILURES:
            break
    print(f"drafted {made}, failed {failed}, model calls {calls}")
    return 0 if made or not (new_s or new_r) else 2


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
