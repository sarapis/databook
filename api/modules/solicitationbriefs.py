"""The brief on one upcoming solicitation (owner, 2026-10-08; docs/UPCOMING-SOLICITATIONS-PLAN.md
PR 2). Made and researched in the Workspace (routers/solicitation_briefs.py, behind a
person); the DRAFT is public since the owner's ruling 1 of 2026-10-20 (docs/OPPORTUNITIES-PLAN.md),
marked AI on the Opportunities entry page (/oce/opportunities/upcoming/{epin}).

A brief is two layers, kept apart on the page:

1. FACTS, deterministic and each linked: the solicitation's own PASSPort row and
   classification, its City Record notices (by EPIN, the exact link), POSSIBLE
   current contracts, and the licence family its product belongs to.
2. An AI DRAFT (flash-lite, the classifiers' measured model): what is being bought in
   plain words, what to check, questions worth asking. Made once per version of the
   facts it was given (input hash) and cached; marked AI on the page. Every figure in
   it must be in the facts: the grounding check (modules/grounding, the chat's own)
   removes any sentence carrying one that is not.

⚠⚠ "POSSIBLE current contract", never "the incumbent". Nothing in PASSPort links a
new solicitation to the contract it replaces; the match is the same agency AND either
the classifier's licence product or a distinctive word of the solicitation's name in
the contract's title, and each candidate says which it matched on.
"""
import hashlib
import json
import os
import re

MODEL = "gemini-3.1-flash-lite"
PROMPT_VERSION = "2026-10-08.1"
MAX_CANDIDATES = 5

DDL = """
CREATE TABLE IF NOT EXISTS solicitation_brief (
    epin            text NOT NULL,
    input_sha256    text NOT NULL,        -- the facts the draft was made from
    draft           jsonb NOT NULL,
    removed         jsonb NOT NULL DEFAULT '[]'::jsonb,   -- sentences the grounding check took out
    model           text NOT NULL,
    prompt_version  text NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (epin, input_sha256)
)
"""

# Research (PR 3a): a volunteer researches a draft's checks and questions with Ask and
# saves answers as EVIDENCE for one of them. Its own table: review_evidence belongs to
# contract reviews (and their signing). Like it, evidence survives "Delete my Ask
# history" (routers/ask.forget_person keeps the answers both tables reference).
EVIDENCE_DDL = """
CREATE TABLE IF NOT EXISTS solicitation_evidence (
    id                bigserial PRIMARY KEY,
    person_id         bigint NOT NULL,
    epin              text NOT NULL,
    question_id       text NOT NULL,
    question_text     text NOT NULL,
    answer_record_id  bigint NOT NULL,
    saved_at          timestamptz NOT NULL DEFAULT now(),
    removed_at        timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_solicitation_evidence
    ON solicitation_evidence (person_id, epin, question_id, answer_record_id) WHERE removed_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_solicitation_evidence_person ON solicitation_evidence (person_id, epin)
"""


def question_id(text: str) -> str:
    """A stable id for one of a draft's checks or questions: its text's hash, so a
    redrafted brief keeps an unchanged question's evidence."""
    return "s-" + hashlib.sha256((text or "").strip().lower().encode()).hexdigest()[:12]


def questions(draft: dict) -> list:
    """The draft's checks and questions as researchable items, in page order."""
    out = []
    for kind, key in (("check", "checks"), ("question", "questions")):
        for t in (draft or {}).get(key) or []:
            out.append({"id": question_id(t), "kind": kind, "text": t})
    return out


# Words that say nothing about WHAT is bought: a title sharing only these with a
# contract is no evidence it is the same purchase.
STOP = frozenset("""
the and for with from into under year years yearly annual services service support maintenance
renewal renew contract contracts agreement purchase purchasing procurement license licenses licence
licences licensing software system systems solution solutions services equipment program programs
project projects request information proposal proposals bid bids city york department office agency
agencies citywide various related other professional standard goods blanket order orders new upgrade
upgrades replacement implementation management operations provide providing provision term option
inc llc corp all any per non use via its our new one two five six ten day nyc dept svc svcs
""".split())

EPIN_PREFIX = re.compile(r"^\s*[0-9A-Z]{8,12}\s*[-:]\s*", re.I)


def name_tokens(name: str) -> list:
    """Distinctive words of a solicitation's name, EPIN prefix and filler removed."""
    text = EPIN_PREFIX.sub("", name or "").lower()
    # ⚠ 3 letters, not 4: SAP, IBM and ESRI are product names, the strongest words here.
    words = re.findall(r"[a-z][a-z0-9+]{2,}", text)
    out = []
    for w in words:
        if w not in STOP and w not in out:
            out.append(w)
    return out[:8]


def candidates_sql(current_sql: str, value_sql: str) -> str:
    """Contracts at the solicitation's agency whose title carries one of its words
    ($2: a POSIX regex of word-bounded tokens) or whose classified licence product
    matches its own ($3, '' when none). One row per contract (contractgrain)."""
    return f"""
        SELECT c.contract_id, c.contract_title, c.vendor_name, c.agency, c.start_date, c.end_date,
               c.status, {value_sql} AS value, e.license_product
          FROM ({current_sql}) c
          LEFT JOIN digital_contract_enrichment e ON e.contract_id = c.contract_id
         WHERE c.contract_id IS NOT NULL
           AND (($2 <> '' AND c.contract_title ~* $2)
                OR ($3 <> '' AND e.license_product ILIKE '%' || $3 || '%'))
         LIMIT 200"""


