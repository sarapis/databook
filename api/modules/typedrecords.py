"""Typed Standards records: what Databook signs, in what shape, and where it keeps them.

docs/TYPED-STANDARDS.md. Typed Standards (typedstandards.org, Nathan Storey) signs a
record so anyone can check, offline, that Databook published exactly these bytes and
that they have not changed since. Signing runs ONLY in the `typed-sign` job container
(api/Dockerfile.typed: Node + the `typedstandards` wrapper); this module is pure and
holds no key, so the api and the tests can import it.

Three kinds of record (owner, 2026-10-07, "steps 1 and 2"):

- `contract-snapshot`: one Renewal Review Queue row exactly as /oce/digital-reform/all
  served it, signed as `content/analysis/v1` with the row's bytes inline. PUBLIC since
  plan PR 6 (owner, 2026-10-07): served under /typed/ so a review's Verify link works
  for anyone. Re-signed only when the row's bytes change; every version stays served.
- `opinion`: one person's build-vs-buy opinion (annotate.FIELDS["build_vs_buy"]) as an
  attestation on that contract's latest snapshot: agree -> `corroborates`, disagree ->
  `contradicts`; `unsure` asserts neither and is not signed. SEALED: single opinions are
  never public (annotate.MIN_RATERS, VOLUNTEER-ANNOTATION-PLAN §5.3), and CLI 0.2.0's
  `view` and host-core both refuse a claim-to-claim node anyway.
- `withdrawal`: an `attestation/withdraws/v1` on a signed opinion whose submission was
  voided or superseded. The opinion stays verifiable; the withdrawal says it no longer
  stands.
- `retrieval` and `notebook`: a pinned input and a notebook run over it, PUBLIC, built
  into the static host under https://databook.nyc/typed/ by host-core.

⚠ The person is never named in a signed record. Databook's key signs on their behalf
(Typed Standards has no per-user keys yet) and the record carries `rater_label`, an
HMAC of their id that only the holder of the signing seed can recompute.

⚠ `signed` is stored as TEXT, the exact JSON the CLI printed. A jsonb column would
re-serialise numbers and key order; verification canonicalises, but the stored copy
should be the bytes we were given, not our reading of them.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re

EXTENSION_KEY = "nyc.databook"
PRODUCER = "scripted-recomputation/databook"
SIGNER = {"bindingTier": "pseudonymous", "displayName": "Databook (databook.nyc)"}
HOST_ORIGIN = "https://databook.nyc/typed"
# The public api: what a signed record names as its source, so anyone can refetch it.
# The job itself reads the same path inside the network (DATABOOK_API_URL).
API_ORIGIN = "https://api.databook.nyc"
QUEUE_PATH = "/oce/digital-reform/all"
# The queue endpoint caps a page at 1,000 rows (routers/oce.py, expiring_limit).
QUEUE_PAGE = 1000

# A field that changes every day without the contract changing would re-sign all
# 1,235 rows nightly. days_to_expiry is today's arithmetic over end_date, which IS
# signed, so dropping it loses nothing.
VOLATILE_FIELDS = ("days_to_expiry",)

OPINION_TYPES = {
    "agree": "attestation/corroborates/v1",
    "disagree": "attestation/contradicts/v1",
}
OPINION_SCOPE = "build-vs-buy call"

# PR 4 of docs/RENEWAL-REVIEW-RESEARCH-PLAN.md adds the last three: an answer saved
# as evidence, a review, and a contract's AI-suggested questions, all sealed.
KINDS = ("contract-snapshot", "opinion", "withdrawal", "retrieval", "notebook",
         "evidence", "review", "ai-questions",
         # PR 5: a contract's public community summary, and the attestation that a
         # newer summary supersedes it (carried in the older one's public bundle).
         "summary", "supersession")
_KIND_LIST = ", ".join(f"'{k}'" for k in KINDS)

# ⚠ The kind CHECK is re-declared on every --apply (DROP + ADD, the job is this
# table's only writer and owns it): a table created before a kind was added would
# otherwise refuse the new kind forever, since CREATE ... IF NOT EXISTS changes nothing.
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS typed_record (
    envelope_hash  text PRIMARY KEY,
    kind           text NOT NULL CHECK (kind IN ({_KIND_LIST})),
    subject        text NOT NULL,
    target_hash    text,
    submission_id  bigint,
    content_sha256 text,
    visibility     text NOT NULL CHECK (visibility IN ('sealed', 'public')),
    signer         text NOT NULL,
    signed         text NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_typed_record_subject
    ON typed_record (kind, subject, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_typed_record_opinion
    ON typed_record (submission_id) WHERE kind = 'opinion';
CREATE UNIQUE INDEX IF NOT EXISTS uq_typed_record_withdrawal
    ON typed_record (target_hash) WHERE kind = 'withdrawal';
ALTER TABLE typed_record DROP CONSTRAINT IF EXISTS typed_record_kind_check;
ALTER TABLE typed_record ADD CONSTRAINT typed_record_kind_check CHECK (kind IN ({_KIND_LIST}));
CREATE UNIQUE INDEX IF NOT EXISTS uq_typed_record_once
    ON typed_record (kind, subject) WHERE kind IN ('evidence', 'review', 'ai-questions')
"""


