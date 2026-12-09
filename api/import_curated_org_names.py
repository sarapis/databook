"""Make the org names people matched by hand into the register's names for
those orgs: the clear variants at once, the rest through the Databook
Maintenance `org-names` queue.

    python import_curated_org_names.py                  # dry run: what would happen
    python import_curated_org_names.py --report out.tsv # ...and every name's verdict
    python import_curated_org_names.py --apply --actor owner@example.org

The register is the definitive list of organizations and their names (owner,
2026-10-09), but 1,131 names that people matched consistently in the
normalizer were names of no org there: they lived only as per-dataset match
rows. Some are wrong (modules/curatednames has the measured examples), so:

  - a CLEAR variant (curatednames.clear_variant: similar enough to the org's
    register names, and no city/state, borough or number that contradicts
    them) becomes one of the org's names now, through modules/orgaliases, with
    the same rules and audit as /admin/orgs and the queue;
  - every other name stays where it is and is listed in the `org-names` queue
    (status "curated", least similar first) for a person to confirm.

Matching does not change for any dataset: a name that becomes a register name
resolves to the org it was already matched to. What changes is that the
register says so, for every dataset and every refresh.

With --apply, after adding, the matching dictionary is reloaded the way
scripts/org-registry-refresh.sh does it: the pre-flight
(seed_org_core_aliases.check) first, then POST /core/orgs/refresh. Without
that, the queue would keep listing the imported names until the weekly refresh.

Run it in its own container on the box (CLAUDE.md: batch jobs never `exec`
into the api):
    docker compose run --rm --no-deps api python import_curated_org_names.py
"""

import argparse
import asyncio
import collections
import csv
import os
import sys

import aiohttp

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'modules'))

import curatednames  # noqa: E402
import orgaliases    # noqa: E402

NORMALIZER_BASE_URL = os.environ.get(
    "NORMALIZER_BASE_URL", "https://normalize.databook.nyc").rstrip("/")


async def fetch_curated(session) -> list:
    async with session.get(f"{NORMALIZER_BASE_URL}/names/orgs",
                           params={"curated": "true", "suggest": "0"},
                           timeout=aiohttp.ClientTimeout(total=300)) as r:
        r.raise_for_status()
        report = await r.json()
    return [x for x in report.get("names") or () if x.get("status") == "curated"]


def plan(curated: list, min_similarity: float) -> list:
    """Each curated name with its verdict: (item, org_id, clear, why)."""
    out = []
    for x in curated:
        # The people's org (the normalizer's `person`, from human rows only), never
        # choices[0]: that can be a machine's guess in an earlier dataset.
        person = x.get("person") or {}
        clear, why = curatednames.clear_variant(
            x["source_text"], x.get("register_names"), x.get("similarity"), min_similarity)
        if not person.get("org_id"):
            clear, why = False, "the normalizer named no person's org for it"
        out.append((x, person.get("org_id") or "", clear, why))
    return out


