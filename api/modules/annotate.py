"""Volunteer annotations: what a signed-in person may contribute about a record,
how it is checked, and what an accepted contribution changes.

docs/VOLUNTEER-ANNOTATION-PLAN.md §5. The first target is a `contract` on the
Renewal Review queue, with four fields (owner, 2026-09-30): a successor contract,
a category correction, a sourced note, and a build-vs-buy opinion. The second is an
upcoming `solicitation` (docs/UPCOMING-SOLICITATIONS-PLAN.md PR 3b), with three: the
contract it replaces (or none), a category correction, and a sourced note. Both kinds
wait in the same moderation queue (`contract-annotations`).

Two tables, both in the `databook` database and written by `databook_api`:

- `annotation_submission`: every contribution as it was sent. Corrections and
  notes are `pending` until a reviewer decides them in /review (queue
  `contract-annotations`); opinions are `counted` at once (§5.3: no per-item
  review, only aggregates are ever public).
- `annotation_overlay`: what reviewers ACCEPTED, or what a TRUSTED volunteer
  published (below). Readers resolve a field as overlay → AI → source. ⚠ An overlay, never an in-place edit of a pipeline
  table: those are DROP+RENAMEd on every ingest, and a correction written into
  one would vanish with the next run.

⚠ A pending submission is never read by a public page. Only the overlay is, and
only an accept writes it, which is what makes the review queue safe by
construction (reviewqueue.Queue.accepts_public).

Trusted volunteers (owner, 2026-10-08; docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.3-3.4,
the same model as data tasks): a person whose `trusted` grant names THIS queue
(`contract-annotations`) has their correction or note accepted at once, through
the same accept a reviewer's decision runs (`decide`), credited and decided as
`person:{id}`. A share of them (taskanswers.spot_check_rate, 1 in 10) is ALSO
flagged `spot_check` and listed in the moderation queue: a moderator confirms it
(accept: `check_result` passed, nothing else changes) or overturns it (reject or
dismiss: the overlay is withdrawn and a projected category restored, exactly as
a reviewer's reversal). Until a moderator confirms it, the public read says
"published", never "reviewed" (`_overlay_entries`).

⚠ `person_id` refers to the `accounts` database (another database, so no
foreign key). Public credit is resolved there: the person's display name only
when they opted in (`public_attribution`, decision 10), else "a Databook User".
"""
from __future__ import annotations

import dataclasses
import json
import random
import re
import typing

try:
    import reviewqueue as rq
    import solicitationscope as ss
    import taskanswers
except ImportError:                                     # pragma: no cover
    from modules import reviewqueue as rq
    from modules import solicitationscope as ss
    from modules import taskanswers

QUEUE = "contract-annotations"
ANONYMOUS_CREDIT = "a Databook User"
MAX_BODY = 1000
# Opinions stay private until this many people have given one (§5.3).
MIN_RATERS = 3
# Per person. Enough for a real working session; a script hits it at once.
RATE_PER_HOUR = 30

# The classifier's own buckets (classify_digital_contracts.py, its prompt), so
# a correction speaks the vocabulary the filters and charts already use.
CATEGORIES = (
    "Website/CMS", "GIS/mapping", "ERP/financials", "Case management",
    "Cybersecurity", "Data/analytics", "Office productivity", "Staffing/consulting",
    "Hardware/infrastructure", "Telecom/network", "Identity/access", "Payments",
    "Document management",
)
NOT_DIGITAL = "not-digital"
OPINIONS = ("agree", "disagree", "unsure")

SCHEMA = """
CREATE TABLE IF NOT EXISTS annotation_submission (
    id           bigserial PRIMARY KEY,
    target_kind  text NOT NULL,
    target_id    text NOT NULL,
    field        text NOT NULL,
    kind         text NOT NULL CHECK (kind IN ('correction', 'note', 'opinion')),
    value        jsonb,
    body         text,
    source_url   text,
    person_id    bigint NOT NULL,
    status       text NOT NULL DEFAULT 'pending' CHECK (status IN
                   ('pending', 'accepted', 'rejected', 'dismissed', 'superseded',
                    'counted', 'voided')),
    created_at   timestamptz NOT NULL DEFAULT now(),
    decided_at   timestamptz,
    decided_by   text
);
CREATE INDEX IF NOT EXISTS idx_annotation_submission_target
    ON annotation_submission (target_kind, target_id);
CREATE INDEX IF NOT EXISTS idx_annotation_submission_person
    ON annotation_submission (person_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_annotation_submission_pending
    ON annotation_submission (created_at) WHERE status = 'pending';
CREATE TABLE IF NOT EXISTS annotation_overlay (
    id             bigserial PRIMARY KEY,
    target_kind    text NOT NULL,
    target_id      text NOT NULL,
    field          text NOT NULL,
    value          jsonb NOT NULL,
    replaced_value jsonb,
    provenance     text NOT NULL CHECK (provenance IN ('volunteer', 'curated')),
    submission_id  bigint REFERENCES annotation_submission (id),
    contributed_by bigint,
    decided_by     text NOT NULL,
    decided_at     timestamptz NOT NULL DEFAULT now(),
    source_url     text,
    body           text,
    superseded_at  timestamptz
);
CREATE INDEX IF NOT EXISTS idx_annotation_overlay_target
    ON annotation_overlay (target_kind, target_id) WHERE superseded_at IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_annotation_overlay_current
    ON annotation_overlay (target_kind, target_id, field)
    WHERE superseded_at IS NULL AND field <> 'note';
ALTER TABLE annotation_submission ADD COLUMN IF NOT EXISTS trusted boolean NOT NULL DEFAULT false;
ALTER TABLE annotation_submission ADD COLUMN IF NOT EXISTS spot_check boolean NOT NULL DEFAULT false;
ALTER TABLE annotation_submission ADD COLUMN IF NOT EXISTS check_result text
    CHECK (check_result IN ('passed', 'failed'));
ALTER TABLE annotation_submission ADD COLUMN IF NOT EXISTS checked_by text;
ALTER TABLE annotation_submission ADD COLUMN IF NOT EXISTS checked_at timestamptz;
ALTER TABLE annotation_overlay ADD COLUMN IF NOT EXISTS checked_at timestamptz;
CREATE INDEX IF NOT EXISTS idx_annotation_submission_open_checks
    ON annotation_submission (created_at) WHERE spot_check AND check_result IS NULL;
UPDATE annotation_submission AS s SET status = 'superseded'
 WHERE s.status = 'counted' AND EXISTS (
       SELECT 1 FROM annotation_submission AS n
        WHERE n.status = 'counted' AND n.person_id = s.person_id AND n.target_kind = s.target_kind
          AND n.target_id = s.target_id AND n.field = s.field AND n.id > s.id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_annotation_submission_counted
    ON annotation_submission (person_id, target_kind, target_id, field) WHERE status = 'counted'
"""

