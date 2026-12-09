"""Build the review priority of City contracts (modules/reviewpriority.py owns the rules).

    docker compose run --rm --no-deps -T --entrypoint python api build_review_priority.py
    docker compose run --rm --no-deps -T --entrypoint python api build_review_priority.py --apply

Weekly (scripts/review-priority-refresh.sh). Reads Postgres only: `contracts` (one row per
AMENDMENT; the contract's current row is contractgrain's) and `vendors` (a name counts as
one supplier only when it resolves to exactly one id, modules/vendorids). No lake, no
Checkbook, no network.

TABLES (rebuilt whole on --apply, swapped in one transaction; a dry run touches nothing)
    review_priority        one row per contract with at least one flag: its rating
    review_priority_flag   one row per (contract, indicator): severity, the facts, the
                           sentence shown, and the dollars it was weighed on
    review_priority_meta   one row: when, how many, the rule version
A contract with no row is rated 0.

A growth that the contract's own amendment rows do not add up to is a DATA GAP, never a
flag (21 M/WBE purchases on 2026-10-19 carry a value with no registered amendment): those
are counted in the meta row for the data-fix list. A run that flags nothing exits non-zero.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import date, datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "modules"))

import asyncpg  # noqa: E402

from modules import autoload  # noqa: E402,F401 - loads env.yaml into Config
from config import Config  # noqa: E402
from modules import dbcreds, reviewpriority as rp, vendorids  # noqa: E402

RULES_VERSION = "2026-10-19.3"
MWBE = "MWBE Non Competitive Small Purchase"
EMERGENCY = "Emergency"
EXTENSION = "Negotiated Acquisition Extension"

ROWS_SQL = f"""
WITH cur AS (
    SELECT DISTINCT ON (contract_id) contract_id, epin, agency, agency_id, vendor_name, contract_title,
           procurement_method, status, award_amount::float8 AS award,
           coalesce(current_amount, award_amount)::float8 AS value,
           start_date, end_date, registration_date
    FROM contracts WHERE contract_id IS NOT NULL
    ORDER BY contract_id, current_amount DESC NULLS LAST, award_amount DESC NULLS LAST),
am AS (
    SELECT contract_id,
           sum(current_amount::float8) FILTER (WHERE procurement_method = 'Amendment' AND status = 'Registered') AS amend_sum,
           count(*) FILTER (WHERE procurement_method = 'Amendment' AND status = 'Registered') AS amend_count,
           array_agg(end_date) FILTER (WHERE end_date ~ '^\\d{{2}}/\\d{{2}}/\\d{{4}}$') AS end_dates,
           array_agg(registration_date) FILTER (WHERE procurement_method = 'Amendment' AND status = 'Registered'
                                                AND registration_date ~ '^\\d{{2}}/\\d{{2}}/\\d{{4}}$') AS amend_reg_dates
    FROM contracts WHERE contract_id IS NOT NULL GROUP BY 1)
SELECT cur.*, am.amend_sum, am.amend_count, am.end_dates, am.amend_reg_dates
FROM cur JOIN am USING (contract_id)
WHERE cur.status = 'Registered' AND cur.procurement_method IN ('{MWBE}', '{EMERGENCY}', '{EXTENSION}')
"""

PRIORITY_DDL = """
CREATE TABLE IF NOT EXISTS review_priority (
    contract_id text PRIMARY KEY, score integer NOT NULL, agency text, agency_id text,
    vendor_name text, contract_title text, procurement_method text, value numeric,
    start_date text, end_date text, indicators text[] NOT NULL, computed_at timestamptz NOT NULL,
    epin text, registration_date text
)"""
FLAG_DDL = """
CREATE TABLE IF NOT EXISTS review_priority_flag (
    contract_id text NOT NULL, indicator text NOT NULL, severity integer NOT NULL,
    dollars numeric, reason text NOT NULL, facts jsonb NOT NULL, group_id text
)"""
META_DDL = """
CREATE TABLE IF NOT EXISTS review_priority_meta (
    computed_at timestamptz NOT NULL, rules_version text NOT NULL, contracts_considered integer,
    contracts_flagged integer, flags jsonb, data_gaps jsonb
)"""


def mdy(s):
    try:
        return datetime.strptime(s, "%m/%d/%Y").date() if s else None
    except (TypeError, ValueError):
        return None


def reconciles(award, amend_sum, value) -> bool:
    """The contract's own registered amendments add up to its value (float32 slack)."""
    if award is None or value is None:
        return False
    return abs(award + (amend_sum or 0) - value) < 1 + 0.001 * value


