#!/usr/bin/env python3
"""Apply the owner's technology rulings (modules/techrules) to classified rows.

Group H, T3 (owner, 2026-10-20): every ruling on what is NOT technology is a named
pattern, applied to EVERY technology row — not one curated row at a time, which is
how DOE's six Citibank P-card masters stayed "technology" for a month after the owner
excluded JP Morgan's. Both tables: digital_contract_enrichment (PASSPort contracts)
and checkbook_master_enrichment (masters only Checkbook holds).

For each non-curated row the classifier marked technology, techrules.evaluate says:
  decided  -> tech_relevant = false, curated = true, curated_rule = <rule name>,
              curated_note = the matched evidence. Never re-classified after.
  review   -> a row in classification_review_candidate (below); nothing else moves.
A curated row is never changed here: a person already decided it.

⚠⚠ classification_review_candidate IS AN INTERFACE, owned by the Workspace review-queue
PR and shared with the publisher track. One row per item the rules could not decide:
    kind          'technology' (techrules.KIND); other kinds share the table
    item_key      the contract id as its table keys it: a PASSPort id (dashed) or a
                  Checkbook master id (undashed)
    title         the contract title (a Checkbook-only master's purpose)
    value         the figure the pages use (largest amendment's current-else-award;
                  Checkbook's current amount for a master); rank the queue by it
    reason        why the rules could not decide, in words (rule, matched text, the
                  word that stopped it)
    rule          the rule that came closest, or NULL
    source        'passport' | 'checkbook' — which enrichment table holds the item
    detected_at   when this run found it
A full run REWRITES the kind's rows (an item a person has since decided is curated,
so it no longer appears); the classifiers' post-classification pass upserts only the
rows it classified. A reviewer resolves an item by writing a curated row through
api/seed/contract_enrichment_curated.csv (or the queue's own write path).

    docker compose run --rm --no-deps -T --entrypoint python api apply_tech_rules.py          # dry run
    docker compose run --rm --no-deps -T --entrypoint python api apply_tech_rules.py --apply

⚠ Dry run touches nothing (no DDL before the --apply check) and lists every row it
would flip, with its value; a run that evaluates zero rows exits non-zero.
"""
import argparse
import asyncio
import os
import sys
from collections import defaultdict

from modules import autoload  # noqa: F401,E402
from modules import classificationcases, contractkind, techrules  # noqa: E402
from postgrex import PostgresModelAsync  # noqa: E402

DDL = [
    "ALTER TABLE digital_contract_enrichment ADD COLUMN IF NOT EXISTS curated_rule text",
    "ALTER TABLE checkbook_master_enrichment ADD COLUMN IF NOT EXISTS curated boolean NOT NULL DEFAULT false",
    "ALTER TABLE checkbook_master_enrichment ADD COLUMN IF NOT EXISTS curated_note text",
    "ALTER TABLE checkbook_master_enrichment ADD COLUMN IF NOT EXISTS curated_rule text",
    # ⚠ THE SHARED SCHEMA: the review-queue PR owns this table and the publisher track
    # writes to it too. Change it only together with them.
    """CREATE TABLE IF NOT EXISTS classification_review_candidate (
        kind text,
        item_key text,
        title text,
        value numeric,
        reason text,
        rule text,
        source text,
        detected_at timestamptz DEFAULT now(),
        PRIMARY KEY (kind, item_key)
    )""",
]

TABLE = {"passport": "digital_contract_enrichment", "checkbook": "checkbook_master_enrichment"}