# ⚠ ONE counted opinion per person, target and field (Alix's full review 2026-11-10, M18):
# the UPDATE before uq_annotation_submission_counted supersedes all but the NEWEST counted
# row of each key, so the index can be built over rows that parallel submits doubled. It
# runs at every process's first ensure_schema and does nothing once the index holds.
# ⚠ The ALTERs above (trusted volunteers and spot checks, 2026-10-08): every reader
# that selects those columns runs ensure_schema first, and on prod they are applied
# by hand BEFORE the api rebuild (CLAUDE.md, "new column: deploy order"). No ';'
# may appear inside SCHEMA except between statements: ensure_schema splits on it.
_schema_ready = False


async def ensure_schema(conn) -> None:
    global _schema_ready
    if _schema_ready:
        return
    # One process at a time: two first requests building the unique index at once would
    # race on the catalogue (CREATE ... IF NOT EXISTS is not safe concurrently).
    await conn.execute("SELECT pg_advisory_lock(hashtext('annotation_submission_schema'))")
    try:
        for stmt in [s.strip() for s in SCHEMA.split(";") if s.strip()]:
            await conn.execute(stmt)
    finally:
        await conn.execute("SELECT pg_advisory_unlock(hashtext('annotation_submission_schema'))")
    _schema_ready = True


def trusted_for(person, target_kind: str = "contract") -> bool:
    """Does this person's correction or note publish at once? Never, since the access
    model of 2026-11-23 (docs/ACCESS-MODEL-PLAN.md D8: trusted is dropped; every
    contribution waits for one of the owning project's Managers, and nobody decides their
    own). Kept as the one place that says so: callers still ask it."""
    return False


def _projects():
    """modules/workspaceprojects, loaded by path (tests load this module on its
    own, and conftest's `modules` is a MagicMock: a mock would trust everyone)."""
    import importlib.util
    import os
    import sys
    mod = sys.modules.get("workspaceprojects")
    if mod is None or not hasattr(mod, "scope_project"):
        path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "workspaceprojects.py")
        spec = importlib.util.spec_from_file_location("workspaceprojects", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.modules["workspaceprojects"] = mod
    return mod


def _actor_for(person_id: int) -> str:
    return f"person:{person_id}"


class Invalid(ValueError):
    """A submission that must never reach a reviewer. The message is shown to
    the contributor, so it says what to fix."""


@dataclasses.dataclass(frozen=True)
class Field:
    name: str
    kind: str                   # correction | note | opinion
    label: str                  # what the contributor is told it is
    needs_source: bool


FIELDS = {
    "successor": Field("successor", "correction",
                       "The contract that replaced this one", True),
    "category": Field("category", "correction",
                      "What this contract is for", True),
    "note": Field("note", "note", "A note, with its source", True),
    "build_vs_buy": Field("build_vs_buy", "opinion",
                          "Your view of the AI's build-vs-buy call", False),
}

# An upcoming solicitation (docs/UPCOMING-SOLICITATIONS-PLAN.md PR 3b). No opinion:
# the build-vs-buy call is the Renewal Review's, made on a contract.
SOLICITATION_FIELDS = {
    "current_contract": Field("current_contract", "correction",
                              "The contract this solicitation replaces, or none", True),
    "category": Field("category", "correction",
                      "What this solicitation buys", True),
    "note": Field("note", "note", "A note, with its source", True),
}
# Context on a contract on the public review list (/procurement/review-priority; owner,
# 2026-10-19): from the vendor, the agency, a researcher, anyone signed in. ONE field, a
# note, so several people's context can stand side by side (a note is the one field the
# overlay does not keep to a single current value). Its value is the role the person
# says they write as; a source is welcome but not required, since a vendor's or an
# agency's own account may have none. Moderated like every note: nothing is public
# until a reviewer accepts it.
REVIEW_FIELDS = {
    "note": Field("note", "note", "Context on why this contract is listed", False),
}
SUBMITTER_ROLES = ("vendor", "agency", "researcher", "other")
REVIEW_MAX_BODY = 2000
# An Opportunities entry (docs/OPPORTUNITIES-PLAN.md §4.2, step 4; target id
# '<kind>:<id>', kind renewal or upcoming): a SHORT REVIEW (value {"type": "review"},
# credited per the person's public-credit setting) or CONTEXT written as a role (value
# {"role": …}, #881's pattern: shown with the role and no name, never trusted). ONE
# field, a note, so several people's can stand side by side.
OPPORTUNITY_FIELDS = {
    "note": Field("note", "note", "A short review, or context on this opportunity", False),
}
OPPORTUNITY_REVIEW = "review"
TARGETS = {"contract": FIELDS, "solicitation": SOLICITATION_FIELDS, "review": REVIEW_FIELDS,
           "opportunity": OPPORTUNITY_FIELDS}
# "current_contract" = this: the solicitation is a new purchase, replacing nothing.
NEW_PURCHASE = "none"
# Where an accepted category is projected, per target kind: (table, key column).
ENRICHMENT = {"contract": ("digital_contract_enrichment", "contract_id"),
              "solicitation": ("solicitation_enrichment", "epin")}

_CONTRACT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-_/.]{2,63}$")
_EPIN = re.compile(r"^[0-9A-Za-z]{6,20}$")


