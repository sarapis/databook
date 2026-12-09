"""Upcoming technology solicitations (owner, 2026-10-08; docs/UPCOMING-SOLICITATIONS-PLAN.md).

ONE owner for what "upcoming", "technology" and "one solicitation" mean, shared by
the classifier job (classify_solicitations.py, and its post-ingest hook) and the
endpoint the Workspace reads, so the two can never count a different set.

- UPCOMING: PASSPort says `Released` and the due date has not passed, or `Planned`
  and released in the last PLANNED_RECENT_DAYS or later. ⚠ `Planned` alone is not
  upcoming: 842 rows say Planned and many date from 2022 (measured 2026-10-08), a
  plan nobody released.
- ONE SOLICITATION PER EPIN: `solicitations` repeats an EPIN (12,389 rows, 11,107
  EPINs); the row with the latest release date stands for it.
- TECHNOLOGY: the classifier's `tech_relevant`, never a keyword match. Same
  measured model and vocabulary as the contracts' classifier
  (classify_digital_contracts.py: flash-lite, 95.8% on tech_relevant).

⚠ DATES ARE `M/D/YYYY H:MM:SS AM` TEXT here (`10/12/2026 2:00:00 PM`), unlike the
contracts' zero-padded MM/DD/YYYY: contractterm.sql_date reads every one as NULL.
`sql_date()` below takes the date part and allows one-digit months and days.
"""
import hashlib
import json
import os

MODEL = "gemini-3.1-flash-lite"
PLANNED_RECENT_DAYS = 90
# A hook run classifies at most this many (new or changed) solicitations; a
# backfill is the CLI's job (classify_solicitations.py --all).
HOOK_LIMIT = 200

DDL = """
CREATE TABLE IF NOT EXISTS solicitation_enrichment (
    epin               text PRIMARY KEY,
    fact_hash          text NOT NULL,      -- the facts it was classified from
    tech_relevant      boolean,
    is_license         boolean,
    license_product    text,
    function_category  text,
    rationale          text,
    model              text,
    classified_at      timestamptz DEFAULT now(),
    curated            boolean DEFAULT false,   -- human-edited: never overwritten
    curated_note       text
);
CREATE INDEX IF NOT EXISTS idx_solic_enrich_tech ON solicitation_enrichment (tech_relevant);
"""


def sql_date(col: str) -> str:
    """A solicitation date TEXT column (`10/8/2026` or `9/30/2026 12:00:00 AM`) as a
    SQL date; NULL when unusable, so it sorts last and never matches a window."""
    part = f"split_part(trim({col}), ' ', 1)"
    return (f"CASE WHEN {part} ~ '^[0-9]{{1,2}}/[0-9]{{1,2}}/[0-9]{{4}}$' "
            f"THEN TO_DATE({part}, 'MM/DD/YYYY') END")


RELEASE = sql_date('s."Release Date"')
DUE = sql_date('s."Due Date"')

# One row per EPIN (the latest release), with its dates parsed once.
LATEST_SQL = f"""
    SELECT DISTINCT ON (s."EPIN")
           s."EPIN" AS epin, s."Procurement Name" AS name, s."Agency" AS agency,
           s."RFx Status" AS status, s."Release Date" AS release_text, s."Due Date" AS due_text,
           {RELEASE} AS release_date, {DUE} AS due_date,
           s."Main Commodity" AS commodity, s."Industry" AS industry,
           s."Procurement Method" AS method, s."Program" AS program,
           s."wegov-org-id" AS org_id
      FROM solicitations s
     WHERE coalesce(trim(s."EPIN"), '') <> ''
     ORDER BY s."EPIN", {RELEASE} DESC NULLS LAST, s.ctid
"""

# ⚠ The one definition of UPCOMING. `$1` is today (passed in, so a test can pin it).
UPCOMING_WHERE = (
    "((u.status = 'Released' AND u.due_date >= $1::date) OR "
    f"(u.status = 'Planned' AND u.release_date >= $1::date - {PLANNED_RECENT_DAYS}))"
)
UPCOMING_SQL = f"SELECT u.* FROM ({LATEST_SQL}) u WHERE {UPCOMING_WHERE}"


