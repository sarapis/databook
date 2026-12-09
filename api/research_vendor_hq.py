#!/usr/bin/env python3
"""Where each Digital Services vendor is headquartered, web-researched with citations.

Owner, 2026-09-30: a "where vendors are based" section on the Vendors page. States
count the HQ of the company the City PAYS; countries count its ultimate PARENT's HQ.

⚠⚠ WHY NOT PASSPort's ADDRESS ALONE. `vendor_entity_summary` holds the address each
supplier registered with the City (946 of the 954 vendors, 99.8% of the value), and
it is right for most (Microsoft: Redmond; IBM: Armonk; Axon: Scottsdale). But it is
the registered or remit-to office: Tyler Technologies is "Yarmouth, Maine" there,
its HQ is Plano, Texas. And it is always the US contracting entity, so Accenture
LLP reads Chicago and Ivalua Inc Redwood City, with no trace of Dublin or Paris.
PASSPort is the FALLBACK and the cross-check; this job is the research.

⚠⚠ NO SOURCES, NO ROW (verify_license_identities.py's rule, for the same reason).
A finding without grounding citations is stored as `grounded = false`, carries no
location, and the page falls back to PASSPort for it.
⚠⚠ SEARCH, THEN EXTRACT. JSON-only output disables grounding (measured 2026-08-13),
so step 1 searches and answers in prose with `gemini-3.5-flash` (the lite model
answers from recall); step 2 parses that prose with the lite model and a schema.

⚠ The universe is the PAGE's: the vendors `/oce/digital-reform/all` lists, read
from the api (as refresh_master_orders.py reads the Products masters). Keyed by
PASSPort supplier id through the page's own id (vendorids.unique_map, never a
name join), else by the normalized name.
⚠ Incremental: a vendor already researched is skipped; an ungrounded one is asked
again after RECHECK_DAYS; `--refresh` asks everyone again.

    docker compose run --rm --no-deps -T --entrypoint python api research_vendor_hq.py --sample 10
    docker compose run --rm --no-deps -T --entrypoint python api research_vendor_hq.py --apply
"""
import argparse
import asyncio
import json
import os
import re
import sys
import time
import urllib.request

from google import genai
from google.genai import types

from modules import autoload  # noqa: F401  (sys.path + config bootstrap)
from postgrex import PostgresModelAsync  # noqa: E402

import logging  # noqa: E402
# The SDK warns on every call that the response carries a thought signature;
# 3 lines per vendor buried the results in the dry run.
logging.getLogger("google_genai").setLevel(logging.ERROR)
logging.getLogger("google_genai.types").setLevel(logging.ERROR)

API = os.environ.get("VENDOR_HQ_API", "http://api:8000")
MODEL = "gemini-3.5-flash"          # ⚠ grounds; the lite model does not
EXTRACT_MODEL = "gemini-3.1-flash-lite"
PRICES = {"gemini-3.5-flash": (1.50, 9.00), "gemini-3.1-flash-lite": (0.25, 1.50)}
RECHECK_DAYS = 30
USAGE, EXTRACT_USAGE = [], []

DDL = [
    """CREATE TABLE IF NOT EXISTS vendor_hq (
        key text PRIMARY KEY,
        vendor_id text,
        vendor_name text NOT NULL,
        company_city text, company_state text, company_country text,
        is_subsidiary boolean,
        parent_name text, parent_city text, parent_country text,
        confidence text, note text,
        sources jsonb,
        passport_city text, passport_state text, passport_country text,
        grounded boolean NOT NULL,
        model text,
        checked_at timestamptz NOT NULL DEFAULT now()
    )""",
]

PROMPT = """You are finding where a company that sells technology to New York City
government is headquartered, for a public transparency site.
You will be given the company's name as it appears on City contracts, and the address
it registered with the City. That address may be a branch, sales or remit-to office,
not the headquarters.
USE WEB SEARCH. Answer only what the search supports; if it does not settle something,
say so rather than answering from memory.
Report, in plain prose:
1. Where THIS company (the business named, or the one it trades as) is headquartered:
   city, state or province, country.
2. Whether it is a subsidiary, division or US arm of another company. If so, the
   ultimate parent company and where that parent is headquartered: city, country.
3. How sure the sources make you: high, medium or low.
If the name is ambiguous (several companies share it), say which one matches a
technology vendor to a US city government, and lower your confidence."""

SCHEMA = {
    "type": "object",
    "properties": {
        "company_city": {"type": "string"},
        "company_state": {"type": "string", "description": "US state or non-US province/region, full name"},
        "company_country": {"type": "string", "description": "full English country name"},
        "is_subsidiary": {"type": "boolean"},
        "parent_name": {"type": "string"},
        "parent_city": {"type": "string"},
        "parent_country": {"type": "string", "description": "full English country name"},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "note": {"type": "string", "description": "one short sentence, or empty"},
    },
    "required": ["company_country", "is_subsidiary", "confidence"],
}

# The state/country vocabulary and its normalizers have ONE owner, shared with the
# public map (routers/oce.py) and the review queue (routers/vendor_hq_review.py).
from modules.vendorhq import US_STATES, norm_name, norm_country, norm_state  # noqa: E402,F401