def _clean_text(text, limit: int) -> str:
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(text or "")).strip()
    return text[:limit]


async def contract_exists(conn, contract_id: str) -> bool:
    return bool(await conn.fetchval(
        "SELECT 1 FROM contracts WHERE contract_id = $1 LIMIT 1", contract_id))


async def contract_is_listed(conn, contract_id: str) -> bool:
    """On the public review list (review_priority): context is taken only for a contract
    the list shows, so a contribution always has a listing to stand beside."""
    if not await conn.fetchval("SELECT to_regclass('public.review_priority') IS NOT NULL"):
        return False
    return bool(await conn.fetchval(
        "SELECT 1 FROM review_priority WHERE contract_id = $1", contract_id))


async def solicitation_is_upcoming(conn, epin: str) -> bool:
    """Only an UPCOMING solicitation takes contributions: one leaves the task when
    its due date passes (plan PR 3), and its brief with it."""
    import datetime
    return bool(await conn.fetchval(
        f"SELECT 1 FROM ({ss.UPCOMING_SQL}) x WHERE x.epin = $2 LIMIT 1",
        datetime.date.today(), epin))


async def validate(conn, target_id: str, field_name: str, payload: dict,
                   target_kind: str = "contract") -> dict:
    """Check one submission against the registry. Returns the row to store
    (field, kind, value, body, source_url); raises Invalid otherwise.

    ⚠ Runs at SUBMIT time: a value that fails never reaches a reviewer.
    """
    fields = TARGETS.get(target_kind)
    if fields is None:
        raise Invalid(f"unknown target {target_kind!r}")
    f = fields.get(field_name)
    if f is None:
        raise Invalid(f"unknown field {field_name!r}")
    target_id = (target_id or "").strip()
    if target_kind == "contract":
        if not _CONTRACT_ID.match(target_id) or not await contract_exists(conn, target_id):
            raise Invalid("no such contract")
    elif target_kind == "review":
        if not _CONTRACT_ID.match(target_id) or not await contract_is_listed(conn, target_id):
            raise Invalid("this contract is not on the review list")
    elif target_kind == "opportunity":
        kind, _, eid = target_id.partition(":")
        if kind == "renewal":
            ok = bool(_CONTRACT_ID.match(eid)) and await contract_exists(conn, eid)
        elif kind == "upcoming":
            ok = bool(_EPIN.match(eid)) and await solicitation_is_upcoming(conn, eid)
        else:
            ok = False
        if not ok:
            raise Invalid("no such opportunity")
    elif not _EPIN.match(target_id) or not await solicitation_is_upcoming(conn, target_id):
        raise Invalid("no such upcoming solicitation")

    source = ""
    raw_source = (payload.get("source_url") or "").strip()
    if f.needs_source or raw_source:
        # Required where the field needs one; where it is optional, a link GIVEN must
        # still be a real one rather than be dropped without a word.
        source = rq.clean_link_url(raw_source)
        if not source:
            raise Invalid("a source link (http or https) is required" if f.needs_source
                          else "a source link must start with http:// or https://")

    body = _clean_text(payload.get("body"),
                       REVIEW_MAX_BODY if target_kind in ("review", "opportunity") else MAX_BODY)
    raw = payload.get("value")

    if field_name == "successor":
        succ = _clean_text(raw, 64).upper()
        if not _CONTRACT_ID.match(succ):
            raise Invalid("give the successor's contract id, e.g. CT1-856-20251234567")
        if succ == target_id.upper():
            raise Invalid("a contract cannot succeed itself")
        if not await contract_exists(conn, succ):
            raise Invalid(f"no contract {succ} is registered")
        value = {"contract_id": succ}
    elif field_name == "current_contract":
        cur = _clean_text(raw, 64).upper()
        if cur == NEW_PURCHASE.upper():
            value = {"contract_id": None, "new_purchase": True}
        elif not _CONTRACT_ID.match(cur):
            raise Invalid("give the current contract's id, e.g. CT1-856-20251234567, "
                          "or \"none\" for a new purchase")
        elif not await contract_exists(conn, cur):
            raise Invalid(f"no contract {cur} is registered")
        else:
            value = {"contract_id": cur, "new_purchase": False}
    elif field_name == "category":
        cat = _clean_text(raw, 60)
        if cat == NOT_DIGITAL:
            # A solicitation's classifier writes "Non-tech" as its category; say it
            # the same way, so the list and the brief read one vocabulary.
            value = ({"tech_relevant": False} if target_kind == "contract"
                     else {"tech_relevant": False, "function_category": "Non-tech"})
        elif cat in CATEGORIES:
            value = {"function_category": cat, "tech_relevant": True}
        else:
            raise Invalid("choose one of the listed categories")
    elif field_name == "note" and target_kind == "opportunity":
        if len(body) < 20:
            raise Invalid("say a little more: at least 20 characters")
        what = _clean_text(raw, 20).lower()
        if what == OPPORTUNITY_REVIEW:
            value = {"type": OPPORTUNITY_REVIEW}
        elif what in SUBMITTER_ROLES:
            value = {"role": what}
        else:
            raise Invalid(f"a review, or context written as one of {', '.join(SUBMITTER_ROLES)}")
    elif field_name == "note" and target_kind == "review":
        if len(body) < 20:
            raise Invalid("say a little more: at least 20 characters")
        role = _clean_text(raw, 20).lower()
        if role not in SUBMITTER_ROLES:
            raise Invalid(f"say who you are writing as: one of {', '.join(SUBMITTER_ROLES)}")
        value = {"role": role}
    elif field_name == "note":
        if len(body) < 10:
            raise Invalid("the note is too short to be useful")
        value = None
    else:  # build_vs_buy
        op = _clean_text(raw, 10).lower()
        if op not in OPINIONS:
            raise Invalid(f"choose one of {', '.join(OPINIONS)}")
        value = {"opinion": op}

    return {"field": field_name, "kind": f.kind, "value": value,
            "body": body or None, "source_url": source or None}