def facts(row) -> dict:
    """What the classifier is shown, and hashed: a solicitation is re-classified
    only when THESE change (a new notice description counts)."""
    return {k: (row.get(k) or "") if hasattr(row, "get") else (row[k] or "")
            for k in ("name", "agency", "commodity", "industry", "method", "program", "notice")}


def fact_hash(row) -> str:
    return hashlib.sha256(json.dumps(facts(row), sort_keys=True).encode()).hexdigest()[:16]


INSTRUCTION = """You classify New York City government SOLICITATIONS (requests for bids or proposals the City has released or plans to release) to find the ones that buy TECHNOLOGY.

Each solicitation has: name (often starting with its EPIN), agency, commodity (PASSPort's Main Commodity), industry, procurement method, program, and sometimes notice (the City Record notice's description, the richest text when present). Prefer notice and commodity over the name.

For each, judge:
- tech_relevant: Is this genuinely buying a digital / IT / software / data product or service (including software licences and maintenance, IT hardware, cloud, telecom/network, IT staffing)? Return false for physical-world work that sounds technical: building security systems installation, HVAC, elevators, vehicles, construction, medical devices, lab equipment, generic office supplies.
- is_license: Is it primarily a software licence, subscription or software maintenance renewal?
- license_product: If is_license, the product or platform name when the text names it (e.g. "SAP", "OpenText Exstream", "Cornerstone"); else "".
- function_category: A 2-4 word capability bucket. Reuse these when they fit: "Website/CMS", "GIS/mapping", "ERP/financials", "Case management", "Cybersecurity", "Data/analytics", "Office productivity", "Staffing/consulting", "Hardware/infrastructure", "Telecom/network", "Identity/access", "Payments", "Document management", "Non-tech".
- rationale: One sentence citing the words you relied on.

Judge only from the fields given; do not invent. Return one result per solicitation, preserving the given id."""

SCHEMA = {
    "type": "object",
    "properties": {"results": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "tech_relevant": {"type": "boolean"},
            "is_license": {"type": "boolean"},
            "license_product": {"type": "string"},
            "function_category": {"type": "string"},
            "rationale": {"type": "string"},
        },
        "required": ["id", "tech_relevant", "is_license", "function_category", "rationale"],
    }}},
    "required": ["results"],
}

# USD per million tokens (input, output): classify_digital_contracts.PRICES' row.
PRICE = (0.25, 1.50)


def classify_batch(rows, model: str = MODEL, client=None) -> tuple:
    """Blocking: one Gemini call for up to ~20 solicitations. Returns (results,
    (input tokens, output tokens)). Builds its own client unless given one: these
    run in worker threads, and a shared genai client is not safe across them."""
    from google import genai
    from google.genai import types
    if client is None:
        key = os.environ.get("GEMINI_API_KEY")
        if not key:
            raise RuntimeError("GEMINI_API_KEY not set")
        client = genai.Client(api_key=key)
    payload = [{"id": r["epin"], **facts(r)} for r in rows]
    resp = client.models.generate_content(
        model=model, contents="Classify these solicitations:\n" + json.dumps(payload),
        config=types.GenerateContentConfig(system_instruction=INSTRUCTION,
                                           response_mime_type="application/json",
                                           response_schema=SCHEMA, temperature=0))
    u = getattr(resp, "usage_metadata", None)
    tokens = ((getattr(u, "prompt_token_count", 0) or 0),
              (getattr(u, "candidates_token_count", 0) or 0) + (getattr(u, "thoughts_token_count", 0) or 0))
    results = json.loads(resp.text or "{}").get("results", [])
    wanted = {r["epin"] for r in rows}
    # ⚠ Only ids it was asked about: a model that invents or mangles an id must
    # not write a row for a solicitation nobody showed it.
    return [x for x in results if x.get("id") in wanted], tokens


