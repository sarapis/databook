"""Match every name that spells out a community board to THAT board, in the
register and in every normalizer dataset that holds the name.

    python apply_community_board_names.py                         # dry run
    python apply_community_board_names.py --apply --actor owner@example.org

The Civil List names its boards "COMMUNITY BOARD NO.3-MANHA": the borough cut
to a few letters. The normalizer's fuzzy matcher cannot read "MANHA", so every
borough's board # 3 scored the same against it and the first won; those
answers were carried over as hand matches. Measured 2026-10-30: 35 boards' Civil
List rows (and the provisionals and title rollups built from them) sat on the
board with the same NUMBER in another borough — Manhattan CB 3's people on
Bronx CB 3's page.

The org-names queue has flagged these since 2026-10-09 and proposed the board
each name spells out (curatednames.community_board), but a number and a
borough leave nothing for a person to judge, and none was decided. So this job
decides them, the way the queue's "accept" would: the name becomes one of the
board's names in the register (modules/orgaliases, audited), then the
normalizer records it for every dataset holding the name and re-processes
each one (POST /names/orgs/resolve). Once a register name, a new dataset that
uses it is matched by the register before any fuzzy score.

Run it in its own container on the box (CLAUDE.md: batch jobs never `exec`
into the api); it needs NORMALIZER_API_KEY, as the queue does:
    docker compose run --rm --no-deps api python apply_community_board_names.py
"""

import argparse
import asyncio
import collections
import os
import sys

import aiohttp

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'modules'))

import curatednames  # noqa: E402
import orgaliases    # noqa: E402

NORMALIZER_BASE_URL = os.environ.get(
    "NORMALIZER_BASE_URL", "https://normalize.databook.nyc").rstrip("/")


async def fetch_names(session) -> list:
    """Every name the normalizer lists for the orgs core, hand matches included."""
    async with session.get(f"{NORMALIZER_BASE_URL}/names/orgs",
                           params={"curated": "true", "suggest": "0"},
                           timeout=aiohttp.ClientTimeout(total=300)) as r:
        r.raise_for_status()
        return (await r.json()).get("names") or []


def plan(names: list, register: dict) -> list:
    """(name, board name, board id, wrong datasets, in register) for every name
    that spells out a board, whatever any dataset matched it to."""
    out = []
    for x in names:
        n = x["source_text"]
        cb = curatednames.community_board(n, register)
        if not cb:
            continue
        board, oid = cb
        wrong = sorted({d["id"] for d in x.get("datasets") or ()
                        if str(register.get(d.get("core_text") or "", "")) != oid})
        out.append((n, board, oid, wrong, str(register.get(n, "")) == oid))
    return out


async def run(apply: bool, actor: str) -> int:
    os.environ.setdefault("API_BASE_URL", "http://api:8000")
    import seed_org_core_aliases as seedmod
    key = os.environ.get("NORMALIZER_API_KEY", "")
    if apply and not key:
        print("[boards] FAIL: NORMALIZER_API_KEY is not set: the normalizer would refuse every answer")
        return 1
    async with aiohttp.ClientSession() as session:
        names = await fetch_names(session)
    if not names:
        print("[boards] the normalizer listed NO names: nothing was read, which is not nothing to do")
        return 1

    conn = await seedmod._connect()
    tally, refused = collections.Counter(), []
    try:
        register = await orgaliases.dictionary(conn, create=apply)
        rows = plan(names, register)
        todo = [r for r in rows if r[3] or not r[4]]
        print(f"[boards] {len(names)} names listed; {len(rows)} spell out a community board; "
              f"{len(todo)} need the register or a dataset corrected")
        for n, board, oid, wrong, known in todo:
            print(f"[boards]   {n!r} -> {board} ({oid}); wrong in dataset(s) {wrong or '-'}"
                  f"{'' if known else '; not a register name yet'}")
        if not apply:
            print("[boards] dry run: nothing was written. Re-run with --apply --actor <you>.")
            return 0
        async with aiohttp.ClientSession() as session:
            for n, board, oid, wrong, known in todo:
                try:
                    async with conn.transaction():
                        await orgaliases.add(conn, n, int(oid), actor,
                                             f"spells out {board}: apply_community_board_names.py")
                except orgaliases.Refused as exc:
                    refused.append(f"{n!r}: {exc}")
                    continue
                tally["in register"] += 1
                if not wrong:
                    continue
                async with session.post(f"{NORMALIZER_BASE_URL}/names/orgs/resolve",
                                        json={"source_text": n, "org_id": oid},
                                        headers={"X-API-Key": key},
                                        timeout=aiohttp.ClientTimeout(total=120)) as r:
                    body = await r.text()
                    if r.status != 200:
                        refused.append(f"{n!r}: the normalizer answered {r.status}: {body[:200]}")
                        continue
                tally["re-matched"] += 1
    finally:
        await conn.close()

    print(f"[boards] {dict(tally)}")
    for line in refused:
        print(f"[boards]   refused {line}")
    if tally.get("in register"):
        print("[boards] reloading the matching dictionary: pre-flight first")
        if await seedmod.check() != 0:
            print("[boards] FAIL: pre-flight refused; the dictionary was NOT reloaded "
                  "(the names are in the register; the weekly refresh retries)")
            return 1
        async with aiohttp.ClientSession() as session:
            async with session.post(f"{NORMALIZER_BASE_URL}/core/orgs/refresh",
                                    timeout=aiohttp.ClientTimeout(total=300)) as r:
                if r.status != 200:
                    print(f"[boards] FAIL: dictionary reload answered {r.status}")
                    return 1
        print("[boards] dictionary reloaded; each re-matched dataset is queued to re-process")
    return 1 if refused else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write (default: dry run)")
    ap.add_argument("--actor", default="", help="who decides, for the register's history (required with --apply)")
    args = ap.parse_args()
    if args.apply and not args.actor.strip():
        ap.error("--apply needs --actor: the register's history names who added each name")
    sys.exit(asyncio.run(run(args.apply, args.actor.strip() or "dry-run")))


if __name__ == "__main__":
    main()