async def submit(conn, person_id: int, target_id: str, field_name: str,
                 payload: dict, target_kind: str = "contract", trusted: bool = False,
                 rng: typing.Callable = random.random) -> dict:
    """Store one contribution. A person's newer submission on the same field
    supersedes their earlier one, so it does not stack.

    `trusted` (the caller's `trusted_for(person)`): a correction or note is
    ACCEPTED at once, by the same `decide` a reviewer's accept runs, in the same
    transaction as the insert; `rng() < spot_check_rate()` also flags it for a
    spot check. Sampled here, in the api, never in the browser (plan §3.4).
    An opinion is counted either way."""
    await ensure_schema(conn)
    recent = await conn.fetchval(
        """SELECT count(*) FROM annotation_submission
            WHERE person_id = $1 AND created_at > now() - interval '1 hour'""",
        person_id)
    if recent >= RATE_PER_HOUR:
        raise RateLimited(f"{RATE_PER_HOUR} contributions an hour is the limit; "
                          f"try again later")
    row = await validate(conn, target_id, field_name, payload, target_kind)
    status = "counted" if row["kind"] == "opinion" else "pending"
    publish = trusted and status == "pending"
    sampled = bool(publish and rng() < taskanswers.spot_check_rate())
    async with conn.transaction():
        # This person's submissions on this field, one at a time: two parallel submits
        # would each supersede nothing and insert, doubling a counted opinion (the unique
        # index uq_annotation_submission_counted would then refuse the second with a 500).
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtext('annotation_submission'), hashtext($1))",
            f"{person_id}|{target_kind}|{target_id}|{field_name}")
        # A VOIDED opinion is superseded too: left voided, a moderator's restore would
        # bring it back beside this one.
        await conn.execute(
            """UPDATE annotation_submission SET status = 'superseded'
                WHERE target_kind = $4 AND target_id = $1 AND field = $2
                  AND person_id = $3 AND status IN ('pending', 'counted', 'voided')""",
            target_id, field_name, person_id, target_kind)
        new_id = await conn.fetchval(
            """INSERT INTO annotation_submission
                   (target_kind, target_id, field, kind, value, body, source_url,
                    person_id, status, trusted, spot_check)
               VALUES ($9, $1, $2, $3, $4::jsonb, $5, $6, $7, $8, $10, $11)
               RETURNING id""",
            target_id, row["field"], row["kind"],
            None if row["value"] is None else json.dumps(row["value"]),
            row["body"], row["source_url"], person_id, status, target_kind,
            publish, sampled)
        effect = None
        if publish:
            # ⚠ THE reviewer's accept, not a copy of it: the overlay, the projected
            # category and what a later overturn restores are all decide()'s.
            effect = await decide(conn, new_id, rq.ACCEPT, _actor_for(person_id))
            status = "accepted"
    return {"id": new_id, "status": status, "target_kind": target_kind,
            "trusted": publish, "spot_check": sampled, "effect": effect, **row}


class RateLimited(Exception):
    pass


# ── deciding ────────────────────────────────────────────────────────────────