UPSERT = """
INSERT INTO solicitation_enrichment
    (epin, fact_hash, tech_relevant, is_license, license_product, function_category,
     rationale, model, classified_at)
VALUES ($1,$2,$3,$4,$5,$6,$7,$8, now())
ON CONFLICT (epin) DO UPDATE SET
    fact_hash = EXCLUDED.fact_hash, tech_relevant = EXCLUDED.tech_relevant,
    is_license = EXCLUDED.is_license, license_product = EXCLUDED.license_product,
    function_category = EXCLUDED.function_category, rationale = EXCLUDED.rationale,
    model = EXCLUDED.model, classified_at = now()
WHERE solicitation_enrichment.curated = false
"""


def upsert_args(result: dict, hashes: dict, model: str = MODEL) -> list:
    return [result["id"], hashes[result["id"]], bool(result.get("tech_relevant")),
            bool(result.get("is_license")), (result.get("license_product") or "")[:300],
            (result.get("function_category") or "")[:120], (result.get("rationale") or "")[:1000], model]


# Which upcoming solicitations need classifying: never classified, or their facts
# changed since (and not curated). The notice is the City Record's richest
# description for the EPIN (attach_notice below adds it before hashing).
async def attach_notice(conn, rows) -> list:
    """Each row as a dict with `notice`: the longest City Record description for
    its EPIN (indexed ANY lookup, as classify_digital_contracts.attach_notices)."""
    out = [dict(r) for r in rows]
    epins = sorted({r["epin"].strip() for r in out if r.get("epin")})
    best = {}
    for i in range(0, len(epins), 1000):
        for n in await conn.fetch(
                """SELECT trim("PIN") AS pin, "AdditionalDescription1" AS descr
                     FROM crol WHERE trim("PIN") = ANY($1::text[])""", epins[i:i + 1000]):
            if len(n["descr"] or "") > len(best.get(n["pin"]) or ""):
                best[n["pin"]] = n["descr"]
    for r in out:
        r["notice"] = (best.get((r.get("epin") or "").strip()) or "")[:2000]
    return out


async def needing_classification(conn, today, limit=None) -> list:
    rows = await attach_notice(conn, await conn.fetch(UPCOMING_SQL + " ORDER BY u.epin", today))
    # ⚠ The table may not exist yet (a dry run creates nothing): then nothing is classified.
    exists = await conn.fetchval("SELECT to_regclass('public.solicitation_enrichment') IS NOT NULL")
    have = {r["epin"]: (r["fact_hash"], r["curated"]) for r in await conn.fetch(
        "SELECT epin, fact_hash, curated FROM solicitation_enrichment")} if exists else {}
    todo = [r for r in rows if not have.get(r["epin"], ("", False))[1]
            and have.get(r["epin"], ("", False))[0] != fact_hash(r)]
    return todo[:limit] if limit else todo


async def classify_hook(conn) -> None:
    """Post-ingest hook on `solicitations`: classify what is new or changed among
    the upcoming ones, at most HOOK_LIMIT per run. ⚠ Runs inside the api process,
    so the blocking Gemini call goes to a worker thread; a failure is logged by
    run_post_ingest_hooks and changes nothing."""
    import asyncio
    import datetime
    if not os.environ.get("GEMINI_API_KEY"):
        print("[solicitations] no GEMINI_API_KEY: not classified")
        return
    await conn.execute(DDL)
    todo = await needing_classification(conn, datetime.date.today(), HOOK_LIMIT)
    written = 0
    for i in range(0, len(todo), 20):
        batch = todo[i:i + 20]
        results, _ = await asyncio.to_thread(classify_batch, batch)
        hashes = {r["epin"]: fact_hash(r) for r in batch}
        for res in results:
            await conn.execute(UPSERT, *upsert_args(res, hashes))
            written += 1
    print(f"[solicitations] classified {written} of {len(todo)} upcoming solicitation(s) needing it")