# The evidence a rule reads, per source. PASSPort: the classifier's own tier 2/3 fields.
# One row per contract (largest amendment), value = current-else-award.
PASSPORT_ROWS = """
    SELECT DISTINCT ON (c.contract_id)
           c.contract_id, c.contract_title, c.vendor_name, c.agency,
           coalesce(c.current_amount, c.award_amount)::float8 AS value,
           m.purpose AS contract_purpose, m.expense_category,
           s."Main Commodity" AS commodity, s."Procurement Name" AS solicitation_name,
           d.curated
    FROM digital_contract_enrichment d
    JOIN contracts c ON c.contract_id = d.contract_id
    LEFT JOIN checkbook_contract_meta m ON m.normalized_contract_id = c.normalized_contract_id
    LEFT JOIN solicitations s ON length(trim(c.epin)) >= 10 AND s."EPIN" = left(trim(c.epin), 10)
    WHERE d.tech_relevant {only}
    ORDER BY c.contract_id, c.current_amount DESC NULLS LAST
"""
# Checkbook-only masters: the purpose is the title (as the classifier sees it); the
# figure is Checkbook's current one (the masters page's own rule, audit M4).
CHECKBOOK_ROWS = """
    SELECT m.contract_id, m.purpose AS contract_title, m.purpose AS contract_purpose,
           m.industry, m.vendor AS vendor_name, m.agency,
           (CASE WHEN s.found THEN s.cb_current_amount ELSE m.current_amount END)::float8 AS value,
           {curated} AS curated
    FROM checkbook_master_enrichment ce
    JOIN checkbook_masters m ON m.contract_id = ce.contract_id AND NOT m.in_passport
    LEFT JOIN checkbook_master_spent s
           ON s.master_id = regexp_replace(upper(m.contract_id), '[^A-Z0-9]', '', 'g')
    WHERE ce.tech_relevant {only}
"""


async def _has_column(table, column):
    r = await PostgresModelAsync.select_safe(
        "SELECT 1 AS ok FROM information_schema.columns WHERE table_name = $1 AND column_name = $2",
        [table, column])
    return bool(r)


async def load_rows(only_ids=None):
    """Every technology row in both tables, shaped for techrules.evaluate."""
    params = [list(only_ids)] if only_ids else []
    only = "AND d.contract_id = ANY($1)" if only_ids else ""
    pp = await PostgresModelAsync.select_safe(PASSPORT_ROWS.format(only=only), params) or []
    cur = "coalesce(ce.curated, false)" if await _has_column("checkbook_master_enrichment", "curated") else "false"
    only = "AND ce.contract_id = ANY($1)" if only_ids else ""
    cb = await PostgresModelAsync.select_safe(CHECKBOOK_ROWS.format(only=only, curated=cur), params) or []
    out = [dict(r, source="passport") for r in pp] + [dict(r, source="checkbook") for r in cb]
    for r in out:
        # Which total a flip moves: a master's figure is a registered amount, never committed.
        r["population"] = ("checkbook master" if r["source"] == "checkbook"
                           else "PASSPort master" if contractkind.is_master(r["contract_id"])
                           else "contract")
    return out


REFERRALS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed", "tech_review_referrals.csv")


def decide(rows, referrals=None):
    """-> (flips, candidates, conflicts). Pure: no database."""
    flips, candidates = [], []
    for r in rows:
        e = techrules.evaluate(r)
        if not e["outcome"]:
            continue
        if r.get("curated"):
            # A person decided this row; a rule never overrides them. If the rule would
            # flip it, say so — a ruling newer than the decision may need it revisited.
            if e["outcome"] == "decided":
                candidates.append(dict(r, reason=f"{classificationcases.CURATED_CONFLICT}{e['reason']}",
                                       rule=e["rule"]))
            continue
        if e["outcome"] == "decided":
            flips.append(dict(r, reason=e["reason"], rule=e["rule"]))
        else:
            candidates.append(dict(r, reason=e["reason"], rule=e["rule"]))
    # Rows the owner referred to a reviewer by hand (api/seed/tech_review_referrals.csv).
    taken = {x["contract_id"] for x in flips + candidates}
    candidates += techrules.referral_candidates(rows, referrals or {}, taken)
    return flips, candidates


