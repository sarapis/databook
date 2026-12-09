#!/usr/bin/env python3
"""Propose an AI-coding assessment for every assessment unit (owner ruling 2, plan step 5).

THE QUESTION (docs/OPPORTUNITIES-PLAN.md §2.2, verbatim in INSTRUCTION below): is this
well-scoped software that a small City team could build and maintain with AI coding tools
-- forms, case tracking, dashboards, simple workflows -- and not a platform or a regulated
system of record? INCLUDING a product with a good open-source alternative that AI coding
could customise for the City's use case.

ONE PROPOSAL PER UNIT (owner ruling 5, modules/assessmentunit): a product line of a
publisher with several lines, else the publisher. Inputs per unit: its products (the
spellings read off its contracts), the recorded contract purposes, the purchase class,
the build-vs-buy ratings and their rationale, and its open-source candidates (reviewed,
and the catalogue's unreviewed match, labelled as such).

⚠ THE OUTPUT IS AI. It is written as tier 'ai' and every page shows it with the AI
provenance mark until a person confirms or corrects it in the Workspace task `ai-coding`
(tier 'curated', which this script never touches).
⚠ Model choice is measured (eval_ai_coding.csv, --eval): gemini-3.1-flash-lite by default,
the project's measured bulk classifier. A JSON-output instruction disables grounding, so
no search tool is attached: the model answers from the inputs and what it knows.
⚠ THE PROMPT IS TUNED ON THE TRAIN SPLIT ONLY (`--eval --split train`); the test split
(~25%, column `split`) is held out and scored once, at the end. Its worked examples are
categories, never a labelled unit (test_assessment_units.py). It asks what the product DOES,
not what switching would cost: the build-vs-buy rationale answers the second question, and
reading it as the verdict made the classifier say "no" to case trackers (recall 61% → 90%+
on 2026-10-21; the iteration table is in the PR that changed it).
⚠ Read-only unless --apply. --dry-run (the default) and --eval and --sample touch nothing
(test_gemini_dry_runs.py: every write is inside _write, whose first line checks it).
A run that classifies zero units exits non-zero.

    docker compose run --rm --no-deps -T api python classify_ai_coding.py --eval [--split train] </dev/null
    docker compose run --rm --no-deps -T api python classify_ai_coding.py --sample 30 </dev/null
    docker compose run --rm --no-deps -T api python classify_ai_coding.py --apply </dev/null
"""
import argparse
import asyncio
import csv
import json
import os
import random
import sys

from modules import autoload  # noqa: F401,E402
from modules import dbcreds  # noqa: E402
from modules import contractkind  # noqa: E402
from modules import assessmentunit as au  # noqa: E402
from config import Config  # noqa: E402
import asyncpg  # noqa: E402

MODEL = "gemini-3.1-flash-lite"
BATCH_SIZE = 10
CONCURRENCY = 4
DRY_RUN = False                    # set in main(): True unless --apply (and never with --eval/--sample)
SEED_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed")
EVAL = os.path.join(SEED_DIR, "eval_ai_coding.csv")
USAGE = []
PRICES = {"gemini-3.1-flash-lite": (0.25, 1.50), "gemini-3.5-flash-lite": (0.30, 2.50),
          "gemini-3.5-flash": (1.50, 9.00), "gemini-2.5-flash-lite": (0.10, 0.40)}

