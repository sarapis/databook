#!/usr/bin/env python3
"""Classify the Checkbook-only master agreements the same way PASSPort's contracts are.

Owner, 2026-09-30: add every technology master agreement to Products. The masters
come from discover_checkbook_masters.py (`checkbook_masters`, in_passport = false);
this asks the SAME classifier the Digital Services scope uses
(classify_digital_contracts._classify_batch: its prompt, schema and batch call,
imported, never copied) whether each is technology and whether it is a licence.

⚠ SAME MODEL AS THE BULK CLASSIFIER: flash-lite, measured in
eval_contract_classifier.py (tech_relevant 95.8%, is_license 97.5%, $0.00023 per
contract). Checkbook gives a master its PURPOSE, vendor, agency, amounts and term;
the prompt already ranks `contract_purpose` as the most authoritative field.
⚠ OWN TABLE (`checkbook_master_enrichment`): these ids are not in `contracts`, so
nothing that reads digital_contract_enrichment changes meaning.
⚠ Dry run classifies a sample and writes nothing; a run that classifies nothing
exits non-zero. Incremental: a classified master is skipped unless --force.

    docker compose run --rm --no-deps -T --entrypoint python api classify_checkbook_masters.py --sample 40
    docker compose run --rm --no-deps -T --entrypoint python api classify_checkbook_masters.py --apply
"""
import argparse
import asyncio
import sys

from modules import autoload  # noqa: F401  (sys.path + config bootstrap)
from postgrex import PostgresModelAsync  # noqa: E402
import classify_digital_contracts as cdc  # noqa: E402

MODEL = "gemini-3.1-flash-lite"

DDL = [
    """CREATE TABLE IF NOT EXISTS checkbook_master_enrichment (
        contract_id text PRIMARY KEY,
        tech_relevant boolean, is_license boolean,
        license_product text, license_purpose text, function_category text,
        build_vs_buy text, rationale text, model text,
        classified_at timestamptz NOT NULL DEFAULT now()
    )""",
    # ⚠ CURATED, as digital_contract_enrichment has been since 2026-08 (Group H, T1). 39 of
    # the 51 confirmed master errors measured 2026-10-20 ($265.9M) lived in this table,
    # which had no way to record a correction. A curated row is never re-classified (the
    # upsert's WHERE, and the skip below even under --force); seed_contract_enrichment.py
    # writes corrections here, keyed by the master id.
    "ALTER TABLE checkbook_master_enrichment ADD COLUMN IF NOT EXISTS curated boolean NOT NULL DEFAULT false",
    "ALTER TABLE checkbook_master_enrichment ADD COLUMN IF NOT EXISTS curated_note text",
]


def _row(m):
    """A checkbook_masters row in the shape _classify_batch reads."""
    return {"contract_id": m["contract_id"], "contract_title": m.get("purpose") or "",
            "contract_purpose": m.get("purpose") or "", "industry": m.get("industry") or "",
            "vendor_name": m.get("vendor") or "", "agency": m.get("agency") or "",
            "contract_type": m.get("contract_type") or "", "procurement_method": m.get("award_method") or "",
            "award_amount": float(m.get("original_amount") or 0), "current_amount": float(m.get("current_amount") or 0),
            "start_date": m.get("start_date"), "end_date": m.get("end_date"), "status": "registered"}


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--sample", type=int, default=40)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--model", default=MODEL)
    args = ap.parse_args()
    cdc.MODEL = args.model

    masters = await PostgresModelAsync.select_safe(
        "SELECT * FROM checkbook_masters WHERE NOT in_passport ORDER BY spent_to_date DESC NULLS LAST") or []
    if not masters:
        raise SystemExit("checkbook_masters is empty: run discover_checkbook_masters.py --apply first")
    done = set()
    if args.apply:
        for stmt in DDL:
            await PostgresModelAsync.execute(stmt)
        # A curated row is skipped EVEN UNDER --force: a human decision outranks a re-run.
        done = {r["contract_id"] for r in await PostgresModelAsync.select_safe(
            "SELECT contract_id FROM checkbook_master_enrichment"
            + (" WHERE curated" if args.force else "")) or []}
    todo = [m for m in masters if m["contract_id"] not in done]
    todo = todo if args.apply else todo[:args.sample]
    print(f"{len(masters)} Checkbook-only masters; classifying {len(todo)} with {cdc.MODEL}"
          f"{'' if args.apply else ' (DRY RUN: nothing is written)'}", flush=True)

    sem = asyncio.Semaphore(cdc.CONCURRENCY)
    out = []

    async def batch(b):
        async with sem:
            try:
                res = await asyncio.to_thread(cdc._classify_batch, [_row(m) for m in b])
            except Exception as exc:  # noqa: BLE001
                print(f"  ! batch failed: {type(exc).__name__}: {str(exc)[:160]}", flush=True)
                return
        out.extend(res)
        if args.apply:
            for r in res:
                await PostgresModelAsync.execute(
                    """INSERT INTO checkbook_master_enrichment (contract_id, tech_relevant, is_license,
                           license_product, license_purpose, function_category, build_vs_buy, rationale,
                           model, classified_at)
                       VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9, now())
                       ON CONFLICT (contract_id) DO UPDATE SET tech_relevant=EXCLUDED.tech_relevant,
                           is_license=EXCLUDED.is_license, license_product=EXCLUDED.license_product,
                           license_purpose=EXCLUDED.license_purpose, function_category=EXCLUDED.function_category,
                           build_vs_buy=EXCLUDED.build_vs_buy, rationale=EXCLUDED.rationale,
                           model=EXCLUDED.model, classified_at=now()
                       WHERE checkbook_master_enrichment.curated = false""",
                    [r["id"], r.get("tech_relevant"), r.get("is_license"), (r.get("license_product") or "")[:300],
                     (r.get("license_purpose") or "")[:500], (r.get("function_category") or "")[:120],
                     r.get("build_vs_buy"), (r.get("rationale") or "")[:1000], cdc.MODEL])

    size = cdc.BATCH_SIZE
    await asyncio.gather(*(batch(todo[i:i + size]) for i in range(0, len(todo), size)))
    by = {m["contract_id"]: m for m in masters}
    tech = [r for r in out if r.get("tech_relevant")]
    lic = [r for r in tech if r.get("is_license")]
    spent = lambda rs: sum(float(by.get(r["id"], {}).get("spent_to_date") or 0) for r in rs)
    print(f"done: {len(out)} classified; {len(tech)} technology (${spent(tech) / 1e6:.1f}M spent per Checkbook), "
          f"{len(lic)} of them licences (${spent(lic) / 1e6:.1f}M)", flush=True)
    if not args.apply:
        for r in out[:25]:
            m = by.get(r["id"], {})
            print(f"  {r['id']:20} {'TECH' if r.get('tech_relevant') else '    '} {'LIC ' if r.get('is_license') else '    '}"
                  f"{(r.get('license_product') or r.get('function_category') or '')[:26]:26} | {(m.get('vendor') or '')[:24]:24} | "
                  f"{(m.get('purpose') or '')[:44]}", flush=True)
    cdc._report_spend(len(out))
    if todo and not out:
        sys.exit(2)
    if args.apply:
        # The owner's rulings apply to new verdicts too (modules/techrules, Group H).
        import apply_tech_rules
        await apply_tech_rules.rule_pass([r["id"] for r in out if r.get("tech_relevant")], " checkbook")


if __name__ == "__main__":
    asyncio.run(main())
