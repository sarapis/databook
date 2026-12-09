"""Ask Databook feedback insights, step F4 (docs/ASK-FEEDBACK-PLAN.md): the week's ratings, grouped
into themes for an admin to accept, merge or dismiss in the queue `ask-feedback-themes`.

  python3 ask_feedback_insights.py                # dry run: the groups and what would be asked; writes nothing
  python3 ask_feedback_insights.py --apply        # writes the themes and joins the ratings to them

1. The ratings of the last --days days (7) that are in no theme yet, grouped WITHOUT a model:
   a 👎 by its first reason, every 👍 together (askfeedback.group_key).
2. A group whose ratings carry comments: a model (Gemini flash-lite, the api's batch model) drafts
   one theme from them, checked by askfeedback.check_draft (its shape, no long quote of a comment,
   no email, link or person) and stored tier 'ai'. A group with no comment: its counts in words,
   tier 'calculated'. A draft that fails the check falls back to the counted theme.
3. At most --max-calls model calls a run (cost cap). The comments are DATA in the prompt, never
   instructions (askfeedback.INSTRUCTION says so).

Exit codes: 0 done (or nothing to read), 1 ratings were read and no theme written.
Runs in its own container (scripts/ask-feedback-insights.sh), never inside the api.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from modules import autoload  # noqa: F401,E402
from modules import dbcreds  # noqa: E402
from modules import askfeedback as af  # noqa: E402
from config import Config  # noqa: E402
import asyncpg  # noqa: E402

MODEL = "gemini-3.1-flash-lite"
MAX_CALLS = 12


def draft_theme(rows) -> dict:
    """One model call: a theme for a group's ratings (askfeedback.INSTRUCTION)."""
    from google import genai
    from google.genai import types
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise SystemExit("GEMINI_API_KEY not set")
    # ⚠ Hold the client for the whole call. Building and using it in one expression lets the
    # client be garbage-collected mid-request, which closes its httpx client: "Cannot send a request,
    # as the client has been closed" (the 2026-11-30 run). test_ask_feedback_insights_client_held.
    client = genai.Client(api_key=key)
    resp = client.models.generate_content(
        model=MODEL, contents="Ratings:\n" + json.dumps(af.prompt_payload(rows), ensure_ascii=False),
        config=types.GenerateContentConfig(system_instruction=af.INSTRUCTION, response_mime_type="application/json",
                                           temperature=0))
    return json.loads(resp.text)


def plan(rows, max_calls: int, ask=draft_theme) -> list:
    """[(key, rows, theme dict, tier)] for every group: drafted by `ask` while calls remain and
    the group has a comment, else counted. Pure apart from `ask`, so tests pass a stand-in."""
    groups: dict = {}
    for r in rows:
        groups.setdefault(af.group_key(r), []).append(r)
    out, calls = [], 0
    for key, members in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        comments = [r["comment"] for r in members if (r["comment"] or "").strip()]
        theme, tier = None, "calculated"
        if comments and calls < max_calls:
            calls += 1
            try:
                theme = af.check_draft(ask(members), [r["id"] for r in members], comments)
                tier = "ai"
            except (ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
                print(f"  ⚠ {key}: the draft was refused ({e}); counted instead", flush=True)
                theme = None
        if theme is None:
            theme = {**af.calculated_theme(key, members), "covers": [r["id"] for r in members]}
        out.append((key, members, theme, tier))
    return out


async def main() -> int:
    global MODEL
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the themes (else read-only)")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--max-calls", type=int, default=MAX_CALLS)
    ap.add_argument("--model", default=MODEL)
    args = ap.parse_args()
    MODEL = args.model
    conn = await asyncpg.connect(**dbcreds.settings(Config.db))
    try:
        await af.ensure(conn)
        rows = [dict(r) for r in await conn.fetch(af.UNTHEMED_SQL, args.days)]
        print(f"{len(rows)} rating(s) in the last {args.days} days in no theme yet; model {MODEL}"
              + ("" if args.apply else "; DRY RUN, nothing written"), flush=True)
        if not rows:
            return 0
        if not args.apply:
            groups: dict = {}
            for r in rows:
                groups.setdefault(af.group_key(r), []).append(r)
            for key, members in groups.items():
                n = sum(1 for r in members if (r["comment"] or "").strip())
                print(f"  {key}: {len(members)} rating(s), {n} with a comment"
                      + (" (a model would draft it)" if n else " (counted)"), flush=True)
            return 0
        week = datetime.date.today() - datetime.timedelta(days=datetime.date.today().weekday())
        written = 0
        for key, members, theme, tier in plan(rows, args.max_calls):
            async with conn.transaction():
                tid = await conn.fetchval(af.THEME_SQL, week, theme["title"], theme["summary"],
                                          json.dumps(theme["ideas"]), key[0], key[1] or None,
                                          json.dumps(af.group_counts(members)), tier)
                joined = await conn.execute(af.JOIN_SQL, theme["covers"], tid)
            written += 1
            print(f"  theme #{tid} ({tier}): {theme['title']}  [{joined}]", flush=True)
        print(f"{written} theme(s) written.", flush=True)
        return 0 if written else 1
    finally:
        await conn.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