INSTRUCTION = """You assess New York City government software purchases for an "AI-coding
opportunity".

DEFINITION (the City's own, apply it exactly): an AI-coding opportunity is well-scoped
software that a small City team (two or three developers) could build and maintain with AI
coding tools -- forms, case tracking, dashboards, simple workflows. It is NOT a platform
or a regulated system of record. It INCLUDES a product with a good open-source alternative
that AI coding could customise for the City's use case.

THE QUESTION IS WHAT THE SOFTWARE DOES, NOT HOW HARD IT IS TO SWITCH. A small team with
AI coding tools today builds in weeks what used to take a vendor years. Do not answer "no"
because the product is "specialized", "industry-standard", "deeply integrated", "already
embedded", or because migrating its data or retraining staff would be a large effort: the
build_vs_buy rationale you are given was written for a different question (switching cost)
and often says exactly that. Use it for what it says about WHAT the product does, not for
its verdict. Judge what the City uses the product FOR, read from its purposes.

YES -- these are the definition's own kind of software (verdict strong or possible):
- case management, case or client tracking, matter management for a legal office, referral
  or complaint tracking, correspondence tracking, grants monitoring, inspections;
- forms, applications, certifications, surveys, field data collection;
- dashboards, reporting, business intelligence, data visualisation, open-data portals;
- workflow, approvals, task and project tracking, e-signature routing, work orders,
  scheduling and booking, space management, training and learning management;
- apps built on a low-code or no-code tool: judge the apps, which are forms and workflows,
  not the tool.
A product with a GOOD open-source alternative listed in open_source_candidates (confidence
"strong", or a reviewed "partial") that covers the purposes is an opportunity to customise
that base, even if the product itself is large (an LMS, a BI suite, a data portal).

NO -- only these:
- PLATFORMS: infrastructure, operating systems, databases, search engines, networking,
  security tooling, virtualisation, mainframe software, GIS platforms, ERP and enterprise
  asset management, telephony and contact centres, general productivity suites;
- REGULATED SYSTEMS OF RECORD: health and clinical records (EHR, patient care, labs),
  criminal-justice, police, court, warrant or evidence systems, tax, revenue, billing,
  payroll and finance, capital-programme budgets and payments, student records (including
  special-education plans), homeless management (HMIS), biometrics, 911,
  dispatch, emergency management and life-safety alerting;
- something whose value is proprietary DATA or CONTENT (data feeds, sentiment or event
  detection, legal research, courses), a SERVICE delivered by people (counselling, therapy,
  advisers, consulting), or a NETWORK of outside participants (a provider referral network);
- something tied to HARDWARE (cameras, sensors, telematics, kiosks, devices).
If ANY purpose of the unit falls in a NO category, the unit is "no".

VERDICTS:
- "strong": squarely forms, tracking, dashboards or simple workflows, with ordinary data,
  for one office or programme;
- "possible": within the definition, but sensitive data (child welfare, social services,
  legal), payments, legal-evidence requirements, many outside users, or City-wide scale
  make it uncertain. Sensitive data ALONE does not make a unit "no": case tracking or
  reporting over child-welfare or social-services data is "possible" unless it IS one of
  the regulated records named above;
- "no": a NO category above, or the purposes do not say what the software does.

WORKED EXAMPLES (illustrations, not units you will see):
- "Permit application intake and review", products "XYZ Permits" -> strong, build-fresh:
  an online form with a review workflow.
- "Case management for youth services providers" -> possible, build-fresh: case tracking,
  but child-welfare data.
- "Legal matter management for the Law Department" -> possible, build-fresh: case tracking
  with document links; a legal office, not a court or police system.
- "Online surveys", candidates "LimeSurvey (strong, reviewed)" -> strong,
  customise-open-source, oss_base LimeSurvey.
- "Business intelligence and reporting", candidates "Apache Superset (partial, unreviewed)"
  -> possible, customise-open-source, oss_base Apache Superset: dashboards over existing data.
- "Facilities work orders and space management" -> possible, build-fresh (or customise a
  listed open-source CMMS): work-order tracking is a simple workflow.
- "Enterprise search and document discovery", candidates "OpenSearch (adjacent)" -> no:
  a search platform; an adjacent candidate does not make it an opportunity.
- "Electronic patient care reporting" -> no: a clinical record.
- "Fleet telematics and GPS tracking" -> no: hardware.
- "Investigative case management" for the police -> no: criminal justice.
- "Enterprise asset management and ERP" -> no: a platform and a system of record.

For each unit return:
- evidence: one sentence citing the inputs (purposes, products, class) that decided it;
- scope_notes: one sentence on what the City team would build (or why not);
- verdict: "strong", "possible" or "no";
- kind: "build-fresh" or "customise-open-source" when verdict is not "no" (use
  "customise-open-source" only when a specific open-source product is a good base), else
  "none";
- oss_base: that open-source product, else "".
Judge the PRODUCT LINE as described by its purposes, not the vendor's other products."""