def snapshot_bytes(row: dict) -> bytes:
    """One queue row as the bytes we sign: sorted keys, no whitespace, UTF-8, the
    volatile fields left out. The same row always gives the same bytes, which is what
    lets the job skip a contract whose snapshot has not changed."""
    kept = {k: v for k, v in row.items() if k not in VOLATILE_FIELDS}
    return json.dumps(kept, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def queue_url(page: int, origin: str = API_ORIGIN) -> str:
    return (f"{origin}{QUEUE_PATH}?expiring_page={page}&expiring_limit={QUEUE_PAGE}"
            "&contract_limit=0&vendor_limit=0")


def _envelope(prompt: str, role: str, extension: dict, **extra) -> dict:
    value = {
        "type": "content/analysis/v1",
        "producerProfile": f"{PRODUCER}-{role}",
        "captureMethod": "script-run",
        "prompt": prompt,
        "promptVisibility": "full_text",
        "queries": [],
        "dataSources": [],
        "cost": {"model": "none"},
        "skillMetadata": {},
        "trace": {},
        "signer": dict(SIGNER),
        "extensions": {EXTENSION_KEY: {"role": role, **extension}},
    }
    value.update(extra)
    return value


def snapshot_input(contract_id: str, page_url: str, fetched_at: str) -> dict:
    """The `sign` input for one contract snapshot; the row's bytes are the output,
    passed to the CLI as a file (`output_file`)."""
    return _envelope(
        prompt=("One row of the Databook Renewal Review Queue, exactly as the endpoint "
                "below served it, minus days_to_expiry (today's arithmetic over end_date)."),
        role="contract-snapshot",
        extension={"contractId": contract_id, "source": page_url, "fetchedAt": fetched_at,
                   "dropped": list(VOLATILE_FIELDS)},
    )


def rater_label(person_id: int, seed_b64: str) -> str:
    """A stable pseudonym for one person: HMAC-SHA256 of their id under a key derived
    from the signing seed. Unlinkable to the person without the seed."""
    key = hashlib.sha256(b"databook-rater-label\x00" + seed_b64.encode()).digest()
    return "databook-rater-" + hmac.new(key, str(int(person_id)).encode(),
                                        hashlib.sha256).hexdigest()[:16]


def opinion_input(opinion: str, snapshot_hash: str, label: str, body: str | None,
                  signer_identifier: str) -> dict | None:
    """The `attest` input for one build-vs-buy opinion, or None for `unsure` (it
    neither corroborates nor contradicts, so there is nothing to attest)."""
    kind = OPINION_TYPES.get(opinion)
    if kind is None:
        return None
    reasoning = {"opinion": opinion, "rater": label}
    if body:
        reasoning["reason"] = body
    return {
        "type": kind,
        "targetNodeId": snapshot_hash,
        "scope": OPINION_SCOPE,
        "reasoning": reasoning,
        # The record's own key: the CLI refuses a seed that is not the target's signer
        # for a publisher-only node, and naming it keeps every node under one signer.
        "signer": {**SIGNER, "identifier": signer_identifier},
    }


def withdrawal_input(target_hash: str, reason: str, signer_identifier: str) -> dict:
    return {"targetNodeId": target_hash, "reason": reason,
            "signer": {**SIGNER, "identifier": signer_identifier}}


def retrieval_input(name: str, pin_entry: dict, title: str) -> dict:
    """A pinned input file: `pin()`'s entry is the query, the bytes are the output."""
    return _envelope(
        prompt=(f"An input to a Databook notebook, fetched once from the public api and "
                f"pinned by its SHA-256: {title}."),
        role="retrieval",
        extension={"title": title},
        queries=[pin_entry],
    )


def notebook_input(name: str, prompt: str, retrieval_hashes: list[str],
                   notebook_sha256: str, title: str) -> dict:
    """An executed notebook, signed whole (raw bytes of the .ipynb, outputs included),
    pointing at the retrieval records it read, in order (input-1.json, input-2.json…)."""
    return _envelope(
        prompt=prompt,
        role="notebook",
        extension={"title": title, "sourceSha256": notebook_sha256},
        dataSources=[{"sourceId": f"input-{i}", "catalogType": "record-package", "datasetId": h}
                     for i, h in enumerate(retrieval_hashes, 1)],
    )


def host_manifest(records: list[dict], comment: str) -> dict:
    """host-core's host.json for the public records. `records` are dicts with name,
    signed (a path relative to host.json), title, role, and optionally attestations
    (paths to lifecycle nodes aimed at that record, e.g. a supersession)."""
    return {
        "$comment": comment,
        "origin": HOST_ORIGIN,
        "visibility": "public",
        "registry": {"$comment": (
            "Databook's statement about the key that signs the records served here. "
            "The key is a pseudonymous did:key held by Sarapis, which runs databook.nyc. "
            "This registry is not itself a signed record.")},
        "index": {"$comment": "Records Databook publishes: signed notebooks and their pinned inputs."},
        "records": [
            {"name": r["name"], "signed": r["signed"], "attestations": list(r.get("attestations") or []),
             "title": r["title"], "extensions": {"role": r["role"]}}
            for r in records
        ],
    }


# ── reviews (docs/RENEWAL-REVIEW-RESEARCH-PLAN.md §5.1, PR 4) ─────────────────
#
# Three sealed records make one review checkable: the answers it cites (evidence),
# the review itself, which names the contract snapshot it judged and those answers
# in `dataSources`, and the AI-suggested questions the reviewer was shown. The chain
# reads: these facts -> this research -> this judgment. All are signed by the
# typed-sign job, never by the api.

def _canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False, default=str).encode("utf-8")


