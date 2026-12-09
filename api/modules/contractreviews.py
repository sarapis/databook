"""A person's review of one Renewal Review contract (docs/RENEWAL-REVIEW-RESEARCH-PLAN.md
§4.4, PR 3): recommendation, two 1-5 scores, the alternatives they name, confidence,
their reasons, and the evidence (saved Ask answers, PR 2) it rests on.

Pure: the vocabulary, the table and the checks. routers/contract_review.py does the
I/O; the `contract-reviews` moderation queue (reviewqueue.ContractReviewQueue)
decides untrusted reviews.

Owner decisions (2026-10-07): the recommendation set below (1); a reviewer may
PUBLISH their own review (2), otherwise it counts only in the totals; nobody sees
another person's review of a contract until they have submitted their own (3);
every approved volunteer may review, an untrusted one through moderation (8).

⚠ Its own table, not annotation_submission: that table's `kind` CHECK would have to
be widened on prod before the api rebuild (the #607 order), and a review is a
record of its own (scores, evidence, publish), not a field correction.
⚠ A review needs at least one piece of the person's OWN evidence for the contract:
a score with nothing behind it is an opinion, which the build-vs-buy opinion
already collects.
"""
from __future__ import annotations

import re

QUEUE = "contract-reviews"
MIN_RATERS = 3            # annotate.MIN_RATERS: totals stay private below this
MAX_REASON = 2000
MAX_NAME = 200

RECOMMENDATIONS = {
    "renew": "Renew as is",
    "renew-with-changes": "Renew with changes",
    "rebid": "Rebid competitively",
    "replace": "Replace",
    "not-enough-information": "Not enough information",
}
CONFIDENCE = {"low": "Low", "medium": "Medium", "high": "High"}
SCORE_LABELS = {"value_for_money": ("Poor", "Excellent"), "oss_opportunity": ("None", "Strong")}
STATUSES = ("pending", "accepted", "rejected", "dismissed", "superseded", "voided")

DDL = """
CREATE TABLE IF NOT EXISTS contract_review (
    id               bigserial PRIMARY KEY,
    person_id        bigint NOT NULL,
    contract_id      text NOT NULL,
    content_sha256   text NOT NULL,
    recommendation   text NOT NULL,
    value_for_money  smallint NOT NULL CHECK (value_for_money BETWEEN 1 AND 5),
    oss_opportunity  smallint NOT NULL CHECK (oss_opportunity BETWEEN 1 AND 5),
    oss_alternative  text,
    oss_link         text,
    proprietary_alt  text,
    confidence       text NOT NULL,
    rationale        text NOT NULL,
    evidence_ids     bigint[] NOT NULL,
    publish          boolean NOT NULL DEFAULT false,
    via              text NOT NULL DEFAULT 'page',
    status           text NOT NULL DEFAULT 'pending' CHECK (status IN
                       ('pending', 'accepted', 'rejected', 'dismissed', 'superseded', 'voided')),
    created_at       timestamptz NOT NULL DEFAULT now(),
    decided_at       timestamptz,
    decided_by       text
);
CREATE INDEX IF NOT EXISTS idx_contract_review_contract
    ON contract_review (contract_id, status);
CREATE INDEX IF NOT EXISTS idx_contract_review_person
    ON contract_review (person_id, contract_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_contract_review_pending
    ON contract_review (created_at) WHERE status = 'pending'
"""


# ONE LIVE REVIEW PER PERSON PER CONTRACT (review 2026-11-14 L24). A new review
# supersedes the person's pending/accepted one in the same statement, but two submits at
# once, or a moderator re-deciding an older REJECTED review as accepted after the person
# submitted a newer one, left two live reviews, and both counted. A partial unique index
# makes that impossible; it is created only when no person already holds two (a CREATE
# would fail on them), and `ensure_one_live` names those for a person to settle instead
# of picking a winner silently.
ONE_LIVE_INDEX = "ux_contract_review_one_live"
LIVE = ("pending", "accepted")
ONE_LIVE_DDL = (f"CREATE UNIQUE INDEX IF NOT EXISTS {ONE_LIVE_INDEX} "
                "ON contract_review (person_id, contract_id) WHERE status IN ('pending', 'accepted')")