async def decide(conn, submission_id: int, verb: str, actor: str) -> dict | None:
    """Apply a reviewer's decision to a pending submission. Called inside the
    review router's transaction, right after the decision is recorded, so the
    decision and its effect land together or not at all.

    Returns what the accept changed (for cache invalidation), else None.

    A trusted volunteer's contribution (`trusted`) runs through here too: once
    at submit time, as its own author's accept (`person:{id}`), and again if a
    moderator decides it. A moderator's decision on a SPOT-CHECKED one settles
    the check: accept CONFIRMS it (check passed; the published overlay is left
    exactly as it is), reject or dismiss OVERTURNS it (check failed; the
    reversal below withdraws the overlay and restores a projected category).
    """
    await ensure_schema(conn)
    sub = await conn.fetchrow(
        "SELECT * FROM annotation_submission WHERE id = $1 FOR UPDATE", submission_id)
    if sub is None:
        raise Invalid(f"no submission {submission_id}")
    status = {rq.ACCEPT: "accepted", rq.REJECT: "rejected",
              rq.DISMISS: "dismissed"}.get(verb)
    if status is None:
        raise Invalid(f"{verb!r} does not apply to a contribution")
    if sub["status"] not in ("pending", "accepted", "rejected", "dismissed"):
        # superseded by the contributor's newer one: deciding it would publish
        # a value they withdrew.
        raise Invalid(f"submission {submission_id} is {sub['status']}; decide its "
                      f"newer version instead")
    kind = sub["target_kind"]
    by_author = actor == _actor_for(sub["person_id"])
    if by_author and not (sub.get("trusted") and sub["status"] == "pending"
                          and status == "accepted"):
        # ⚠ NOBODY DECIDES THEIR OWN CONTRIBUTION. The one accept that runs as its
        # author is a trusted volunteer's publish, from submit(); the router also
        # refuses a person deciding their own before this point.
        raise Invalid("you sent this contribution, so another reviewer has to decide it")
    if sub.get("spot_check") and not by_author:
        await conn.execute(
            """UPDATE annotation_submission SET check_result = $2, checked_by = $3,
                      checked_at = now() WHERE id = $1""",
            submission_id, "passed" if status == "accepted" else "failed", actor)
        if status == "accepted" and sub["status"] == "accepted":
            # CONFIRMED: it stays published as it is, now marked checked.
            await conn.execute(
                """UPDATE annotation_overlay SET checked_at = now()
                    WHERE submission_id = $1 AND superseded_at IS NULL""", submission_id)
            return {"target_kind": kind, "target_id": sub["target_id"],
                    "field": sub["field"], "accepted": True, "check": "passed"}

    # A changed mind: an earlier accept of THIS submission is withdrawn first,
    # and a category it projected is put back the way it was (measured: without
    # this, the public read dropped the category while every Digital Services
    # page kept showing it).
    withdrawn = await conn.fetchrow(
        """UPDATE annotation_overlay SET superseded_at = now()
            WHERE submission_id = $1 AND superseded_at IS NULL
        RETURNING field, replaced_value""", submission_id)
    if withdrawn and withdrawn["field"] == "category" and withdrawn["replaced_value"]:
        await _restore_category(conn, sub["target_id"], withdrawn["replaced_value"], kind)
    if withdrawn and withdrawn["field"] == "current_contract" and kind == "solicitation":
        await _opportunities().drop_reviewed_link(conn, sub["target_id"])
    await conn.execute(
        """UPDATE annotation_submission SET status = $2, decided_at = now(),
                  decided_by = $3 WHERE id = $1""", submission_id, status, actor)
    if status != "accepted":
        return {"target_kind": kind, "target_id": sub["target_id"], "field": sub["field"],
                "accepted": False}

    value = json.loads(sub["value"]) if isinstance(sub["value"], str) else sub["value"]
    replaced = None
    if sub["field"] != "note":
        replaced = await conn.fetchval(
            """SELECT value FROM annotation_overlay
                WHERE target_kind = $3 AND target_id = $1 AND field = $2
                  AND superseded_at IS NULL""", sub["target_id"], sub["field"], kind)
        await conn.execute(
            """UPDATE annotation_overlay SET superseded_at = now()
                WHERE target_kind = $3 AND target_id = $1 AND field = $2
                  AND superseded_at IS NULL""", sub["target_id"], sub["field"], kind)
    if sub["field"] == "category":
        replaced = await _materialize_category(conn, sub["target_id"], value,
                                               submission_id, actor, kind,
                                               by_author) or replaced
    await conn.execute(
        """INSERT INTO annotation_overlay
               (target_kind, target_id, field, value, replaced_value, provenance,
                submission_id, contributed_by, decided_by, source_url, body)
           VALUES ($10, $1, $2, $3::jsonb, $4::jsonb, 'volunteer', $5, $6,
                   $7, $8, $9)""",
        sub["target_id"], sub["field"], json.dumps(value if value is not None else {}),
        None if replaced is None else (replaced if isinstance(replaced, str)
                                       else json.dumps(replaced)),
        submission_id, sub["person_id"], actor, sub["source_url"], sub["body"], kind)
    if sub["field"] == "current_contract" and kind == "solicitation":
        # ⭐ Into the stored Opportunities link at once, as reviewed (plan step 4); the
        # daily job (build_opportunity_links.py) reads the same overlay and agrees.
        await _opportunities().store_reviewed_link(conn, sub["target_id"], (value or {}).get("contract_id"))
    return {"target_kind": kind, "target_id": sub["target_id"], "field": sub["field"],
            "accepted": True}


def _opportunities():
    """modules/opportunities (the one owner of opportunity_link), loaded lazily."""
    try:
        import opportunities
    except ImportError:                                 # pragma: no cover
        from modules import opportunities
    return opportunities


async def _materialize_category(conn, contract_id: str, value: dict,
                                submission_id: int, actor: str, kind: str = "contract",
                                by_author: bool = False):
    """Write an accepted category into the target's enrichment table
    (`digital_contract_enrichment`, or `solicitation_enrichment`), which every
    reader already uses for scope and filters.

    ⚠ Safe because neither is a pipeline table: each classifier upserts its own
    and skips `curated = true` rows, so the correction survives re-classification.
    The overlay stays the record; this is its projection. Returns what the AI
    had said, so the overlay can show "AI said X".
    """
    table, key = ENRICHMENT[kind]                   # a fixed pair, never input
    before = await conn.fetchrow(
        f"""SELECT function_category, tech_relevant, curated, curated_note
              FROM {table} WHERE {key} = $1""", contract_id)
    if before is None:
        return None                                # never classified: nothing to project
    await conn.execute(
        f"""UPDATE {table}
               SET function_category = coalesce($2, function_category),
                   tech_relevant = $3, curated = true,
                   curated_note = $4
             WHERE {key} = $1""",
        contract_id, value.get("function_category"), bool(value.get("tech_relevant")),
        f"volunteer contribution #{submission_id}, "
        + ("published by its trusted contributor" if by_author else f"accepted by {actor}"))
    return {"function_category": before["function_category"],
            "tech_relevant": before["tech_relevant"],
            "curated": bool(before["curated"]), "curated_note": before["curated_note"]}