def evidence_bytes(answer: dict) -> bytes:
    """One Ask Databook answer as it was recorded: the question, the answer, the model,
    when, the lookups it made, and the City files it cited (their hashes)."""
    return _canonical({k: answer.get(k) for k in
                       ("id", "question", "answer", "model", "created_at", "tools", "evidence")})


def evidence_input(answer_id: int) -> dict:
    return _envelope(
        prompt=("An Ask Databook answer a reviewer saved as evidence for a contract review, "
                "exactly as Databook recorded it, with the City files it cited."),
        role="evidence", extension={"answerId": int(answer_id)})


REVIEW_FIELDS = ("contract_id", "recommendation", "value_for_money", "oss_opportunity",
                 "oss_alternative", "oss_link", "proprietary_alt", "confidence", "rationale",
                 "publish", "created_at", "content_sha256")


def review_bytes(review: dict, rater: str) -> bytes:
    """The review as its author submitted it, the author named only by `rater_label`.
    `content_sha256` is the SHA-256 of the contract facts the review was made against."""
    out = {k: review.get(k) for k in REVIEW_FIELDS}
    out["snapshot_content_sha256"] = out.pop("content_sha256")
    out["rater"] = rater
    return _canonical(out)


def review_input(review_id: int, contract_id: str, snapshot_hash: str, evidence_hashes: list[str],
                 snapshot_matches: bool) -> dict:
    sources = [{"sourceId": "contract-snapshot", "catalogType": "record-package", "datasetId": snapshot_hash}]
    sources += [{"sourceId": f"evidence-{i}", "catalogType": "record-package", "datasetId": h}
                for i, h in enumerate(evidence_hashes, 1)]
    return _envelope(
        prompt=("A volunteer's review of one Renewal Review contract: their recommendation, "
                "value-for-money and open-source scores, the alternatives they name, and why. "
                "dataSources name the contract snapshot it judged and the answers it rests on."),
        role="review",
        extension={"reviewId": int(review_id), "contractId": contract_id,
                   # False when the exact facts the reviewer saw were never signed (the row
                   # changed twice between nightly runs): the snapshot named is the nearest
                   # earlier one, and this says so rather than implying an exact match.
                   "snapshotMatchesReview": bool(snapshot_matches)},
        dataSources=sources)