def schema():
    return {"type": "object", "properties": {"results": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "unit": {"type": "string"},
            "verdict": {"type": "string", "enum": list(au.AI_VERDICTS)},
            "kind": {"type": "string", "enum": list(au.AI_KINDS) + ["none"]},
            "oss_base": {"type": "string"},
            "scope_notes": {"type": "string"},
            "evidence": {"type": "string"},
        },
        "required": ["unit", "verdict", "kind", "oss_base", "scope_notes", "evidence"],
        # The reasons come BEFORE the verdict, so the verdict is decided after them.
        "propertyOrdering": ["unit", "evidence", "scope_notes", "verdict", "kind", "oss_base"]}}},
        "required": ["results"]}


async def _write(conn, sql, *args):
    if DRY_RUN:
        return
    await conn.execute(sql, *args)


async def gather(conn):
    """[unit dict], one per assessment unit in scope, with the classifier's inputs."""
    lf_cols = {r["column_name"] for r in await conn.fetch(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'license_family'")}
    if "product_line" not in lf_cols:
        raise SystemExit("license_family has no product_line: run build_license_families.py first")
    lines = au.lines_of([dict(r) for r in await conn.fetch(
        "SELECT DISTINCT family, product_line, is_generic FROM license_family")])
    rows = await conn.fetch(f"""
        WITH c AS (
            SELECT DISTINCT ON (contract_id) contract_id, coalesce(current_amount, award_amount)::float8 AS amount
              FROM contracts WHERE contract_id IS NOT NULL
             ORDER BY contract_id, coalesce(current_amount, 0) DESC, coalesce(award_amount, 0) DESC)
        SELECT lf.family, lf.product_line, lf.product_raw, e.license_purpose, e.build_vs_buy,
               e.rationale, c.contract_id,
               CASE WHEN {contractkind.sql_is_master('c.contract_id')} THEN 0 ELSE c.amount END AS amount
          FROM digital_contract_enrichment e
          JOIN c ON c.contract_id = e.contract_id
          JOIN license_family lf ON lf.product_raw = e.license_product
         WHERE e.is_license AND NOT lf.is_generic
         ORDER BY lf.family, lf.product_line, c.contract_id""")
    fam_value, line_value, by_line = {}, {}, {}
    for r in rows:
        fam_value[r["family"]] = fam_value.get(r["family"], 0.0) + float(r["amount"] or 0)
        line_value[r["product_line"]] = line_value.get(r["product_line"], 0.0) + float(r["amount"] or 0)
        by_line.setdefault((r["family"], r["product_line"]), []).append(r)
    classes = {r["family"]: r["class"] for r in await conn.fetch(
        "SELECT family, class FROM license_family_class")} \
        if await conn.fetchval("SELECT to_regclass('public.license_family_class') IS NOT NULL") else {}
    cands = {}
    if await conn.fetchval("SELECT to_regclass('public.license_replacement_candidate') IS NOT NULL"):
        for r in await conn.fetch(au.rendered_sql("license_replacement_candidate",
                                                  "a.tier IN ('curated', 'auto') AND a.candidate <> ''")):
            u = r["product_line"] if r["unit_state"] == au.LINE else r["publisher"]
            cands.setdefault(u, []).append(
                f"{r['candidate']} ({r['confidence']}, {'reviewed' if r['tier'] == 'curated' else 'unreviewed catalogue match'})")
    out = []
    for pub, line, kind, _names, value in au.units(fam_value, line_value, lines):
        unit = au.unit_name(kind, pub, line)
        rs = [r for (p, ln), v in by_line.items() if p == pub and (kind == au.PUBLISHER or ln == line)
              for r in v]
        if not rs:
            continue
        bvb = {}
        for r in rs:
            if r["build_vs_buy"]:
                bvb[r["build_vs_buy"]] = bvb.get(r["build_vs_buy"], 0) + 1
        out.append({
            "unit": unit, "publisher": pub, "product_line": line, "unit_kind": kind,
            "value": round(value, 2),
            "products": sorted({r["product_raw"] for r in rs})[:8],
            "purposes": sorted({r["license_purpose"] for r in rs if r["license_purpose"]})[:8],
            "purchase_class": classes.get(line) or classes.get(pub) or "unknown",
            "build_vs_buy": bvb,
            "rationale": sorted({(r["rationale"] or "")[:220] for r in rs if r["rationale"]})[:3],
            "open_source_candidates": cands.get(unit, [])[:3],
            "contracts": len({r["contract_id"] for r in rs}),
        })
    return out


def payload_of(unit):
    """What the model is shown about one unit."""
    return {k: unit[k] for k in ("unit", "publisher", "products", "purposes", "purchase_class",
                                 "build_vs_buy", "rationale", "open_source_candidates")}


def _batch(batch):
    from google import genai
    from google.genai import types
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise SystemExit("GEMINI_API_KEY not set")
    cli = genai.Client(api_key=key)
    payload = [payload_of(b) for b in batch]
    resp = cli.models.generate_content(
        model=MODEL, contents="Assess these units:\n" + json.dumps(payload),
        config=types.GenerateContentConfig(system_instruction=INSTRUCTION,
                                           response_mime_type="application/json",
                                           response_schema=schema(), temperature=0))
    u = getattr(resp, "usage_metadata", None)
    if u is not None:
        USAGE.append((getattr(u, "prompt_token_count", 0) or 0,
                      getattr(u, "candidates_token_count", 0) or 0,
                      getattr(u, "thoughts_token_count", 0) or 0))
    return json.loads(resp.text).get("results", [])


async def classify(units):
    """{unit name: result}. Batches run in threads, CONCURRENCY at a time."""
    sem = asyncio.Semaphore(CONCURRENCY)
    out = {}

    async def run(batch):
        async with sem:
            for attempt in range(3):
                try:
                    res = await asyncio.to_thread(_batch, batch)
                    break
                except Exception as exc:  # noqa: BLE001 - retried, then reported
                    if attempt == 2:
                        print(f"  ⚠ batch failed: {type(exc).__name__}: {exc}")
                        return
                    await asyncio.sleep(2 * (attempt + 1))
            names = {au.fold(b["unit"]): b["unit"] for b in batch}
            for r in res:
                n = names.get(au.fold(r.get("unit") or ""))
                if n:
                    out[n] = r
    await asyncio.gather(*(run(units[i:i + BATCH_SIZE]) for i in range(0, len(units), BATCH_SIZE)))
    return out


def report_spend(n):
    if not USAGE:
        print("No usage metadata returned: spend UNKNOWN.")
        return
    pin = sum(u[0] for u in USAGE)
    outp = sum(u[1] + u[2] for u in USAGE)
    pr = PRICES.get(MODEL)
    cost = (pin / 1e6 * pr[0] + outp / 1e6 * pr[1]) if pr else None
    print(f"Tokens: input {pin:,}, output {outp:,}" +
          (f"; cost ${cost:.4f} at {MODEL} list price (${cost / max(n, 1):.5f}/unit)" if pr else ""))


SPLITS = ("train", "test")


def read_eval(path=EVAL, split="all"):
    """The labelled units; `split` 'train' or 'test' keeps that part only. ⚠ TEST IS HELD
    OUT: a prompt is tuned on train and scored on test once, at the end (overfitting guard)."""
    with open(path, newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(l for l in fh if not l.lstrip().startswith("#"))
                if (r.get("unit") or "").strip()]
    return rows if split == "all" else [r for r in rows if r.get("split") == split]


def print_report(title, rep):
    print(f"== {title}")
    for k, v in rep.items():
        if k == "disagreements":
            print(f"{k} ({len(v)}):")
            for d in v:
                print(f"  - {d}")
        else:
            print(f"{k}: {v if isinstance(v, str) else '  by count ' + v[0] + '   by value ' + v[1]}")


def score(labels, got):
    """Precision by count AND by value (owner: the errors sit in the middle of the value
    range, so a count alone hides them). Returns the report dict."""
    def opp(v):
        return v in ("strong", "possible")
    rows = []
    for lab in labels:
        g = got.get(lab["unit"])
        if g is None:
            continue
        rows.append((lab, g, float(lab.get("value_m") or 0)))
    tot_n, tot_v = len(rows), sum(v for *_x, v in rows)
    exact = [r for r in rows if r[0]["verdict"] == r[1]["verdict"]]
    pred = [r for r in rows if opp(r[1]["verdict"])]
    tp = [r for r in pred if opp(r[0]["verdict"])]
    actual = [r for r in rows if opp(r[0]["verdict"])]
    both = [r for r in tp if r[0]["kind"]]
    kind_ok = [r for r in both if r[0]["kind"] == (r[1]["kind"] if r[1]["kind"] != "none" else "")]
    cust = [r for r in rows if r[0]["kind"] == "customise-open-source"]
    cust_ok = [r for r in cust if r[1]["kind"] == "customise-open-source"]

    def pct(a, b):
        return f"{len(a)}/{len(b)} = {len(a) / len(b) * 100:.0f}%" if b else "n/a"

    def vpct(a, b):
        sa, sb = sum(r[2] for r in a), sum(r[2] for r in b)
        return f"${sa:,.1f}M/${sb:,.1f}M = {sa / sb * 100:.0f}%" if sb else "n/a"
    return {
        "scored": f"{tot_n} of {len(labels)} labelled units (${tot_v:,.1f}M)",
        "verdict exact": (pct(exact, rows), vpct(exact, rows)),
        "opportunity precision (said strong/possible, label agrees)": (pct(tp, pred), vpct(tp, pred)),
        "opportunity recall (label strong/possible, found)": (pct(tp, actual), vpct(tp, actual)),
        "kind agreement where both say opportunity": (pct(kind_ok, both), vpct(kind_ok, both)),
        "customise-open-source cases found": (pct(cust_ok, cust), vpct(cust_ok, cust)),
        "disagreements": [f"{r[0]['unit']}: label {r[0]['verdict']}/{r[0]['kind'] or '-'}, "
                          f"AI {r[1]['verdict']}/{r[1]['kind']} ({r[1].get('oss_base') or ''})"
                          for r in rows if r[0]["verdict"] != r[1]["verdict"]
                          or (opp(r[0]["verdict"]) and r[0]["kind"] != (r[1]["kind"] if r[1]["kind"] != "none" else ""))],
    }


async def main():
    global MODEL, DRY_RUN
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write tier 'ai' rows (else read-only)")
    ap.add_argument("--dry-run", action="store_true", help="read-only (the default)")
    ap.add_argument("--eval", action="store_true", help="score against seed/eval_ai_coding.csv; writes nothing")
    ap.add_argument("--sample", type=int, default=0, help="propose for N random units; writes nothing")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--unit", action="append", default=[],
                    help="only this unit (a product line, or a one-line publisher); repeatable")
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--split", choices=("all",) + SPLITS, default="all",
                    help="--eval on this part of the labels only (tune on train; test is held out)")
    ap.add_argument("--list-units", action="store_true",
                    help="print every unit in scope (name, publisher, $M) and stop; no model call")
    ap.add_argument("--show-inputs", action="store_true",
                    help="print each unit's inputs as sent to the model (read-only runs)")
    args = ap.parse_args()
    MODEL = args.model
    DRY_RUN = args.dry_run
    if not args.apply or args.eval or args.sample:
        DRY_RUN = True                 # read-only unless --apply, whatever else is asked
    conn = await asyncpg.connect(**dbcreds.settings(Config.db))
    try:
        units = await gather(conn)
        print(f"{len(units)} assessment units in scope "
              f"({sum(1 for u in units if u['unit_kind'] == au.LINE)} product lines, "
              f"{sum(1 for u in units if u['unit_kind'] == au.PUBLISHER)} publishers); model {MODEL}"
              + ("" if not DRY_RUN else "; READ-ONLY"))
        if args.list_units:
            for u in sorted(units, key=lambda x: -x["value"]):
                print(f"UNIT {u['unit']}\t{u['publisher']}\t{u['value'] / 1e6:.2f}")
            return 0
        if args.eval:
            labels = read_eval(split=args.split)
            want = {au.fold(l["unit"]) for l in labels}
            units = [u for u in units if au.fold(u["unit"]) in want]
            missing = sorted(want - {au.fold(u["unit"]) for u in units})
            if missing:
                print(f"  ⚠ {len(missing)} labelled unit(s) not in scope here: {missing}")
        elif args.sample:
            units = random.Random(20261021).sample(units, min(args.sample, len(units)))
        if args.unit:
            only = {au.fold(u) for u in args.unit}
            units = [u for u in units if au.fold(u["unit"]) in only]
        if args.limit:
            units = units[:args.limit]
        if args.show_inputs:
            for u in units:
                print("INPUT " + json.dumps(payload_of(u)))
        got = await classify(units)
        report_spend(len(units))
        if not got:
            print("REFUSING: the model classified no unit")
            return 1
        if args.eval:
            by_fold = {au.fold(k): v for k, v in got.items()}
            for part in ((args.split,) if args.split != "all" else SPLITS + ("all",)):
                labels = read_eval(split=part)
                print_report(f"split {part}", score(labels, {
                    l["unit"]: by_fold[au.fold(l["unit"])] for l in labels if au.fold(l["unit"]) in by_fold}))
            return 0
        verdicts = {}
        for u in units:
            g = got.get(u["unit"])
            if not g:
                continue
            verdicts[g["verdict"]] = verdicts.get(g["verdict"], 0) + 1
            if DRY_RUN:
                print(f"  {u['unit']:<40} {u['value'] / 1e6:>8.2f}M  {g['verdict']:<8} {g['kind']:<22} "
                      f"{g.get('oss_base') or '':<14} {g.get('scope_notes') or ''}")
        print(f"verdicts: {verdicts}")
        if DRY_RUN:
            print("read-only: nothing written (add --apply to write tier 'ai' rows)")
            return 0
        await _write(conn, au.AI_DDL)
        n = 0
        for u in units:
            g = got.get(u["unit"])
            if not g:
                continue
            await _write(conn, f"""
                INSERT INTO {au.AI_TABLE} (family, product_line, unit_kind, verdict, kind, oss_base,
                                           scope_notes, evidence, tier, model, source, assessed_at)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, 'ai', $9, 'classifier', now())
                ON CONFLICT (family, product_line, tier) DO UPDATE
                   SET unit_kind = EXCLUDED.unit_kind, verdict = EXCLUDED.verdict, kind = EXCLUDED.kind,
                       oss_base = EXCLUDED.oss_base, scope_notes = EXCLUDED.scope_notes,
                       evidence = EXCLUDED.evidence, model = EXCLUDED.model, assessed_at = now()""",
                u["publisher"], u["product_line"], u["unit_kind"], g["verdict"],
                "" if g["kind"] == "none" or g["verdict"] == "no" else g["kind"],
                (g.get("oss_base") or "").strip() if g["kind"] == "customise-open-source" else "",
                (g.get("scope_notes") or "").strip(), (g.get("evidence") or "").strip(), MODEL)
            n += 1
        await au.requeue(conn)
        print(f"wrote {n} AI-coding proposal(s) (tier 'ai')")
        return 0 if n else 1
    finally:
        await conn.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()) or 0)