async def _restore_category(conn, contract_id: str, replaced, kind: str = "contract") -> None:
    """Undo a projected category: back to what the table held before the accept,
    including whether that was itself a hand curation."""
    r = json.loads(replaced) if isinstance(replaced, str) else replaced
    table, key = ENRICHMENT[kind]
    await conn.execute(
        f"""UPDATE {table}
               SET function_category = $2, tech_relevant = $3, curated = $4,
                   curated_note = $5
             WHERE {key} = $1""",
        contract_id, r.get("function_category"), r.get("tech_relevant"),
        bool(r.get("curated")), r.get("curated_note"))


# ── reading (public) ────────────────────────────────────────────────────────

async def credits(accounts_conn, person_ids: typing.Iterable[int]) -> dict:
    """{person_id: public credit}. A name only for those who opted in."""
    ids = sorted({int(i) for i in person_ids if i is not None})
    if not ids or accounts_conn is None:
        return {}
    rows = await accounts_conn.fetch(
        """SELECT id, display_name, public_attribution FROM person
            WHERE id = ANY($1::bigint[])""", ids)
    return {r["id"]: (r["display_name"] if r["public_attribution"] and r["display_name"]
                      else ANONYMOUS_CREDIT) for r in rows}


async def for_contracts(conn, contract_ids: typing.Sequence[str], accounts_conn=None) -> dict:
    """Everything public about these contracts' annotations:
    {contract_id: {successor, category, notes, build_vs_buy}}. Only ACCEPTED
    overlay rows, plus opinion aggregates once MIN_RATERS people have given one.
    """
    await ensure_schema(conn)
    ids = [c for c in dict.fromkeys(contract_ids) if c][:500]
    if not ids:
        return {}
    rows = await conn.fetch(
        """SELECT target_id, field, value, replaced_value, contributed_by,
                  decided_by, decided_at, checked_at, source_url, body
             FROM annotation_overlay
            WHERE target_kind = 'contract' AND target_id = ANY($1::text[])
              AND superseded_at IS NULL
            ORDER BY decided_at""", ids)
    ops = await conn.fetch(
        """SELECT target_id, value->>'opinion' AS opinion, count(DISTINCT person_id) AS n
             FROM annotation_submission
            WHERE target_kind = 'contract' AND target_id = ANY($1::text[])
              AND field = 'build_vs_buy' AND status = 'counted'
            GROUP BY 1, 2""", ids)
    out = _overlay_entries(rows, await credits(accounts_conn, [r["contributed_by"] for r in rows]))
    tallies: dict = {}
    for r in ops:
        tallies.setdefault(r["target_id"], {})[r["opinion"]] = r["n"]
    for cid, t in tallies.items():
        raters = sum(t.values())
        if raters >= MIN_RATERS:
            out.setdefault(cid, {"notes": []})["build_vs_buy"] = {
                "raters": raters, **{o: t.get(o, 0) for o in OPINIONS}}
    return out


def _load(v):
    return json.loads(v) if isinstance(v, str) else v


def _overlay_entries(rows, names: dict) -> dict:
    """{target_id: {field: item, notes: [...]}} from current overlay rows.

    ⚠ `reviewed_at` is set ONLY when a reviewer looked: they accepted it, or a
    moderator confirmed a trusted volunteer's contribution in a spot check. A
    trusted volunteer's unchecked contribution carries `published_at` and
    `trusted` instead, and no review date, so no page can call it reviewed
    (docs/VOLUNTEER-TRUST-TIERS-PLAN.md decision 9)."""
    out: dict = {}
    for r in rows:
        entry = out.setdefault(r["target_id"], {"notes": []})
        by_author = (r["contributed_by"] is not None
                     and r["decided_by"] == _actor_for(r["contributed_by"]))
        reviewed = r["checked_at"] if by_author else r["decided_at"]
        item = {"value": _load(r["value"]), "replaced": _load(r["replaced_value"]),
                "provenance": "volunteer",
                "credit": names.get(r["contributed_by"], ANONYMOUS_CREDIT),
                "trusted": by_author,
                "published_at": r["decided_at"].date().isoformat() if r["decided_at"] else None,
                "reviewed_at": reviewed.date().isoformat() if reviewed else None,
                "source_url": r["source_url"]}
        if r["field"] == "note":
            entry["notes"].append({**item, "body": r["body"]})
        else:
            entry[r["field"]] = item
    return out


async def for_review(conn, contract_ids: typing.Sequence[str]) -> dict:
    """Accepted context on listed contracts: {contract_id: [{role, body, source_url,
    published_at, reviewed_at}]}. Only what a reviewer ACCEPTED; never a pending one.
    No name: the role the person said they write as is what the list shows."""
    await ensure_schema(conn)
    ids = [c for c in dict.fromkeys(contract_ids) if c][:500]
    if not ids:
        return {}
    rows = await conn.fetch(
        """SELECT target_id, field, value, replaced_value, contributed_by,
                  decided_by, decided_at, checked_at, source_url, body
             FROM annotation_overlay
            WHERE target_kind = 'review' AND target_id = ANY($1::text[])
              AND field = 'note' AND superseded_at IS NULL
            ORDER BY decided_at""", ids)
    out: dict = {}
    for cid, entry in _overlay_entries(rows, {}).items():
        out[cid] = [{"role": (n.get("value") or {}).get("role"), "body": n["body"],
                     "source_url": n["source_url"], "published_at": n["published_at"],
                     "reviewed_at": n["reviewed_at"]} for n in entry["notes"]]
    return out