async def run(apply: bool, actor: str, min_similarity: float, report_path: str) -> int:
    # ⚠ The pre-flight reads the register's feed from API_BASE_URL, which
    # defaults to localhost:8000: right inside the api container (where
    # org-registry-refresh.sh runs it), wrong in the `compose run` container
    # this job runs in (CLAUDE.md), so on 2026-10-09 it could not connect and
    # the dictionary was not reloaded. The service name works in both.
    os.environ.setdefault("API_BASE_URL", "http://api:8000")
    import seed_org_core_aliases as seedmod
    async with aiohttp.ClientSession() as session:
        curated = await fetch_curated(session)
    if not curated:
        print("[import] the normalizer listed NO curated names: nothing was read, "
              "which is not the same as nothing to do")
        return 1
    rows = plan(curated, min_similarity)
    held = collections.Counter(why for _, _, clear, why in rows if not clear)
    clear = [(x, oid) for x, oid, ok, _ in rows if ok]
    print(f"[import] {len(curated)} names people matched consistently, not register names yet")
    print(f"[import] {len(clear)} clear variants (similarity >= {min_similarity}, nothing contradicts the org)")
    for why, n in held.most_common():
        print(f"[import] {n} held for the org-names queue: {why}")

    conn = await seedmod._connect()
    outcome = {}
    try:
        names = await orgaliases.dictionary(conn, create=apply)
        for x, oid in clear:
            name = x["source_text"]
            try:
                org_id = int(oid)
            except (TypeError, ValueError):
                outcome[name] = ("refused", f"the match points at no org id ({oid!r})")
                continue
            row = await conn.fetchrow(
                "SELECT id, name, type, retired_at FROM wegov_orgs WHERE id = $1", org_id)
            try:
                why = orgaliases.verdict(name, org_id, dict(row) if row else None, names)
            except orgaliases.Refused as exc:
                outcome[name] = ("refused", str(exc))
                continue
            if why:
                outcome[name] = ("already", why)
                continue
            if not apply:
                outcome[name] = ("would add", "")
                continue
            datasets = sorted({d["id"] for d in x.get("datasets") or ()})
            note = (f"imported {len(datasets)} dataset(s)' hand match {datasets[:8]}"
                    f"; similarity {x.get('similarity'):.2f}")
            try:
                async with conn.transaction():
                    out = await orgaliases.add(conn, name, org_id, actor, note)
            except orgaliases.Refused as exc:
                outcome[name] = ("refused", str(exc))
                continue
            outcome[name] = ("added" if out.get("added") else "already", out.get("why", ""))
            names[name] = str(org_id)
    finally:
        await conn.close()

    tally = collections.Counter(v[0] for v in outcome.values())
    print(f"[import] {dict(tally)}")
    for name, (what, why) in sorted(outcome.items()):
        if what == "refused":
            print(f"[import]   refused {name!r}: {why}")

    if report_path:
        with open(report_path, "w", newline="") as fh:
            w = csv.writer(fh, delimiter="\t")
            w.writerow(["source_text", "matched_to", "org_id", "similarity", "datasets",
                        "verdict", "why"])
            for x, oid, ok, why in rows:
                person = x.get("person") or {}
                what, detail = outcome.get(x["source_text"], ("queue", why)) if ok else ("queue", why)
                w.writerow([x["source_text"], person.get("core_text", ""), oid, x.get("similarity"),
                            len(x.get("datasets") or ()), what, detail])
        print(f"[import] every name's verdict: {report_path}")

    if not apply:
        print("[import] dry run: nothing was written. Re-run with --apply --actor <you>.")
        return 0
    if not tally.get("added") and not tally.get("already"):
        print("[import] FAIL: nothing was added or already present")
        return 1
    if tally.get("added"):
        print("[import] reloading the matching dictionary: pre-flight first")
        try:
            preflight = await seedmod.check()
        except Exception as exc:                        # noqa: BLE001
            print(f"[import] FAIL: the pre-flight could not run ({type(exc).__name__}: {exc}); "
                  "the dictionary was NOT reloaded (the names are in the register)")
            return 1
        if preflight != 0:
            print("[import] FAIL: pre-flight refused; the dictionary was NOT reloaded "
                  "(the names are in the register; the weekly refresh retries)")
            return 1
        async with aiohttp.ClientSession() as session:
            async with session.post(f"{NORMALIZER_BASE_URL}/core/orgs/refresh",
                                    timeout=aiohttp.ClientTimeout(total=300)) as r:
                body = await r.text()
                if r.status != 200:
                    print(f"[import] FAIL: dictionary reload answered {r.status}: {body[:300]}")
                    return 1
                print(f"[import] dictionary reloaded: {body[:200]}")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="add the clear variants (default: dry run)")
    ap.add_argument("--actor", default="", help="who is importing, for the register's history (required with --apply)")
    ap.add_argument("--min-similarity", type=float, default=curatednames.MIN_SIMILARITY)
    ap.add_argument("--report", default="", help="write every name's verdict to this TSV")
    args = ap.parse_args()
    if args.apply and not args.actor.strip():
        ap.error("--apply needs --actor: the register's history names who added each name")
    sys.exit(asyncio.run(run(args.apply, args.actor.strip() or "dry-run",
                             args.min_similarity, args.report)))


if __name__ == "__main__":
    main()
