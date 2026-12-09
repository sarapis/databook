"""Run a project site's assistant over a question set, with its tools off and on
(owner, 2026-10-28; docs/eval/site-assistant-csr.csv).

    python site_eval.py PARTS.json QUESTIONS.csv OUT.json [--project civil-service-reform]

PARTS.json is the site as the api reads it (routers/site_connector.public_parts). Each
question runs twice through site_answer.answer: tools off (the site's text alone) and on
(scope.site_tools). Nothing is filed and no ticket is spent: this calls the model and the
MCP server directly, so run it where the agent runs (its OPENROUTER_API_KEY and
DATABOOK_MCP_URL). The answers are graded by a person against the set's `expect` column.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gate  # noqa: E402
import service  # noqa: E402
import site_answer  # noqa: E402


async def one(question: str, parts: list, project: str, name: str, tools: bool) -> dict:
    os.environ["ASK_SITE_TOOLS"] = "on" if tools else "off"
    charge = gate.Charge(0, None, None, mode="public", project=project, project_name=name, site_parts=parts)
    ev = await site_answer.answer(question, charge, service.MODEL)
    return {k: ev.get(k) for k in ("type", "answer", "message", "tools", "cost_usd", "elapsed_s", "removed",
                                   "limited", "sources")}


async def main(args) -> None:
    parts = json.load(open(args.parts, encoding="utf-8"))
    rows = list(csv.DictReader(open(args.questions, encoding="utf-8")))
    out = []
    for r in rows:
        rec = {**r}
        for arm in ("off", "on"):
            rec[arm] = await one(r["question"], parts, args.project, args.name, arm == "on")
        out.append(rec)
        print(f"{r['id']}: off {rec['off'].get('elapsed_s')}s, on {rec['on'].get('elapsed_s')}s "
              f"tools {rec['on'].get('tools')}", flush=True)
        json.dump(out, open(args.out, "w", encoding="utf-8"), indent=1, ensure_ascii=False)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("parts")
    p.add_argument("questions")
    p.add_argument("out")
    p.add_argument("--project", default="civil-service-reform")
    p.add_argument("--name", default="Civil Service Reform")
    asyncio.run(main(p.parse_args()))