def compute(rows: list, vendor_map: dict) -> tuple:
    """rows from ROWS_SQL. Returns (flags, gaps): flags a list of dicts
    {contract_id, indicator, severity, dollars, facts, group_id}; gaps the data-gap counts."""
    flags, gaps = [], {"mwbe_grown_without_amendment_rows": 0, "emergency_grown_without_amendment_rows": 0}
    split_rows, extension_rows = [], []
    for r in rows:
        sd, rd = mdy(r["start_date"]), mdy(r["registration_date"])
        value, award = r["value"], r["award"]
        if r["procurement_method"] == MWBE:
            split_rows.append({"contract_id": r["contract_id"], "agency_id": r["agency_id"],
                               "vendor_id": vendor_map.get(vendorids.key(r["vendor_name"])),
                               "d": sd or rd, "value": award if award is not None else value,
                               "title": r["contract_title"]})
            awarded = max([d for d in (sd, rd) if d], default=None)
            award_limit = rp.mwbe_limit(awarded)
            if value and award and value > award_limit and value > award:
                if not reconciles(award, r["amend_sum"], value):
                    gaps["mwbe_grown_without_amendment_rows"] += 1
                    continue
                changes = [d for d in (mdy(x) for x in (r["amend_reg_dates"] or [])) if d]
                last = max(changes) if changes else None
                flags.append({"contract_id": r["contract_id"], "indicator": "mwbe_grew_past_award_limit",
                              "severity": rp.over_limit_severity(value, award_limit), "dollars": value,
                              "group_id": None,
                              "facts": {"award": award, "value": value, "award_limit": award_limit,
                                        "awarded": awarded.isoformat() if awarded else "undated",
                                        "last_change": last.isoformat() if last else None,
                                        "limit_at_last_change": rp.mwbe_limit(last) if last else None,
                                        "amendments": r["amend_count"]}})
        elif r["procurement_method"] == EXTENSION:
            if sd:
                extension_rows.append({"contract_id": r["contract_id"], "agency_id": r["agency_id"],
                                       "vendor_id": vendor_map.get(vendorids.key(r["vendor_name"])),
                                       "d": sd, "value": value, "title": r["contract_title"]})
        elif r["procurement_method"] == EMERGENCY:
            ends = [d for d in (mdy(x) for x in (r["end_dates"] or [])) if d]
            term = (max(ends) - sd).days if (ends and sd) else 0
            grew = bool(award and value and value > 2 * award)
            if grew and not reconciles(award, r["amend_sum"], value):
                gaps["emergency_grown_without_amendment_rows"] += 1
                grew = False
            sev = rp.emergency_severity(term, award if grew else None, value if grew else None)
            if sev:
                flags.append({"contract_id": r["contract_id"], "indicator": "emergency_beyond",
                              "severity": sev, "dollars": value, "group_id": None,
                              "facts": {"term_days": term, "award": award if grew else None,
                                        "value": value, "start": sd.isoformat() if sd else None,
                                        "end": max(ends).isoformat() if ends else None}})
    for g in rp.split_groups(split_rows):
        gid = "split:" + g["members"][0]
        for cid in g["members"]:
            flags.append({"contract_id": cid, "indicator": "split_purchase", "severity": g["severity"],
                          "dollars": g["total"], "group_id": gid,
                          "facts": {"count": len(g["members"]), "total": g["total"], "limit": g["limit"],
                                    "first": g["first"].isoformat(), "last": g["last"].isoformat(),
                                    "severity": g["severity"], "members": g["members"]}})
    for c in rp.extension_chains(extension_rows):
        gid = "extension:" + c["members"][0]
        for cid in c["members"]:
            flags.append({"contract_id": cid, "indicator": "extended_without_rebid", "severity": c["severity"],
                          "dollars": c["total"], "group_id": gid,
                          "facts": {"count": len(c["members"]), "years": c["years"], "total": c["total"],
                                    "members": c["members"]}})
    for f in flags:
        f["reason"] = rp.reason(f["indicator"], f["facts"])
    return flags, gaps


