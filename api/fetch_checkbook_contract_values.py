#!/usr/bin/env python3
"""Checkbook's registered value for contracts whose base row PASSPort's file lacks.

6,317 registered contracts (2026-10-05) have no row with an award in `contracts`:
the file holds only their later changes, so contractgrain's value for them is their
largest single change (CT1-850-20141408086 reads $8,149, change order #61). On a
300-contract sample Checkbook had already paid 6.9x (median) the figure shown.
docs/BASELESS-CONTRACTS.md has the measurement; the owner chose (2026-10-05) to take
Checkbook's figure where it has one and say "Not recorded in PASSPort" where not.

Checkbook's Contracts API answers a contract by its UN-DASHED id (CT185020141408086;
the dashed form returns nothing). A contract returns its prime-vendor record plus one
record per sub-vendor; the prime record with the highest version is the contract.

    # read-only: answers appended to a JSON-lines file, no table touched
    python fetch_checkbook_contract_values.py --set baseless --stop-at 20:45 --out /out/baseless.jsonl
    # load those answers into checkbook_contract_value (errors are never stored)
    python fetch_checkbook_contract_values.py --import /out/baseless.jsonl
    # new base-less contracts, written as they are answered
    python fetch_checkbook_contract_values.py --set baseless --to-table --out /tmp/new.jsonl

    # WEEKLY (scripts/checkbook-contract-values-refresh.sh): every base-less contract not
    # yet asked, then the N answered longest ago, written as answered
    python fetch_checkbook_contract_values.py --refresh 1600 --stop-at 13:00 --out /tmp/cv.jsonl

The contracts loader reads the table (data_scheduler._checkbook_value_without_base_row):
a value applies at the NEXT contracts load (daily, after the 04:00 restart).

⚠ WHY A REFRESH. New base-less contracts arrive with every PASSPort load, and a
contract's Checkbook figure moves with each amendment. 1,600 a week re-asks every
contract about once a month at ~4.3s a lookup (~2h a run), clear of the other jobs on
the same API. Each row keeps `page_sha256`, the hash of the very response its figure
came from, so a figure traces to its page however many runs built the table.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import sys
import time
import xml.etree.ElementTree as ET

from modules import autoload  # noqa: F401  (sys.path + config bootstrap)
from postgrex import PostgresModelAsync  # noqa: E402
from extractors import checkbook_post  # noqa: E402
from modules import contractgrain  # noqa: E402

DDL = """
CREATE TABLE IF NOT EXISTS checkbook_contract_value (
    contract_id     text PRIMARY KEY,
    found           boolean NOT NULL,
    current_amount  numeric,
    original_amount numeric,
    spent_to_date   numeric,
    version         integer,
    prime_vendor    text,
    start_date      text,
    end_date        text,
    fetched_at      timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE checkbook_contract_value ADD COLUMN IF NOT EXISTS page_sha256 text"""

UPSERT = """
INSERT INTO checkbook_contract_value (contract_id, found, current_amount, original_amount,
    spent_to_date, version, prime_vendor, start_date, end_date, fetched_at, page_sha256)
VALUES ($1, $2, $3::float8, $4::float8, $5::float8, $6::int, $7, $8, $9,
        coalesce($10::text::timestamptz, now()), $11)
ON CONFLICT (contract_id) DO UPDATE SET found = EXCLUDED.found,
    current_amount = EXCLUDED.current_amount, original_amount = EXCLUDED.original_amount,
    spent_to_date = EXCLUDED.spent_to_date, version = EXCLUDED.version,
    prime_vendor = EXCLUDED.prime_vendor, start_date = EXCLUDED.start_date,
    end_date = EXCLUDED.end_date, fetched_at = EXCLUDED.fetched_at,
    page_sha256 = coalesce(EXCLUDED.page_sha256, checkbook_contract_value.page_sha256)"""


def upsert_args(rec: dict):
    """One answered record -> UPSERT parameters; None for a failed lookup, which
    must be retried, never stored as Checkbook lacking the contract."""
    if rec.get("error"):
        return None
    return (rec["contract_id"], bool(rec["found"]), rec.get("current_amount"),
            rec.get("original_amount"), rec.get("spent_to_date"),
            int(rec["version"]) if rec.get("version") is not None else None,
            rec.get("prime_vendor"), rec.get("start_date"), rec.get("end_date"),
            rec.get("fetched_at"), rec.get("page_sha256"))


async def _store(recs) -> int:
    args = [a for a in (upsert_args(r) for r in recs) if a is not None]
    await PostgresModelAsync.execute(DDL)
    for a in args:
        await PostgresModelAsync.execute(UPSERT, list(a))
    return len(args)


class _Conn:
    """provenance.record's connection shape over the shared pool."""
    async def execute(self, sql, *args):
        return await PostgresModelAsync.execute(sql, list(args))


async def _record_manifests(import_file: str, answers: int) -> None:
    """ONE provenance record for checkbook_contract_value (owner, 2026-10-05: a
    manifest per fetch): every run's page manifest beside the answers file, pages in
    run order, combined, verified, archived and recorded as kind 'pages'. The summary
    says how many imported answers have NO page in it: the first 2026-10-05 run
    predates the manifests, and that gap is stated in the record, not hidden."""
    import glob
    from extractors import read_manifest, write_page_manifest
    from modules import provenance, rawarchive
    paths = sorted(glob.glob(f"{import_file}.*.manifest.jsonl"))
    pages = []
    for p in paths:
        with open(p, "rb") as fh:
            provenance.manifest_source(fh.read(), archive=False)      # each run verifies on its own
        pages.extend(read_manifest(p)["pages"])
    if not pages:
        print(f"⚠ no page manifests beside {import_file}: provenance NOT recorded")
        return
    combined = f"{import_file}.combined.manifest.jsonl"
    write_page_manifest(combined, pages, domain="contract-values", records=answers,
                        runs=len(paths), answers_without_pages=max(0, answers - len(pages)))
    with open(combined, "rb") as fh:
        body = fh.read()
    src = provenance.manifest_source(body, archive=False)
    rawarchive.archive(body, src["manifest_sha256"], source_url=src["url"], kind="page-manifest",
                       digest=src["sha256"], table="checkbook_contract_value")
    ok = await provenance.record(_Conn(), "checkbook_contract_value",
                                 {"source": src, "status": "success", "rows": answers})
    print(f"provenance {'recorded' if ok else 'NOT recorded'}: {len(paths)} runs, {len(pages)} pages, "
          f"{max(0, answers - len(pages))} answers without a page")


async def _record_run(manifest_path: str, answers: int) -> None:
    """One refresh run's manifest as a provenance record (status 'incremental': it
    re-asked part of the table, so it is history, never "the file this table came
    from"). Each row's own `page_sha256` is the per-figure evidence."""
    from modules import provenance, rawarchive
    try:
        with open(manifest_path, "rb") as fh:
            body = fh.read()
        src = provenance.manifest_source(body, archive=False)
        rawarchive.archive(body, src["manifest_sha256"], source_url=src["url"], kind="page-manifest",
                           digest=src["sha256"], table="checkbook_contract_value")
        ok = await provenance.record(_Conn(), "checkbook_contract_value",
                                     {"source": src, "status": "incremental", "rows": answers})
        print(f"provenance {'recorded' if ok else 'NOT recorded'}: {src['pages']} pages (incremental)")
    except Exception as e:  # noqa: BLE001 - the answers stand; the gap is reported
        print(f"⚠ provenance not recorded for this run: {e!r}")


# The weekly refresh: every base-less contract NEVER asked (new since the last run),
# then the answered ones in order of their last answer, oldest first. The caller caps
# the answered part (--refresh N); the never-asked part is always taken whole.
REFRESH_SQL = f"""
    WITH bl AS (
        SELECT contract_id FROM contracts WHERE contract_id IS NOT NULL
        GROUP BY 1 HAVING NOT bool_or({contractgrain.BASE_ROW}))
    SELECT bl.contract_id, NULL::float8 AS passport_total, v.fetched_at
    FROM bl LEFT JOIN checkbook_contract_value v USING (contract_id)
    ORDER BY v.fetched_at ASC NULLS FIRST, bl.contract_id"""


def refresh_selection(rows: list, n: int) -> list:
    """Never-asked contracts (fetched_at NULL) all, then the n answered longest ago."""
    new = [r for r in rows if r.get("fetched_at") is None]
    old = [r for r in rows if r.get("fetched_at") is not None]
    return new + old[:max(0, n)]


# `based` is the control: contracts WITH a base row, whose PASSPort running total
# Checkbook's figure must agree with before it is trusted for the base-less ones.
SETS = {
    "baseless": f"""
        SELECT contract_id, NULL::float8 AS passport_total
        FROM contracts WHERE contract_id IS NOT NULL
        GROUP BY 1 HAVING NOT bool_or({contractgrain.BASE_ROW})
        ORDER BY md5(contract_id)""",
    "based": f"""
        SELECT DISTINCT ON (contract_id) contract_id, current_amount::float8 AS passport_total
        FROM contracts WHERE contract_id IS NOT NULL AND {contractgrain.BASE_ROW}
          AND left(contract_id, 3) NOT IN ('MMA', 'MA1')
        ORDER BY contract_id, current_amount DESC NULLS LAST""",
}


def undash(cid: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (cid or "").upper())


def _num(s):
    try:
        return float(s) if s not in (None, "", "-") else None
    except ValueError:
        return None


def parse_contract(xml_bytes: bytes) -> dict | None:
    """The contract's own figures from a Contracts response: the PRIME record with
    the highest version (sub-vendor records carry 0.00 prime amounts)."""
    recs = [{e.tag: (e.text or "").strip() for e in t}
            for t in ET.fromstring(xml_bytes).iter("transaction")]
    prime = [r for r in recs if r.get("vendor_record_type") == "Prime Vendor"]
    if not prime:
        return None
    best = max(prime, key=lambda r: int(_num(r.get("prime_contract_version")) or 0))
    return {
        "current_amount": _num(best.get("prime_contract_current_amount")),
        "original_amount": _num(best.get("prime_contract_original_amount")),
        "spent_to_date": _num(best.get("prime_vendor_spent_to_date")),
        "version": int(_num(best.get("prime_contract_version")) or 0),
        "prime_vendor": best.get("prime_vendor") or None,
        "start_date": best.get("prime_contract_start_date") or None,
        "end_date": best.get("prime_contract_end_date") or None,
    }


class CheckbookRefused(RuntimeError):
    """Checkbook answered (HTTP 200) with a non-success <result>: an ERROR, never
    "not in Checkbook" (review 2026-11-10 M8: it was stored as found=false)."""


def refusal(xml_bytes: bytes) -> str | None:
    """Why Checkbook refused this request, or None when it answered `success`.
    ⚠ Strict: a reply without a <status><result> of success is a refusal too."""
    root = ET.fromstring(xml_bytes)
    result = (root.findtext(".//status/result") or "").strip()
    if result.lower() == "success":
        return None
    msg = " ".join((e.text or "").strip() for e in root.iter() if e.tag in ("description", "message"))
    return f"Checkbook answered {result or 'no result'!r}: {msg[:200]}"


def lookup(cid: str) -> tuple:
    """(Checkbook's figures or None, the sha256 of the exact response they came from).
    Raises CheckbookRefused on a failure reply, which main() records as an error:
    retried next run, never stored, so the contract's existing row stands."""
    body = (f"<request><type_of_data>Contracts</type_of_data><records_from>1</records_from>"
            f"<max_records>50</max_records><search_criteria>"
            f"<criteria><name>contract_id</name><type>value</type><value>{undash(cid)}</value></criteria>"
            f"<criteria><name>status</name><type>value</type><value>registered</value></criteria>"
            f"<criteria><name>category</name><type>value</type><value>all</value></criteria>"
            f"</search_criteria></request>")
    resp = checkbook_post(body, timeout=120, label="contract-values")
    why = refusal(resp.content)
    if why:
        raise CheckbookRefused(f"{cid}: {why}")
    return parse_contract(resp.content), hashlib.sha256(resp.content).hexdigest()


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=sorted(SETS), default="baseless")
    ap.add_argument("--offset", type=int, default=0, help="skip this many (the set's order is fixed)")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--stop-at", default="", help="UTC HH:MM: stop cleanly before this time "
                    "(the 21:00 master-orders job uses the same API)")
    ap.add_argument("--out", help="JSON-lines file, appended per contract")
    ap.add_argument("--to-table", action="store_true",
                    help="also write each answer to checkbook_contract_value")
    ap.add_argument("--import", dest="import_file",
                    help="load a JSON-lines file into checkbook_contract_value; no lookups")
    ap.add_argument("--refresh", type=int, default=None, metavar="N",
                    help="the weekly refresh: every base-less contract never asked, then the N "
                         "answered longest ago; writes each answer to the table as it comes")
    args = ap.parse_args()
    if args.refresh is not None:
        args.to_table = True

    if args.import_file:
        with open(args.import_file) as fh:
            recs = [json.loads(l) for l in fh if l.strip()]
        stored = await _store(recs)
        print(f"Imported {stored} answers ({len(recs) - stored} errors not stored) "
              f"from {args.import_file}")
        if stored:
            await _record_manifests(args.import_file, stored)
        return 0 if stored else 1
    if not args.out:
        ap.error("--out is required unless --import")

    if args.refresh is not None:
        await PostgresModelAsync.execute(DDL)      # the table exists before it is read
        rows = refresh_selection(await PostgresModelAsync.select_safe(REFRESH_SQL) or [], args.refresh)
        new = sum(1 for r in rows if r.get("fetched_at") is None)
        print(f"refresh: {new} never asked + {len(rows) - new} re-asked (oldest answers first)", flush=True)
    else:
        rows = await PostgresModelAsync.select_safe(SETS[args.set]) or []
    if args.set == "based" and args.refresh is None:   # a deterministic sample, not the first ids alphabetically
        rows = sorted(rows, key=lambda r: __import__("hashlib").md5(r["contract_id"].encode()).hexdigest())
    # Resume by ID, not position: the set changes as contracts load daily. A
    # contract already answered (found or not) in --out is skipped; an ERROR is retried.
    done = set()
    try:
        with open(args.out) as fh:
            for line in fh:
                rec = json.loads(line)
                if not rec.get("error"):
                    done.add(rec["contract_id"])
    except FileNotFoundError:
        pass
    if done:
        print(f"{len(done)} already answered in {args.out}; skipping them", flush=True)
    rows = [r for r in rows if r["contract_id"] not in done][args.offset:]
    if args.limit:
        rows = rows[:args.limit]
    if not rows:
        print("FAIL: no contracts selected")
        return 1

    # Provenance (owner, 2026-10-05: one record per fetch, a manifest for a paged
    # source): checkbook_post hashes and archives every page it returns
    # (extractors._record_page); this run's pages become a manifest beside --out,
    # rewritten every 100 lookups so a crash loses at most that many page records.
    from extractors import take_pages, write_page_manifest
    take_pages()                                   # only this run's pages
    run_pages: list = []
    manifest = f"{args.out}.{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.manifest.jsonl"

    def save_manifest():
        run_pages.extend(take_pages())
        if run_pages:
            write_page_manifest(manifest, run_pages, domain="contract-values", records=len(out))

    out, errors, t0 = [], 0, time.time()
    stop = None
    if args.stop_at:
        hh, mm = (int(x) for x in args.stop_at.split(":"))
        now = time.gmtime()
        stop = time.mktime(now[:3] + (hh, mm, 0) + now[6:]) - time.mktime(now) + time.time()
    with open(args.out, "a") as fh:
        for i, r in enumerate(rows, 1):
            if stop is not None and time.time() >= stop:
                print(f"Stopping at {args.stop_at} UTC as asked: {i - 1} of {len(rows)} done; "
                      f"rerun with the same --out to resume", flush=True)
                break
            err, page = None, None
            try:
                cb, page = lookup(r["contract_id"])
            except Exception as exc:  # noqa: BLE001 - recorded, and fails the run below
                errors += 1
                cb, err = None, repr(exc)[:200]
                print(f"  {r['contract_id']}: ERROR {err}", flush=True)
            # ⚠ An error is not "not found": a failed lookup must be retried, never
            # read as Checkbook lacking the contract.
            rec = {"contract_id": r["contract_id"], "passport_total": r["passport_total"],
                   "found": cb is not None, "error": err, "page_sha256": page,
                   "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **(cb or {})}
            if args.to_table:
                await _store([rec])
            out.append(rec)
            fh.write(json.dumps(rec) + "\n")
            fh.flush()
            if i % 100 == 0:
                save_manifest()
                print(f"  {i}/{len(rows)} looked up, {time.time() - t0:.0f}s", flush=True)

    save_manifest()
    if args.refresh is not None and run_pages:
        await _record_run(manifest, len(out))
    found = sum(1 for o in out if o["found"])
    print(f"Done: {len(out)} looked up in {time.time() - t0:.0f}s; {found} found; {errors} errors -> {args.out}"
          f"; page manifest {manifest} ({len(run_pages)} pages)")
    # Zero found is indistinguishable from never having asked.
    return 1 if found == 0 or errors == len(out) else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()) or 0)