def rank_candidates(rows, tokens, product) -> list:
    """Each candidate with what it matched on, best first: the licence product, then
    the number of distinctive words shared, then the latest end."""
    out = []
    for r in rows:
        title = (r.get("contract_title") or "").lower()
        hit = [t for t in tokens if re.search(rf"\b{re.escape(t)}\b", title)]
        by_product = bool(product) and product.lower() in (r.get("license_product") or "").lower()
        if not hit and not by_product:
            continue
        matched = (["licence product " + product] if by_product else []) + [f'"{t}"' for t in hit]
        out.append({**{k: r.get(k) for k in ("contract_id", "contract_title", "vendor_name", "agency",
                                              "start_date", "end_date", "status")},
                    "value": float(r["value"]) if r.get("value") is not None else None,
                    "matched_on": matched, "_score": (by_product, len(hit), _ymd(r.get("end_date")))})
    out.sort(key=lambda c: c["_score"], reverse=True)
    # ⚠ A weak echo is not a candidate: when the best shares several words, one that
    # shares a single word and not the product is dropped (measured 2026-10-08: SAP
    # Secure Enterprise also matched three "Puppet Enterprise" renewals on "enterprise").
    best = max((c["_score"][1] for c in out), default=0)
    out = [c for c in out if c["_score"][0] or c["_score"][1] >= max(1, best - 1)]
    for c in out:
        c.pop("_score")
    return out[:MAX_CANDIDATES]


def _ymd(mmddyyyy):
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})", mmddyyyy or "")
    return (int(m.group(3)), int(m.group(1)), int(m.group(2))) if m else (0, 0, 0)


def facts_text(row: dict, ctx: dict) -> str:
    """The facts as the model reads them, and as the grounding check checks its
    figures against. Money in whole dollars, as the pages print it."""
    lines = [f"Solicitation {row.get('epin')}: {row.get('name')}",
             f"Agency: {row.get('agency')}", f"PASSPort status: {row.get('status')}",
             f"Released: {row.get('release_date') or 'unknown'}", f"Due: {row.get('due_date') or 'unknown'}",
             f"Commodity: {row.get('commodity') or ''}", f"Industry: {row.get('industry') or ''}",
             f"Procurement method: {row.get('method') or ''}"]
    if row.get("function_category"):
        lines.append(f"AI category: {row['function_category']}"
                     + (f"; software licence: {row['license_product']}" if row.get("license_product") else ""))
    for n in ctx.get("notices") or []:
        lines.append(f"City Record notice {n.get('date')}: {n.get('type')}: {n.get('title')}")
    for c in ctx.get("contracts") or []:
        v = f"${c['value']:,.0f}" if c.get("value") is not None else "value unknown"
        lines.append(f"Possible current contract {c['contract_id']} ({', '.join(c['matched_on'])}): "
                     f"{c.get('contract_title')}; vendor {c.get('vendor_name')}; "
                     f"{c.get('start_date')} to {c.get('end_date')}; {v}; {c.get('status')}")
    fam = ctx.get("family")
    if fam:
        lines.append(f"Licence family: {fam['family']} ({fam['contracts']} City contracts carry it)")
    return "\n".join(lines)


def input_hash(row: dict, ctx: dict) -> str:
    return hashlib.sha256((PROMPT_VERSION + "\n" + facts_text(row, ctx)).encode()).hexdigest()


INSTRUCTION = """You prepare a short research brief about ONE upcoming New York City solicitation, for volunteers who research how the City buys technology.

Use ONLY the facts given. "Possible current contract" lines are guesses by matching words, not confirmed: say "possibly" when you mention one. Never state a dollar amount, count, percentage or date that is not in the facts. Plain words, no jargon.

Return:
- summary: 2-3 sentences: what the City appears to be buying and why it may matter.
- checks: 3-5 short things a researcher should verify (e.g. whether a possible current contract is really the one being replaced, what it cost, whether an open-source alternative exists).
- questions: 2-3 questions worth asking the agency or researching."""

SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "checks": {"type": "array", "items": {"type": "string"}},
        "questions": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "checks", "questions"],
}


async def draft(row: dict, ctx: dict, ground, client=None, model: str = MODEL) -> dict:
    """One model call (the async client: never a thread in the api), then the grounding
    check on every sentence. Returns
    {"summary", "checks", "questions", "removed"}. Raises on any failure: the caller
    shows the facts without a draft and caches nothing."""
    from google import genai
    from google.genai import types
    if client is None:
        key = os.environ.get("GEMINI_API_KEY")
        if not key:
            raise RuntimeError("GEMINI_API_KEY not set")
        client = genai.Client(api_key=key)
    facts = facts_text(row, ctx)
    resp = await client.aio.models.generate_content(
        model=model, contents="Facts:\n" + facts,
        config=types.GenerateContentConfig(system_instruction=INSTRUCTION, response_mime_type="application/json",
                                           response_schema=SCHEMA, temperature=0.2, max_output_tokens=1200))
    raw = json.loads(resp.text or "{}")
    removed = []

    def keep(text):
        g = ground(str(text or "").strip(), [facts])
        removed.extend(s for s, _ in g.removed)
        return g.answer.strip()

    out = {"summary": keep(raw.get("summary")),
           "checks": [t for t in (keep(c) for c in (raw.get("checks") or [])[:5]) if t],
           "questions": [t for t in (keep(q) for q in (raw.get("questions") or [])[:3]) if t]}
    if not (out["summary"] or out["checks"] or out["questions"]):
        raise ValueError("the draft was empty after the grounding check")
    out["removed"] = removed
    return out