def priorities(rows: list, flags: list) -> list:
    by_id = {r["contract_id"]: r for r in rows}
    per: dict = {}
    for f in flags:
        per.setdefault(f["contract_id"], []).append(f)
    out = []
    for cid, fs in per.items():
        r = by_id[cid]
        out.append({"contract_id": cid, "score": rp.score((f["indicator"], f["severity"], f["dollars"]) for f in fs),
                    "agency": r["agency"], "agency_id": r["agency_id"], "vendor_name": r["vendor_name"],
                    "contract_title": r["contract_title"], "procurement_method": r["procurement_method"],
                    "value": r["value"], "start_date": r["start_date"], "end_date": r["end_date"],
                    "indicators": sorted({f["indicator"] for f in fs}),
                    "epin": r.get("epin"), "registration_date": r["registration_date"]})
    return sorted(out, key=lambda p: (-p["score"], p["contract_id"]))


async def _swap(conn, table, ddl, columns, records):
    staging = f"_staging_{table}"
    await conn.execute(f"DROP TABLE IF EXISTS {staging}")
    await conn.execute(ddl.replace(f"CREATE TABLE IF NOT EXISTS {table}", f"CREATE TABLE {staging}", 1))
    await conn.copy_records_to_table(staging, records=records, columns=columns)
    return staging


async def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the tables (default: report only)")
    args = ap.parse_args(argv)
    conn = await asyncpg.connect(**dbcreds.settings(Config.db))
    try:
        rows = [dict(r) for r in await conn.fetch(ROWS_SQL)]
        vendor_map = vendorids.from_rows(await conn.fetch(vendorids.SQL))
        flags, gaps = compute(rows, vendor_map)
        prios = priorities(rows, flags)
        counts = {k: sum(1 for f in flags if f["indicator"] == k) for k in rp.INDICATORS}
        print(f"[review-priority] {len(rows)} contracts considered; {len(prios)} flagged; by indicator {counts}; "
              f"data gaps {gaps}")
        for p in prios[:10]:
            print(f"  {p['score']:3d}  {p['contract_id']}  {','.join(p['indicators'])}")
        if not prios:
            print("[review-priority] REFUSING: nothing flagged, which means the inputs are wrong; nothing written")
            return 2
        if not args.apply:
            print("[review-priority] report only; nothing written. Re-run with --apply.")
            return 0
        now = datetime.now(timezone.utc)
        p_cols = ["contract_id", "score", "agency", "agency_id", "vendor_name", "contract_title",
                  "procurement_method", "value", "start_date", "end_date", "indicators", "computed_at",
                  "epin", "registration_date"]
        f_cols = ["contract_id", "indicator", "severity", "dollars", "reason", "facts", "group_id"]
        sp = await _swap(conn, "review_priority", PRIORITY_DDL, p_cols,
                         [tuple(now if c == "computed_at" else p[c] for c in p_cols) for p in prios])
        sf = await _swap(conn, "review_priority_flag", FLAG_DDL, f_cols,
                         [(f["contract_id"], f["indicator"], f["severity"], f["dollars"], f["reason"],
                           json.dumps(f["facts"]), f["group_id"]) for f in flags])
        sm = await _swap(conn, "review_priority_meta", META_DDL,
                         ["computed_at", "rules_version", "contracts_considered", "contracts_flagged", "flags", "data_gaps"],
                         [(now, RULES_VERSION, len(rows), len(prios), json.dumps(counts), json.dumps(gaps))])
        async with conn.transaction():
            for table, staging in (("review_priority", sp), ("review_priority_flag", sf), ("review_priority_meta", sm)):
                await conn.execute(f"DROP TABLE IF EXISTS {table}")
                await conn.execute(f"ALTER TABLE {staging} RENAME TO {table}")
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_rpf_contract ON review_priority_flag (contract_id)")
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_rp_score ON review_priority (score DESC)")
        print(f"[review-priority] wrote {len(prios)} contracts, {len(flags)} flags ({RULES_VERSION})")
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()) or 0)