DUPLICATES_SQL = """
    SELECT person_id, contract_id, array_agg(id ORDER BY created_at, id) AS ids
      FROM contract_review WHERE status IN ('pending', 'accepted')
     GROUP BY person_id, contract_id HAVING count(*) > 1 ORDER BY person_id, contract_id"""


async def ensure_one_live(fetch, execute) -> list:
    """Create the one-live-review index unless people already hold two live reviews of
    a contract. `fetch(sql)` returns rows, `execute(sql)` runs a statement (asyncpg or
    PostgresModelAsync). Returns the duplicates found ([] once the index exists): each
    {person_id, contract_id, ids oldest first}. The caller logs them as an ERROR: they
    need a person to supersede the older review, and until then the index is absent."""
    have = await fetch(f"SELECT 1 FROM pg_indexes WHERE indexname = '{ONE_LIVE_INDEX}'")
    if have:
        return []
    dupes = [dict(r) for r in await fetch(DUPLICATES_SQL)]
    if not dupes:
        await execute(ONE_LIVE_DDL)
    return dupes


class Invalid(ValueError):
    """Shown to the reviewer: says what to fix."""


def _text(v, limit: int) -> str:
    v = re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]", "", str(v or "")).strip()
    return v[:limit]


def _link(v) -> str | None:
    v = _text(v, 500)
    if not v:
        return None
    if not re.fullmatch(r"https://[^\s<>\"']+", v):
        raise Invalid("the open-source link must be an https:// address")
    return v


def validate(payload: dict, own_evidence_ids: set[int]) -> dict:
    """The review as stored, or Invalid. `own_evidence_ids` are the person's current
    evidence for THIS contract; anything else named as evidence is refused."""
    rec = payload.get("recommendation")
    if rec not in RECOMMENDATIONS:
        raise Invalid("choose a recommendation")
    scores = {}
    for k in SCORE_LABELS:
        try:
            n = int(payload.get(k))
        except (TypeError, ValueError):
            raise Invalid(f"give {k.replace('_', ' ')} a score from 1 to 5")
        if not 1 <= n <= 5:
            raise Invalid(f"give {k.replace('_', ' ')} a score from 1 to 5")
        scores[k] = n
    conf = payload.get("confidence")
    if conf not in CONFIDENCE:
        raise Invalid("say how confident you are")
    rationale = _text(payload.get("rationale"), MAX_REASON)
    if len(rationale) < 20:
        raise Invalid("say why, in a sentence or two")
    try:
        evidence = sorted({int(x) for x in payload.get("evidence_ids") or []})
    except (TypeError, ValueError):
        raise Invalid("evidence must be your saved answers")
    if not evidence:
        raise Invalid("attach at least one answer you saved as evidence")
    if not set(evidence) <= set(own_evidence_ids):
        raise Invalid("evidence must be answers you saved for this contract")
    return {
        "recommendation": rec,
        **scores,
        "oss_alternative": _text(payload.get("oss_alternative"), MAX_NAME) or None,
        "oss_link": _link(payload.get("oss_link")),
        "proprietary_alt": _text(payload.get("proprietary_alt"), MAX_NAME) or None,
        "confidence": conf,
        "rationale": rationale,
        "evidence_ids": evidence,
        "publish": bool(payload.get("publish")),
    }


def summarize(reviews: list[dict]) -> dict | None:
    """Totals over ACCEPTED reviews, or None below MIN_RATERS (people, not rows):
    a distribution, never a verdict (Typed Standards spec §5.1)."""
    accepted = [r for r in reviews if r.get("status") == "accepted"]
    if len({r["person_id"] for r in accepted}) < MIN_RATERS:
        return None

    def median(xs):
        xs = sorted(xs)
        n = len(xs)
        return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2

    return {
        "reviews": len(accepted),
        "recommendations": {k: sum(1 for r in accepted if r["recommendation"] == k) for k in RECOMMENDATIONS},
        "value_for_money": {"median": median([r["value_for_money"] for r in accepted]),
                            "counts": [sum(1 for r in accepted if r["value_for_money"] == n) for n in range(1, 6)]},
        "oss_opportunity": {"median": median([r["oss_opportunity"] for r in accepted]),
                            "counts": [sum(1 for r in accepted if r["oss_opportunity"] == n) for n in range(1, 6)]},
    }