def report(rows, flips, candidates, show=True):
    print(f"{len(rows)} technology rows evaluated against {len(techrules.RULES)} rules")
    by_rule = defaultdict(list)
    for f in flips:
        by_rule[f["rule"]].append(f)
    for rule in techrules.RULE_NAMES:
        fs = sorted(by_rule.get(rule, []), key=lambda f: -float(f.get("value") or 0))
        print(f"\n== {rule}: {len(fs)} rows, ${sum(float(f.get('value') or 0) for f in fs) / 1e6:,.1f}M")
        if show:
            for f in fs:
                print(f"   {f['population'][:15]:15} ${float(f.get('value') or 0) / 1e6:9.2f}M  {f['contract_id']:22} "
                      f"{str(f.get('agency') or '')[:18]:18} {str(f.get('vendor_name') or '')[:22]:22} "
                      f"{str(f.get('contract_title') or '')[:58]}  [{f['reason'][:60]}]")
    print("\nTotals that move (value of the rows flipped):")
    for pop in ("contract", "PASSPort master", "checkbook master"):
        fs = [f for f in flips if f["population"] == pop]
        print(f"   {pop:16} {len(fs):4} rows  ${sum(float(f.get('value') or 0) for f in fs) / 1e6:,.1f}M")
    print(f"\n{len(candidates)} rows the rules cannot decide -> classification_review_candidate "
          f"(${sum(float(c.get('value') or 0) for c in candidates) / 1e6:,.1f}M)")
    if show:
        for c in sorted(candidates, key=lambda c: -float(c.get("value") or 0))[:40]:
            print(f"   ${float(c.get('value') or 0) / 1e6:9.2f}M  {c['contract_id']:22} "
                  f"{str(c.get('contract_title') or '')[:58]}  [{c['reason'][:70]}]")


async def write(flips, candidates, full):
    for stmt in DDL:
        await PostgresModelAsync.execute(stmt)
    for f in flips:
        # ⚠ `AND NOT curated`: a row a person decided between the read and this write wins.
        await PostgresModelAsync.execute(
            f"UPDATE {TABLE[f['source']]} SET tech_relevant = false, curated = true, "
            "curated_rule = $2, curated_note = $3 WHERE contract_id = $1 AND NOT coalesce(curated, false)",
            [f["contract_id"], f["rule"], f"rule {f['rule']} ({techrules.by_name(f['rule'])['ruling']}): "
                                          f"{f['reason']}"[:2000]])
    if full:
        await PostgresModelAsync.execute(
            "DELETE FROM classification_review_candidate WHERE kind = $1", [techrules.KIND])
    for c in candidates:
        await PostgresModelAsync.execute(
            """INSERT INTO classification_review_candidate
                   (kind, item_key, title, value, reason, rule, source, detected_at)
               VALUES ($1, $2, $3, $4, $5, $6, $7, now())
               ON CONFLICT (kind, item_key) DO UPDATE SET title = EXCLUDED.title, value = EXCLUDED.value,
                   reason = EXCLUDED.reason, rule = EXCLUDED.rule, source = EXCLUDED.source,
                   detected_at = now()""",
            [techrules.KIND, c["contract_id"], (c.get("contract_title") or "")[:500],
             float(c.get("value") or 0), c["reason"][:1000], c.get("rule"), c["source"]])


async def rule_pass(ids, label=""):
    """The post-classification pass the classifiers call on the rows they just wrote."""
    if not ids:
        return 0
    rows = await load_rows(only_ids=ids)
    flips, candidates = decide(rows, techrules.load_referrals(REFERRALS))
    await write(flips, candidates, full=False)
    print(f"[rules{label}] {len(rows)} new technology rows checked: {len(flips)} excluded by an owner "
          f"ruling, {len(candidates)} sent to review", flush=True)
    return len(flips)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write; default is a dry run")
    ap.add_argument("--quiet", action="store_true", help="totals only")
    ap.add_argument("--json", default="", help="also write the flips and candidates to this file")
    args = ap.parse_args()
    rows = await load_rows()
    if not rows:
        print("FAIL: no technology rows to evaluate (empty tables, or the read failed)")
        return 2
    flips, candidates = decide(rows, techrules.load_referrals(REFERRALS))
    report(rows, flips, candidates, show=not args.quiet)
    if args.json:
        import json
        keep = ("contract_id", "source", "population", "value", "agency", "vendor_name",
                "contract_title", "rule", "reason")
        with open(args.json, "w") as fh:
            json.dump({"flips": [{k: f.get(k) for k in keep} for f in flips],
                       "candidates": [{k: c.get(k) for k in keep} for c in candidates]}, fh, indent=1, default=str)
    if not args.apply:
        print("\nDRY RUN: nothing written. Re-run with --apply.")
        return 0
    await write(flips, candidates, full=True)
    print(f"\napplied: {len(flips)} rows excluded (curated, with their rule); "
          f"{len(candidates)} review candidates written. Restart the api, then cache:clear.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()) or 0)