async def for_opportunity(conn, target_id: str, accounts_conn=None) -> dict:
    """What reviewers ACCEPTED (or a trusted contributor published) on one Opportunities
    entry (target_kind 'opportunity', target_id '<kind>:<id>'): {"reviews": [short reviews,
    credited per the person's public-credit setting], "context": [context notes, with the
    ROLE they were written as and NO credit: #881's pattern]}. Never a pending one."""
    await ensure_schema(conn)
    rows = await conn.fetch(
        """SELECT target_id, field, value, replaced_value, contributed_by,
                  decided_by, decided_at, checked_at, source_url, body
             FROM annotation_overlay
            WHERE target_kind = 'opportunity' AND target_id = $1
              AND field = 'note' AND superseded_at IS NULL
            ORDER BY decided_at""", target_id)
    context_ids = {r["contributed_by"] for r in rows if (_load(r["value"]) or {}).get("role")}
    # Context carries no name, so its authors are never looked up.
    names = await credits(accounts_conn, [r["contributed_by"] for r in rows
                                          if r["contributed_by"] not in context_ids])
    notes = _overlay_entries(rows, names).get(target_id, {"notes": []})["notes"]
    out = {"reviews": [], "context": []}
    for n in notes:
        if (n.get("value") or {}).get("role"):
            out["context"].append({k: v for k, v in n.items() if k not in ("credit", "trusted")})
        else:
            out["reviews"].append(n)
    return out


async def for_solicitation(conn, epin: str, accounts_conn=None) -> dict:
    """What reviewers ACCEPTED (or a trusted volunteer published) about one
    solicitation: {current_contract, category, notes}. Never a pending submission (those are only ever the contributor's own,
    `mine`)."""
    await ensure_schema(conn)
    rows = await conn.fetch(
        """SELECT target_id, field, value, replaced_value, contributed_by,
                  decided_by, decided_at, checked_at, source_url, body
             FROM annotation_overlay
            WHERE target_kind = 'solicitation' AND target_id = $1
              AND superseded_at IS NULL
            ORDER BY decided_at""", epin)
    out = _overlay_entries(rows, await credits(accounts_conn, [r["contributed_by"] for r in rows]))
    return out.get(epin, {"notes": []})


# ── moderating opinions (§5.3) ───────────────────────────────────────────────
#
# Opinions are counted without per-item review, so the safeguard is after the
# fact: a reviewer can void ONE PERSON's opinions (all of them, or on one
# contract), e.g. a vendor's staff brigading their own contract. Voided opinions
# stop counting at once; nothing is deleted, and a restore puts them back.

async def opinions_for_review(conn, limit: int = 500) -> dict:
    """Counted and voided opinions, newest first, with each person's totals so a
    brigade (one person, many contracts, one direction) stands out."""
    await ensure_schema(conn)
    rows = await conn.fetch(
        """SELECT s.id, s.target_id, s.person_id, s.value->>'opinion' AS opinion,
                  s.body, s.status, s.created_at, s.decided_at, s.decided_by,
                  c.vendor_name
             FROM annotation_submission s
             LEFT JOIN LATERAL (
                  SELECT vendor_name FROM contracts WHERE contract_id = s.target_id
                   ORDER BY coalesce(current_amount, award_amount) DESC NULLS LAST, ctid
                   LIMIT 1) c ON true
            WHERE s.field = 'build_vs_buy' AND s.status IN ('counted', 'voided')
            ORDER BY s.created_at DESC, s.id DESC LIMIT $1""", limit)
    people: dict = {}
    for r in rows:
        p = people.setdefault(r["person_id"], {"person_id": r["person_id"], "counted": 0,
                                               "voided": 0, "contracts": set()})
        p["counted" if r["status"] == "counted" else "voided"] += 1
        p["contracts"].add(r["target_id"])
    return {
        "opinions": [{"id": r["id"], "contract_id": r["target_id"],
                      "vendor_name": r["vendor_name"], "person_id": r["person_id"],
                      "opinion": r["opinion"], "reason": r["body"], "status": r["status"],
                      "created_at": r["created_at"].isoformat(),
                      "voided_at": r["decided_at"].isoformat() if r["status"] == "voided" and r["decided_at"] else None,
                      "voided_by": r["decided_by"] if r["status"] == "voided" else None}
                     for r in rows],
        "people": sorted(({**p, "contracts": len(p["contracts"])} for p in people.values()),
                         key=lambda p: (-p["counted"], p["person_id"])),
    }


async def set_opinions_counted(conn, person_id: int, counted: bool, actor: str,
                               contract_id: str | None = None) -> int:
    """Void (counted=False) or restore (True) one person's opinions, on every
    contract or on one. Returns how many changed. Only their CURRENT opinion
    on a contract is ever restored: a superseded one stays superseded."""
    await ensure_schema(conn)
    if not (actor or "").strip():
        raise Invalid("a moderation must carry who made it")
    frm, to = ("voided", "counted") if counted else ("counted", "voided")
    sql = """UPDATE annotation_submission AS s
                SET status = $3, decided_at = now(), decided_by = $4
              WHERE s.field = 'build_vs_buy' AND s.person_id = $1 AND s.status = $2"""
    if counted:
        # Restore only the person's NEWEST row on each contract: an older voided row
        # (from before a re-submit superseded voided rows too) stays voided, so a
        # restore never gives one person two counted opinions.
        sql += """
                AND NOT EXISTS (SELECT 1 FROM annotation_submission AS n
                                 WHERE n.person_id = s.person_id AND n.target_kind = s.target_kind
                                   AND n.target_id = s.target_id AND n.field = s.field AND n.id > s.id)"""
    args = [person_id, frm, to, actor.strip()]
    if contract_id:
        sql += " AND s.target_id = $5"
        args.append(contract_id)
    result = await conn.execute(sql, *args)
    return int(result.split()[-1])