def page_vendors():
    """The Vendors page's own list, every page of it."""
    out, page = [], 1
    while True:
        with urllib.request.urlopen(
                f"{API}/oce/digital-reform/all?vendor_page={page}&vendor_limit=100", timeout=300) as r:
            v = json.loads(r.read())["vendors"]
        out.extend(v.get("vendors") or [])
        if page >= int(v.get("total_pages") or 0):
            break
        page += 1
    return out


def key_of(v):
    return str(v["vendor_id"]) if v.get("vendor_id") else "name:" + norm_name(v["vendor_name"])


def _research(v, passport):
    """Step 1 (grounded prose) then step 2 (extraction). (fields | None, sources)."""
    cli = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    pp = ", ".join(x for x in (passport.get("city"), passport.get("state"), passport.get("country")) if x) \
        or "not recorded"
    q = (f"Company name on New York City contracts: {v['vendor_name']}\n"
         f"Address it registered with the City: {pp}\n\n"
         f"Where is this company headquartered? Is it a subsidiary or US arm of another "
         f"company, and if so, where is the parent headquartered?")
    resp = cli.models.generate_content(
        model=MODEL, contents=q,
        config=types.GenerateContentConfig(
            system_instruction=PROMPT,
            tools=[types.Tool(google_search=types.GoogleSearch())], temperature=0))
    u = getattr(resp, "usage_metadata", None)
    if u is not None:
        USAGE.append((u.prompt_token_count or 0, u.candidates_token_count or 0,
                      getattr(u, "thoughts_token_count", 0) or 0))
    gm = getattr(resp.candidates[0], "grounding_metadata", None) if resp.candidates else None
    chunks = (getattr(gm, "grounding_chunks", None) or []) if gm else []
    if not chunks:
        return None, []                                  # ⚠ THE GATE: recall is not research
    sources, seen = [], set()
    for c in chunks[:6]:
        web = getattr(c, "web", None)
        if web and (web.title or "") not in seen:
            seen.add(web.title or "")
            sources.append({"title": web.title or "", "uri": web.uri or ""})
    prose = (resp.text or "").strip()
    if not prose:
        return None, sources
    ex = cli.models.generate_content(
        model=EXTRACT_MODEL,
        contents=("Extract the fields from this research note. Use only what it says; "
                  "leave a field empty rather than inferring.\n\n" + prose[:6000]),
        config=types.GenerateContentConfig(response_mime_type="application/json",
                                           response_schema=SCHEMA, temperature=0))
    u2 = getattr(ex, "usage_metadata", None)
    if u2 is not None:
        EXTRACT_USAGE.append((u2.prompt_token_count or 0, u2.candidates_token_count or 0,
                              getattr(u2, "thoughts_token_count", 0) or 0))
    try:
        return json.loads(ex.text), sources
    except (ValueError, TypeError):
        return None, sources


def normalize(f):
    """Canonical country names and US state names; a non-subsidiary is its own parent."""
    cc = norm_country(f.get("company_country"))
    pc = norm_country(f.get("parent_country")) if f.get("is_subsidiary") else cc
    return {
        "company_city": (f.get("company_city") or "").strip() or None,
        "company_state": norm_state(f.get("company_state"), cc),
        "company_country": cc,
        "is_subsidiary": bool(f.get("is_subsidiary")),
        "parent_name": ((f.get("parent_name") or "").strip() or None) if f.get("is_subsidiary") else None,
        "parent_city": ((f.get("parent_city") or "").strip() or None) if f.get("is_subsidiary") else None,
        "parent_country": pc or cc,
        "confidence": f.get("confidence") or "low",
        "note": (f.get("note") or "").strip()[:300] or None,
    }