def questions_bytes(contract_id: str, content_sha256: str, questions: list, model: str) -> bytes:
    return _canonical({"contract_id": contract_id, "snapshot_content_sha256": content_sha256,
                       "model": model, "questions": questions})


def questions_input(contract_id: str, snapshot_hash: str | None) -> dict:
    return _envelope(
        prompt=("The questions an AI model suggested to reviewers of this contract, from its "
                "facts, exactly as they were shown."),
        role="ai-questions", extension={"contractId": contract_id},
        dataSources=([{"sourceId": "contract-snapshot", "catalogType": "record-package",
                       "datasetId": snapshot_hash}] if snapshot_hash else []))


# ── the public community summary (PR 5) ─────────────────────────────────────

def summary_prefix(contract_id: str) -> str:
    return "review-summary-" + re.sub(r"[^a-z0-9-]", "-", contract_id.lower()) + "-"


def summary_name(contract_id: str, at, content_sha256: str) -> str:
    """The public record's name (host-core: letters, digits, '.', '_', '-'): the date,
    then the summary's own content hash, so two summaries of one contract never share
    a name, even signed in the same minute."""
    return f"{summary_prefix(contract_id)}{at.strftime('%Y%m%d%H%M')}-{content_sha256[:8]}"


def summary_bytes(contract_id: str, summary: dict, review_hashes: list[str]) -> bytes:
    """The totals, and the signed reviews they were computed from (sorted). No
    timestamp: the same reviews give the same bytes, so nothing is re-signed."""
    return _canonical({"contract_id": contract_id, "summary": summary,
                       "reviews": sorted(review_hashes),
                       "note": ("Agreement among reviewers is not proof, and disagreement is not "
                                "error. These are people's judgments; weigh them yourself.")})


def summary_input(contract_id: str, review_hashes: list[str], title: str) -> dict:
    return _envelope(
        prompt=("The community review of one Renewal Review contract: how many accepted reviews, "
                "their recommendations and the median of each score. A distribution, never a "
                "verdict. dataSources list every signed review it counts, so it can be recomputed."),
        role="community-summary", extension={"contractId": contract_id, "title": title},
        dataSources=[{"sourceId": f"review-{i}", "catalogType": "record-package", "datasetId": h}
                     for i, h in enumerate(sorted(review_hashes), 1)])


def supersedes_input(previous_hash: str, successor_hash: str, signer_identifier: str) -> dict:
    return {"type": "attestation/supersedes/v1", "targetNodeId": previous_hash,
            "successorNodeId": successor_hash, "signer": {**SIGNER, "identifier": signer_identifier}}


def host_name(kind: str, subject: str, created_at, envelope_hash: str) -> str:
    """A record's name in the public host (bundles/<name>.bundle.json). A contract has
    one snapshot per version of its facts, so a snapshot's name carries its date and
    hash; every other public record's subject is already unique."""
    if kind == "contract-snapshot":
        cid = re.sub(r"[^a-z0-9-]", "-", subject.lower())
        return f"contract-{cid}-{created_at.strftime('%Y%m%d')}-{envelope_hash[:8]}"
    return subject


def bundle_url(name: str) -> str:
    return f"{HOST_ORIGIN}/bundles/{name}.bundle.json"