async def site_weekly(conn, weeks: int, today) -> dict | None:
    """Submissions to records (corrections, notes, opinions), site-wide, for /admin/usage (routers/usage.py): how many a week (Monday, UTC), from how many
    people, the last `weeks` weeks, and all time. Counts only, never a row. None while the table does not exist."""
    try:
        import usagestats as us
    except ImportError:                                 # pragma: no cover
        from modules import usagestats as us
    if not await conn.fetchval("SELECT to_regclass('annotation_submission') IS NOT NULL"):
        return None
    weeks_sql, totals_sql = us.weekly_sql("annotation_submission", "created_at")
    return us.weekly(await conn.fetch(weeks_sql, weeks), await conn.fetchrow(totals_sql), weeks, today)


async def status_counts(conn, person_id: int) -> list:
    """A contributor's own submissions, counted by status and spot-check result, all time (the totals /my and
    /my/contributions print: modules/mydashboard.contribution_totals). Reads no row
    of anyone else's; a table not created yet holds none of theirs."""
    if not await conn.fetchval("SELECT to_regclass('annotation_submission') IS NOT NULL"):
        return []
    return [{"status": r["status"], "check_result": r["check_result"], "n": r["n"]} for r in await conn.fetch(
        "SELECT status, check_result, count(*) AS n FROM annotation_submission WHERE person_id = $1 GROUP BY 1, 2", person_id)]


async def mine(conn, person_id: int, limit: int = 200) -> list:
    """A contributor's own submissions, newest first, with their status.
    `contract_id` stays for a contract's (the page links it); `epin` for a
    solicitation's."""
    await ensure_schema(conn)
    rows = await conn.fetch(
        """SELECT id, target_kind, target_id, field, kind, value, body, source_url, status,
                  created_at, decided_at, trusted, check_result
             FROM annotation_submission WHERE person_id = $1
            ORDER BY created_at DESC, id DESC LIMIT $2""", person_id, limit)
    def label(r):
        f = TARGETS.get(r["target_kind"], {}).get(r["field"])
        return f.label if f else r["field"]
    return [{"id": r["id"], "target_kind": r["target_kind"], "target_id": r["target_id"],
             "contract_id": r["target_id"] if r["target_kind"] == "contract" else None,
             "epin": r["target_id"] if r["target_kind"] == "solicitation" else None,
             "field": r["field"], "label": label(r),
             "kind": r["kind"],
             "value": json.loads(r["value"]) if isinstance(r["value"], str) else r["value"],
             "body": r["body"], "source_url": r["source_url"], "status": r["status"],
             # published at once (trusted), and what a spot check found, if one did
             "trusted": bool(r["trusted"]), "check_result": r["check_result"],
             "created_at": r["created_at"].isoformat(),
             "decided_at": r["decided_at"].isoformat() if r["decided_at"] else None}
            for r in rows]


def describe(field_name: str, value) -> str:
    """One line a reviewer reads as the proposal."""
    v = value or {}
    if field_name == "successor":
        return f"Replaced by contract {v.get('contract_id', '?')}"
    if field_name == "current_contract":
        if v.get("new_purchase"):
            return "A new purchase: it replaces no contract"
        return f"Replaces contract {v.get('contract_id', '?')}"
    if field_name == "category":
        if v.get("tech_relevant") is False:
            return ("Not a technology purchase" if v.get("function_category") == "Non-tech"
                    else "Not a digital contract")
        return f"Category: {v.get('function_category', '?')}"
    if field_name == "note" and v.get("role"):
        return f"Context, written as: {v['role']}"
    if field_name == "note" and v.get("type") == OPPORTUNITY_REVIEW:
        return "A short review"
    if field_name == "note":
        return "A note"
    return f"Opinion: {v.get('opinion', '?')}"


# ── an account deleted (owner, 2026-12-04) ──────────────────────────────────

# What stays when its contributor deletes their account: what was published (accepted,
# counted into a public figure). It stays credited by person id, which the accounts
# database then names "a former contributor" (App\Identity\AccountDeletion::CREDIT).
KEPT_ON_DELETE = ("accepted", "counted")
FORGET_SQL = """
DELETE FROM annotation_submission s
 WHERE s.person_id = $1 AND NOT (s.status = ANY($2::text[]))
   AND NOT EXISTS (SELECT 1 FROM annotation_overlay o WHERE o.submission_id = s.id)
RETURNING s.id
"""


async def forget_person(conn, person_id: int) -> dict:
    """A deleted account's private and waiting submissions go (pending, rejected, dismissed,
    superseded, voided); the published ones stay. A row an overlay still names stays too
    (the overlay is the public record of it)."""
    if not await conn.fetchval("SELECT to_regclass('annotation_submission') IS NOT NULL"):
        return {"deleted": 0}
    await ensure_schema(conn)
    rows = await conn.fetch(FORGET_SQL, person_id, list(KEPT_ON_DELETE))
    return {"deleted": len(rows)}
