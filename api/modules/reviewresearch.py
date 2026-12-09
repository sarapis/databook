"""Research on one Renewal Review contract: evidence a person saves, feedback on a
question, and AI-suggested questions (docs/RENEWAL-REVIEW-RESEARCH-PLAN.md, PR 2).

Pure: the tables, the prompt and the check on what the model returns. The router
(routers/contract_review.py) does the I/O.

- `review_evidence`: an Ask Databook answer a person saved as evidence for one
  question of one contract. The question's TEXT is kept with it, so evidence still
  reads right after the contract's facts change and its questions are regenerated.
  ⚠ Evidence survives "forget my Ask history" (owner, 2026-10-07, decision 6):
  routers/ask.py forget_person skips the answers saved here, unless the whole
  account is being deleted.
- `review_question_feedback`: "Not useful", from a person, about a question (and
  the answer that showed it), so the question templates can be improved.
- `review_question_ai`: 2-3 questions the model suggests for a contract, made
  ONCE per version of its facts (owner, decision 5: on first open). The key is the
  SHA-256 of the row's bytes as the typed-sign job signs them
  (typedrecords.snapshot_bytes), so a contract whose facts have not changed is
  never sent to the model again, signed or not.
"""
from __future__ import annotations

import json
import re

MODEL = "gemini-3.5-flash-lite"   # the measured flash-lite family (build_program_name_candidates.py)
PROMPT_VERSION = 1
MAX_AI_QUESTIONS = 3
GROUPS = ("value", "renewal", "alternatives")

DDL = """
CREATE TABLE IF NOT EXISTS review_evidence (
    id               bigserial PRIMARY KEY,
    person_id        bigint NOT NULL,
    contract_id      text NOT NULL,
    question_id      text NOT NULL,
    question_text    text NOT NULL,
    answer_record_id bigint NOT NULL,
    saved_at         timestamptz NOT NULL DEFAULT now(),
    removed_at       timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_review_evidence_current
    ON review_evidence (person_id, contract_id, answer_record_id) WHERE removed_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_review_evidence_answer
    ON review_evidence (answer_record_id) WHERE removed_at IS NULL;
CREATE TABLE IF NOT EXISTS review_question_feedback (
    id               bigserial PRIMARY KEY,
    person_id        bigint NOT NULL,
    contract_id      text NOT NULL,
    question_id      text NOT NULL,
    answer_record_id bigint,
    useful           boolean NOT NULL,
    created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS review_question_ai (
    contract_id    text NOT NULL,
    content_sha256 text NOT NULL,
    questions      jsonb NOT NULL,
    model          text NOT NULL,
    prompt_version int NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (contract_id, content_sha256)
)
"""

INSTRUCTION = """You help a member of the public review a New York City technology contract that is \
ending or up for renewal. They must decide three things: whether it should be renewed, whether it \
is good value for money, and whether an open-source or better alternative exists.

You are given the contract's facts as Databook publishes them, and the questions the reviewer \
already has. Suggest up to three FURTHER questions worth researching for THIS contract.

Rules:
- Each question must be answerable from New York City public records (contracts and their \
amendments, Checkbook payments, City Record notices, solicitations, vendor records) or from a \
catalogue of government open-source software.
- Do not repeat or rephrase a question the reviewer already has.
- State no figures: no dollar amounts, percentages or counts. The reviewer will look those up.
- One sentence each, ending with a question mark, under 200 characters, plain words.
- Put each in one group: value (value for money), renewal (whether and how to renew), or \
alternatives (open-source or other options).
- Only a master agreement has a registered amount (its amount_kind says so), and you call it that, \
never a ceiling. Any other contract's figure is committed money: never call it a limit."""

SCHEMA = {
    "type": "object",
    "properties": {
        "questions": {
            "type": "array",
            "maxItems": MAX_AI_QUESTIONS,
            "items": {
                "type": "object",
                "properties": {
                    "group": {"type": "string", "enum": list(GROUPS)},
                    "text": {"type": "string"},
                },
                "required": ["group", "text"],
            },
        }
    },
    "required": ["questions"],
}

# The facts the model sees: what the page shows, nothing internal.
_FACT_FIELDS = ("contract_title", "agency", "vendor_name", "procurement_method", "start_date",
                "end_date", "award_amount", "current_amount", "amount_kind", "spent",
                "function_category", "license_product", "license_purpose", "purchase_class",
                "build_vs_buy", "ai_rationale")


def facts(row: dict) -> dict:
    out = {k: row.get(k) for k in _FACT_FIELDS if row.get(k) not in (None, "")}
    if out.get("amount_kind") == "ceiling":
        out["amount_kind"] = "registered amount (master agreement)"
    out["flags"] = [{"label": f.get("label"), "reason": f.get("reason")} for f in (row.get("flags") or [])]
    succ = row.get("successor") or None
    out["successor"] = succ.get("contract_id") if succ else None
    return out


def prompt(row: dict, existing: list[str]) -> str:
    return ("Contract facts:\n" + json.dumps(facts(row), ensure_ascii=False, indent=1)
            + "\n\nQuestions the reviewer already has:\n"
            + "\n".join(f"- {q}" for q in existing))


_FIGURE = re.compile(r"[$%]|\bceiling\b", re.I)
_URL = re.compile(r"https?://|www\.", re.I)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


_LIMIT = re.compile(r"\b(?:(?:authori[sz]ed\s+)?limit|registered\s+amount)\b", re.I)


def clean(raw, existing: list[str], master: bool = False) -> list[dict]:
    """The model's suggestions that pass every rule, as page questions. A question
    that states a figure, carries a link, repeats one the reviewer has, is not a
    one-sentence question, or speaks of a limit on a contract that is not a master
    agreement (measured 2026-10-07: the model did) is dropped, not repaired."""
    try:
        items = raw.get("questions") if isinstance(raw, dict) else json.loads(raw).get("questions")
    except (AttributeError, TypeError, ValueError):
        return []
    seen = {_norm(q) for q in existing}
    out = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        text = re.sub(r"\s+", " ", str(item.get("text") or "")).strip()
        group = item.get("group")
        if (group not in GROUPS or not 15 <= len(text) <= 220 or not text.endswith("?")
                or _FIGURE.search(text) or _URL.search(text) or _norm(text) in seen
                or (not master and _LIMIT.search(text))):
            continue
        seen.add(_norm(text))
        out.append({"id": f"ai-{len(out) + 1}", "group": group, "text": text, "source": "ai",
                    "label": "", "why": "Suggested by AI from this contract's facts."})
        if len(out) == MAX_AI_QUESTIONS:
            break
    return out