def cost():
    pin = sum(u[0] for u in USAGE); pout = sum(u[1] + u[2] for u in USAGE)
    ein = sum(u[0] for u in EXTRACT_USAGE); eout = sum(u[1] + u[2] for u in EXTRACT_USAGE)
    a, b = PRICES[MODEL]; c, d = PRICES[EXTRACT_MODEL]
    return pin / 1e6 * a + pout / 1e6 * b + ein / 1e6 * c + eout / 1e6 * d


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write vendor_hq (default: dry run)")
    ap.add_argument("--sample", type=int, default=10, help="dry run: vendors to research, largest first")
    ap.add_argument("--max", type=int, default=0, help="--apply: cap on lookups this run (0 = all)")
    ap.add_argument("--refresh", action="store_true", help="research every vendor again")
    ap.add_argument("--vendor", action="append", default=None, help="research these names only")
    ap.add_argument("--concurrency", type=int, default=4)
    args = ap.parse_args()

    vendors = sorted(page_vendors(), key=lambda v: -float(v.get("total_awarded") or 0))
    if not vendors:
        raise SystemExit("zero vendors from the page payload: refusing to report success")
    print(f"{len(vendors)} vendors on the page", flush=True)

    pp_rows = await PostgresModelAsync.select_safe(
        "SELECT vendor_name_norm AS k, city, state, country FROM vendor_entity_summary") or []
    passport = {}
    for r in pp_rows:
        passport.setdefault(r["k"], dict(r))

    known = {}
    if args.apply:
        for stmt in DDL:
            await PostgresModelAsync.execute(stmt)
        for r in await PostgresModelAsync.select_safe(
                "SELECT key, grounded, checked_at < now() - make_interval(days => $1) AS stale FROM vendor_hq",
                [RECHECK_DAYS]) or []:
            known[r["key"]] = (r["grounded"], r["stale"])

    if args.vendor:
        want = {norm_name(n) for n in args.vendor}
        todo = [v for v in vendors if norm_name(v["vendor_name"]) in want]
    else:
        todo = [v for v in vendors if args.refresh or key_of(v) not in known
                or (not known[key_of(v)][0] and known[key_of(v)][1])]
    todo = (todo[:args.max] if args.max else todo) if args.apply else todo[:args.sample]
    print(f"researching {len(todo)}{'' if args.apply else ' (DRY RUN: nothing is written)'}", flush=True)

    sem = asyncio.Semaphore(args.concurrency)
    stats = {"grounded": 0, "refused": 0, "errors": 0, "disagree_state": 0}

    async def one(i, v):
        pp = passport.get(norm_name(v["vendor_name"])) or {}
        async with sem:
            try:
                fields, sources = await asyncio.to_thread(_research, v, pp)
            except Exception as exc:  # noqa: BLE001
                stats["errors"] += 1
                print(f"  ! {v['vendor_name']}: {type(exc).__name__}: {str(exc)[:160]}", flush=True)
                return
        n = normalize(fields) if fields else None
        ok = bool(n and n["company_country"])
        stats["grounded" if ok else "refused"] += 1
        pp_state = norm_state(pp.get("state"), norm_country(pp.get("country")))
        if ok and pp_state and n["company_state"] and pp_state != n["company_state"]:
            stats["disagree_state"] += 1
        line = (f"{n['company_city']}, {n['company_state'] or '-'}, {n['company_country']}"
                + (f"  [parent {n['parent_name']} / {n['parent_country']}]" if n["is_subsidiary"] else "")
                + f"  ({n['confidence']}, {len(sources)} sources)") if ok else "no grounded answer"
        print(f"  {i + 1:>4}. {v['vendor_name'][:44]:44} {line}   | PASSPort: "
              f"{pp.get('city') or '-'}, {pp.get('state') or '-'}", flush=True)
        if args.apply:
            n = n if ok else {k: None for k in ("company_city", "company_state", "company_country",
                                                "is_subsidiary", "parent_name", "parent_city",
                                                "parent_country", "confidence", "note")}
            await PostgresModelAsync.execute(
                """INSERT INTO vendor_hq (key, vendor_id, vendor_name, company_city, company_state,
                       company_country, is_subsidiary, parent_name, parent_city, parent_country,
                       confidence, note, sources, passport_city, passport_state, passport_country,
                       grounded, model, checked_at)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13::jsonb,$14,$15,$16,$17,$18, now())
                   ON CONFLICT (key) DO UPDATE SET vendor_id=EXCLUDED.vendor_id, vendor_name=EXCLUDED.vendor_name,
                       company_city=EXCLUDED.company_city, company_state=EXCLUDED.company_state,
                       company_country=EXCLUDED.company_country, is_subsidiary=EXCLUDED.is_subsidiary,
                       parent_name=EXCLUDED.parent_name, parent_city=EXCLUDED.parent_city,
                       parent_country=EXCLUDED.parent_country, confidence=EXCLUDED.confidence,
                       note=EXCLUDED.note, sources=EXCLUDED.sources, passport_city=EXCLUDED.passport_city,
                       passport_state=EXCLUDED.passport_state, passport_country=EXCLUDED.passport_country,
                       grounded=EXCLUDED.grounded, model=EXCLUDED.model, checked_at=now()""",
                [key_of(v), str(v["vendor_id"]) if v.get("vendor_id") else None, v["vendor_name"],
                 n["company_city"], n["company_state"], n["company_country"], n["is_subsidiary"],
                 n["parent_name"], n["parent_city"], n["parent_country"], n["confidence"], n["note"],
                 json.dumps(sources), pp.get("city"), pp.get("state"), pp.get("country"),
                 ok, MODEL])

    t0 = time.time()
    await asyncio.gather(*(one(i, v) for i, v in enumerate(todo)))
    looked = stats["grounded"] + stats["refused"]
    print(f"done in {time.time() - t0:.0f}s: {looked} researched, {stats['grounded']} grounded, "
          f"{stats['refused']} refused, {stats['errors']} errors; {stats['disagree_state']} grounded "
          f"answers name a different US state than PASSPort; cost ${cost():.2f}"
          f"{'' if args.apply else ' (DRY RUN, nothing written)'}", flush=True)
    if todo and looked == 0:
        sys.exit(2)          # every lookup failed: not a success
    if todo and stats["grounded"] == 0:
        sys.exit(3)          # nothing grounded: the gate or the model is broken


if __name__ == "__main__":
    asyncio.run(main())
