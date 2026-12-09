"""DRAFT — one review contract for every human-judgement queue in this repo.

⚠ THIS IS A PROPOSAL. Nothing imports it yet and no UI exists. It is here to
answer one question before anything is built: can a SINGLE contract serve queues
whose decisions have genuinely different shapes? It is drafted against the two
most different ones we have.

THE PROBLEM IT IS FOR
=====================
Measured on prod 2026-08-29, each queue with ITS OWN predicate, **225 items are
awaiting human judgement**:

    program_name_candidates        132   is_program IS TRUE
    license_replacement_candidate   74   tier <> 'curated'
    org_vendor_crosswalk            19   candidate id set, link column NULL
    nyc_org_crosswalk                0   306 of 306 OTI records are linked
    nycha_vendor_crosswalk           0   fully worked in #155

⚠⚠ THIS DRAFT FIRST SAID 2,909, AND THE CORRECTION IS THE ARGUMENT FOR THE
CONTRACT. That figure counted `curated IS NOT TRUE` everywhere, which conflates
AUTO-DECIDED with AWAITING REVIEW — NYCHA alone contributed 1,796 of it against a
true queue of 0. A second pass said 312, carrying 142 for OTI, which measures 0
today. Three figures in three days, and the queues barely moved: the predicate
was being re-invented at each measurement, which is exactly what this contract
exists to stop. **A queue's awaiting-review predicate must live in code, once,
owned by the queue.** See docs/REVIEW-APP-SCOPE.md §2.

They share a shape — a generator emits candidates with evidence, a human decides,
the decision lands in a version-controlled seed, and ONLY `curated` renders — but
they share no vocabulary. The schema spells the same idea six ways (`match_tier`,
`tier`, `curated`, `is_program`, `confidence`, `candidate_supplier_id`) across 26
columns. That is why there is no review UI: there is nothing common to build one
against. **The contract is the work; the interface is easy afterwards.**

THE FACTORING, AND WHY IT IS THIS ONE
=====================================
The contract owns the REVIEW PROTOCOL. Each queue owns its SERIALIZATION. That
split is forced by the data: the two queues drafted here are not variations of
one decision, they are different decisions.

    NYCHA vendors    "is this NYCHA vendor the same firm as this PASSPort
                     vendor?"  -> a MATCH, whose rejection must be recordable
                     (a curated NO-MATCH) or the same 1,796 questions return on
                     every rebuild
    program names    "is this token the name of a program the City runs?"
                     -> a CLASSIFICATION, where the useful decision is often
                     AMEND (kind: system -> vehicle), not accept/reject

A contract that only had accept/reject would fit the first and mangle the second.
Hence three verbs, and an `amend` that carries a value.

⚠⚠ THE SEED PATH IS PART OF THE CONTRACT. Every queue must declare
`seed_in_git`, because a review tool that writes decisions somewhere they can be
lost is worse than no tool: it makes losing them cheap.

⚠ This draft first reported the NYCHA seed as NOT in git, holding 212 decisions
on the prod box alone. **That was already fixed by #320**, which rescued them:
`api/seed/nycha_curated_xwalk.csv` is version-controlled, holds 214 rows, and the
builder defaults to it. Corrected here because `seed_in_git` exists to surface a
defect, and reporting a FIXED defect as open teaches the next reader the wrong
thing about the safest queue we have.
"""

import asyncio
import dataclasses
import datetime as dt_
import io
import json
import logging
import os
import re
import sys
import typing

logger = logging.getLogger(__name__)

# ⚠ This module is loaded BY PATH in tests (conftest.py replaces the `modules`
# package with a MagicMock, so a package import would yield a mock that
# satisfies anything). Adding its own directory makes a sibling import resolve
# in both worlds.
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

try:
    import contractkind
    import classificationcases as cc
    import assessmentunit as au
    import errfmt
    import datetext
except ImportError:                                     # pragma: no cover
    from modules import contractkind
    from modules import classificationcases as cc
    from modules import assessmentunit as au
    from modules import errfmt
    from modules import datetext


def _sent(v) -> str:
    """When a contribution was sent, as every reader date is written ("March 31, 2030, 3:15 pm", New York;
    owner, 2026-12-04). A naive timestamp is the database's UTC."""
    if isinstance(v, dt_.datetime) and v.tzinfo is None:
        v = v.replace(tzinfo=dt_.timezone.utc)
    return datetext.date_time(v)


# The four verbs. `amend` carries a value; the others do not.
#
# ⚠⚠ `reject` AND `dismiss` ARE NOT THE SAME DECISION, and collapsing them
# breaks in one of two ways. `reject` is a considered NO about a real proposal:
# it MUST write a seed row, or the generator re-proposes it forever — the NYCHA
# NO-MATCH marker is why 110 rejections suppress 211 re-proposals per rebuild.
# `dismiss` is for spam, abuse or off-topic input, which only exists once an
# untrusted person can propose: it must NEVER write a seed row, because a public
# submission is never regenerated and committing spam to a version-controlled
# CSV would be actively wrong.
#
# Get it wrong and you either pollute the seed with junk or re-surface the same
# junk forever. See docs/REVIEW-APP-SCOPE.md §5.3.
ACCEPT, REJECT, AMEND, DISMISS = "accept", "reject", "amend", "dismiss"
VERBS = (ACCEPT, REJECT, AMEND, DISMISS)

# Verbs that MUST produce a seed row, and verbs that must NOT.
SEEDING_VERBS = (ACCEPT, REJECT, AMEND)
NON_SEEDING_VERBS = (DISMISS,)


@dataclasses.dataclass(frozen=True)
class Evidence:
    """One labelled fact shown to the reviewer.

    ⚠ Ordered and explicit rather than a free dict: the reviewer's job is to
    judge, and what they are shown IS the judgement. A queue that hides its
    weakest evidence produces confident wrong decisions.
    """
    label: str
    value: str
    kind: str = "text"          # text | number | money | link | code
    href: str = ""              # ⚠ set only when it resolves UNAMBIGUOUSLY


# Who proposed this, which is what sets the review bar.
#
# ⚠⚠ THE CONTRACT ORIGINALLY MODELLED WHAT WAS PROPOSED AND NOT WHO PROPOSED IT.
# For a generator that is implicit — it is always us. The moment a person can
# submit through the front end it becomes the most important field on the record:
# `confidence` and `why` are a generator's self-assessment and mean nothing
# coming from an anonymous submitter, who instead owes a SOURCE.
GENERATOR, PUBLIC = "generator", "public"
PROPOSERS = (GENERATOR, PUBLIC)


@dataclasses.dataclass(frozen=True)
class Item:
    """One thing awaiting a decision."""
    queue: str
    item_id: str                # stable within the queue, survives a rebuild
    subject: str                # what is being decided ABOUT
    proposal: str               # what the generator suggests, for display
    proposal_value: typing.Any  # ...and machine-readable
    confidence: str             # high | medium | low | none
    why: str                    # the generator's own reasoning, one sentence
    evidence: typing.Sequence[Evidence] = ()
    # ⚠ A TABLE, not more Evidence. `Evidence` is one labelled FACT; the records
    # a candidate matched are rows with shared columns, and squeezing them into
    # labelled facts would lose the alignment that makes a table readable. The
    # queue owns what its records are and what the columns mean; the view owns
    # rendering them, so a second queue can show its own records with no view
    # change.
    records: typing.Sequence[dict] = ()
    record_columns: typing.Sequence[tuple] = ()   # (key, label, align)
    records_note: str = ""
    proposed_by: str = GENERATOR
    source_url: str = ""        # ⚠ REQUIRED for a public proposal — see below
    # Which Workspace UNIT this item is in, when its queue's items belong to
    # different tasks (modules/workspaceprojects: `contract-annotations#contract`).
    # "" = the queue's own name. What a project-scoped grant is checked against.
    unit: str = ""
    # The values THIS item's amend may carry, as (value, label), when they differ
    # per item (org-names: this name's candidate orgs). The queue-wide
    # `amend_values` stay for queues whose values are one fixed list.
    amend_options: typing.Sequence[tuple] = ()

    def __post_init__(self):
        if self.proposed_by not in PROPOSERS:
            raise ValueError(
                f"unknown proposer {self.proposed_by!r}; expected {PROPOSERS}")
        # ⚠ A claim about a named vendor or a named person with no provenance is
        # not publishable here — the Gartner rule. A generator's provenance is
        # its own code; a person's is a URL.
        if self.proposed_by == PUBLIC and not self.source_url:
            raise ValueError(
                "a public proposal must carry a source_url: an unsourced claim "
                "about a named vendor or person cannot be published from here")


@dataclasses.dataclass(frozen=True)
class Decision:
    item_id: str
    verb: str                   # one of VERBS
    value: typing.Any = None    # required for AMEND, ignored otherwise
    note: str = ""
    actor: str = ""
    # WHAT THE DECIDER WAS SHOWN (review 2026-11-14 M8): the item's proposal_sig
    # (proposal_sig() below) and its proposal_value, as the page showed them. The
    # router refuses a decision whose sig no longer matches the item (409), and
    # both are recorded with the decision, so a later re-apply (apply_recorded)
    # applies the proposal the decider saw or nothing. "" = not bound (a decision
    # recorded before 2026-11-14, or a path that shows no proposal).
    proposal_sig: str = ""
    seen: typing.Any = None

    def __post_init__(self):
        if self.verb not in VERBS:
            raise ValueError(f"unknown verb {self.verb!r}; expected one of {VERBS}")
        if self.verb == AMEND and self.value is None:
            raise ValueError("an amend decision must carry a value")
        # ⚠ A dismissal is not a judgement about the subject, so it has nothing
        # to carry. Allowing a value invites it being serialized into a seed.
        if self.verb == DISMISS and self.value is not None:
            raise ValueError(
                "a dismiss decision carries no value; it is database-only and "
                "must never reach a seed")


class QueueUnavailable(RuntimeError):
    """A queue cannot read the source its items come from. Never an empty queue: the
    router says 503 with this message, the sidebar marks the queue as erroring."""


class ProposalChanged(ValueError):
    """The proposal a decision was made on is not the item's proposal any more
    (review 2026-11-14 M8). The router answers 409: reload and decide again."""
    http_status = 409


def proposal_sig(item) -> str:
    """A short fingerprint of what an item PROPOSES, as a reviewer is shown it: its
    proposal text and its machine value. The page posts it back with a decision, and
    the decision is refused when the item's sig has changed since (review 2026-11-14
    M8: an ACCEPT applied the proposal as it was at apply time, not as it was seen)."""
    import hashlib
    import json as _json
    body = _json.dumps([getattr(item, "proposal", None), getattr(item, "proposal_value", None)],
                       sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def seen_text(value) -> typing.Optional[str]:
    """How a decision records the proposal_value it was made on: a scalar as its text
    (a supplier id compares with the crosswalk column as text), anything else as JSON."""
    if value is None:
        return None
    if isinstance(value, (str, int, float)):
        return str(value)
    import json as _json
    return _json.dumps(value, sort_keys=True, default=str, ensure_ascii=False)


class Queue:
    """What a queue must provide to be reviewable.

    ⚠ Deliberately NOT an ORM or a base class with behaviour. A queue already has
    a builder that owns its SQL, its tiers and its seed format; this describes
    what a reviewer needs from it and nothing else. Subclassing anything richer
    would mean re-implementing invariants in a second place, which is the defect
    `/admin/orgs` exists to avoid ("a pure consumer of the API — no invariant is
    re-implemented in the UI").
    """

    name: str = ""
    question: str = ""          # the question a reviewer is answering, verbatim
    # What kind of TASK this is (owner, 2026-10-02), which places it in the
    # workspace sidebar: "data" = a person decides something about the data
    # (most people can); "moderation" = a person checks what OTHER people
    # contributed (an admin-like job). Declared per queue, never inferred.
    kind: str = "data"
    # Volunteers may ANSWER this data queue (an answer waits in Data answers
    # for a moderator; docs/VOLUNTEER-TRUST-TIERS-PLAN.md decision 10: the
    # safe-by-construction queues first). Declared per queue, never inferred.
    open_to_volunteers: bool = False
    # What the item page calls `records` (the queue's table of rows).
    records_label: str = "Contracts it matched"
    # A comparison queue (pair_labels): the question between the two cards.
    # Per queue, never typed in the view: "same entity?" was hardcoded there
    # and read as nonsense between a licensed product and its substitute.
    pair_question: str = ""
    # AMEND carries a value; these are the values THIS queue's amend may carry,
    # and what to call the field. Per queue (owner audit, 2026-10-05): the view
    # used program-names' nine kinds on every queue, so amending a licence
    # replacement would have recorded `program` as its confidence. The api also
    # refuses an amend whose value is not one of these.
    amend_label: str = ""
    amend_values: typing.Tuple[str, ...] = ()
    seed_path: str = ""         # where accepted decisions must land
    # ⚠⚠ A REJECTION OFTEN BELONGS IN A DIFFERENT FILE, and the draft got this
    # wrong. Its seed_rows emitted rule="rejected" into the curated seed — a
    # rule `load_curated` does not accept, so the row was SKIPPED and the
    # rejection did nothing while looking recorded. A curated seed says what a
    # program IS; a rejection says what a candidate is NOT, and the thing that
    # must read it is the candidate GENERATOR, not the membership builder.
    reject_seed_path: str = ""  # "" means rejections go to seed_path
    seed_in_git: bool = False   # ⚠ False is a DEFECT to surface, not a setting
    # ⚠ The ONE exception to the line above: a queue whose decisions are the
    # record in the database itself (plan §5.5, owner decision 3: "the database
    # is the source of truth, no PR to publish"). Its decisions survive a
    # rebuild because nothing rebuilds its tables, and the nightly backups
    # (docs/DB-BACKUPS.md) are what keep them. Declared, never inferred.
    record_in_database: bool = False
    # ⚠⚠ Does an UNREVIEWED candidate sit in the column consumers join on?
    # If False, safety depends on every consumer remembering to filter the tier —
    # and one missed filter publishes an unreviewed match (#146). Surfaced for
    # the same reason as seed_in_git: a review tool that makes decisions cheap
    # must make their blast radius visible.
    safe_by_construction: bool = True
    verbs: typing.Sequence[str] = (ACCEPT, REJECT)

    # ⚠⚠ THE BUTTON LABELS BELONG TO THE QUEUE, and hardcoding them in the view
    # put "Not a program" — program-names' wording — on the reject button of
    # EVERY queue. On org-vendors, where the question is whether a civic
    # organization is the same legal entity as a PASSPort vendor, the answer to
    # "The Nation vs NATION GROUP INC" was offered as "Not a program".
    #
    # ⚠ The default is deliberately GENERIC. A default borrowed from any one
    # queue is how this happened: it reads correctly on the queue it came from
    # and is nonsense everywhere else, which is invisible to whoever wrote it.
    verb_labels: typing.Mapping[str, str] = {}

    # ⚠⚠ THREE OF THE FOUR QUEUES ASK "IS A THE SAME AS B", AND THE ITEM VIEW WAS
    # BUILT FOR THE ONE THAT DOES NOT. `program-names` judges a token, so its
    # layout makes the subject an <h1> and the proposal a small badge beside it —
    # which, on a match queue, renders the two things being COMPARED at wildly
    # different weights, one looking like a title and the other like a tag.
    #
    # A queue that compares two named things declares what to call each side.
    # The view then renders them as a pair; queues that leave this empty keep the
    # single-subject layout, so nothing is guessed from the question text.
    pair_labels: typing.Sequence[str] = ()
    # ⚠⚠ Does this queue accept proposals from the PUBLIC? If so
    # `safe_by_construction` stops being a property to report and becomes an
    # ADMISSION GATE: an anonymous submission must be physically incapable of
    # reaching the column consumers join on, which is the org_vendor_crosswalk
    # pattern (candidate id set, link column NULL). A public queue that is not
    # safe by construction must not be admitted at all — an interface that makes
    # decisions cheap on an unsafe queue is worse than no interface.
    accepts_public: bool = False

    def __init_subclass__(cls, **kw):
        super().__init_subclass__(**kw)
        if getattr(cls, "accepts_public", False) and not getattr(
                cls, "safe_by_construction", False):
            raise TypeError(
                f"{cls.__name__} accepts public proposals but is not safe by "
                f"construction: an unreviewed submission would sit in the column "
                f"consumers join on, so only a tier filter would stand between "
                f"an anonymous claim and a published one (#146)")

    async def fetch(self, conn, limit: int = 50) -> typing.Sequence[Item]:
        raise NotImplementedError

    # How many items the default `item()` reads: what a page could have listed.
    ITEM_LOOKUP = 10000

    async def item(self, conn, item_id: str):
        """ONE listed item as `fetch` would list it now, or None when it is not listed.
        What a decision checks the proposal against (review 2026-11-14 M8). The
        default reads the list; a queue whose `fetch` runs queries PER ITEM overrides
        it to read only this item, so a click never costs the whole queue."""
        return next((i for i in await self.fetch(conn, limit=self.ITEM_LOOKUP)
                     if i.item_id == item_id), None)

    async def on_decision(self, conn, decision: "Decision"):
        """What a decision CHANGES beyond being recorded. Runs inside the same
        transaction as `record()`, so the two land together or not at all.
        Queues whose decisions are exported to a seed change nothing here."""
        return None

    async def submitted_by(self, conn, item_id: str) -> typing.Optional[int]:
        """The person id whose SUBMISSION this item is, or None when no person
        submitted it (a generator's candidate).

        The review router refuses a decision by that same person: nobody decides
        their own contribution (docs/VOLUNTEER-ANNOTATION-PLAN.md §4.2, which
        said the api enforced it while nothing did, until 2026-10-02; and
        docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.6). A queue of people's
        submissions MUST override this."""
        return None

    # A queue listed nowhere (no sidebar, no /queues) whose items, decisions and
    # pages still work: a source merged into another queue (OrgMatchingQueue).
    hidden: bool = False

    def volunteer_item(self, item_id: str) -> bool:
        """May a volunteer see and answer THIS item? Per queue by default
        (open_to_volunteers); a merged queue decides per source."""
        return bool(self.open_to_volunteers)

    def unit_of(self, item) -> str:
        """The Workspace unit (modules/workspaceprojects) this listed item is in:
        what a PROJECT-scoped grant is checked against. The queue's own name,
        unless the item says otherwise (Item.unit)."""
        return getattr(item, "unit", "") or self.name

    async def unit_of_id(self, conn, item_id: str) -> str:
        """The same, from an item id alone (a decision names only the id)."""
        return self.name

    def in_seed(self, item_id: str, verb: str, rows, want=None) -> bool:
        """Does one of these parsed seed `rows` record THIS decision on this item?

        `want`, when given, is the seed rows THIS decision would write (the export's
        `seed_rows`): a queue that overrides this then compares the ANSWER its row
        carries (the supplier id, the verdict, the line...), not only that a row of
        the same kind exists (review 2026-11-14 M6: a reviewer who changed `strong`
        to `no` after the first answer landed was marked exported and never emitted).

        Asked only when the item is gone from the queue (the export's orphans): a
        rebuild that applies the seed makes a decided item drop out of `fetch`, and
        `--mark-exported` must still be able to mark it (2026-10-08: five NYCHA
        decisions could not be marked after the crosswalk was rebuilt). A queue
        whose seed key cannot be read off the item id alone (program-names keys on
        a slug or the subject) says False: its vanished decisions stay orphans,
        loudly, and are never marked on a guess."""
        return False

    def landed_rows(self, item_id: str, verb: str, seen) -> typing.Optional[list]:
        """The seed rows a decision whose item is GONE would have written, built from what
        its decider was shown (`seen`; None for a decision that records nothing), for
        `in_seed(..., want=)`. None: this queue cannot build them, and a landed decision
        is checked by key and kind of answer only."""
        return None

    @staticmethod
    def _answer_is(row, want, cols) -> bool:
        """Does seed `row` carry the answer in columns `cols` that one of the `want`
        rows (what the decision would write) carries? Whitespace-trimmed text."""
        def cell(r, c):
            return str(r[c] if c < len(r) and r[c] is not None else "").strip()
        return any(all(cell(row, c) == cell(w, c) for c in cols) for w in want or ())

    def seed_path_for(self, verb: str, item_id: str = None) -> str:
        """Which seed a decision of this verb (on this item) belongs in."""
        if verb == REJECT and self.reject_seed_path:
            return self.reject_seed_path
        return self.seed_path

    def seed_key(self, item: "Item") -> str:
        """The string to look up in `already_decided()` for this item.

        ⚠⚠ FOUND BY EXERCISING A NEW QUEUE, NOT BY READING THE CODE. The router
        used to compare `item.subject` against the seeded set, which is right
        for a queue whose seed is keyed on the NAME (program-names) and silently
        wrong for one keyed on an ID. org-vendors keys `org_vendor_curated.csv`
        on `org_id` — deliberately, because an org's NAME is editable and its id
        is the join key — so every item would have read as unseeded and a
        reviewer would be re-asked questions the seed already answers.

        Defaults to the subject so no existing queue changes behaviour; the
        queue that knows its seed's key overrides it.
        """
        return (item.subject or "").strip().lower()

    async def already_decided(self, conn) -> typing.AbstractSet[str]:
        """item_ids this queue's SEED already settles.

        ⚠⚠ "DECIDED" HAS TWO SOURCES AND A REVIEW TOOL MUST HONOUR BOTH.
        `review_decision` holds what a reviewer has just chosen and not yet
        exported; the SEED holds what was settled before — including decisions
        made by hand, outside any tool. Measured 2026-08-30: 10 of the 132
        program-name candidates were already curated into
        `program_curated.csv`. A queue that reported 132 undecided would put a
        reviewer through ten questions the project has already answered, and
        invite a contradictory second answer.

        Default empty: a queue that cannot tell says so rather than guessing.
        """
        return frozenset()

    def seed_rows(self, item: Item, decision: Decision) -> typing.Sequence[list]:
        """Serialize ONE decision into the queue's seed CSV row(s).

        ⚠⚠ A REJECTION MUST PRODUCE A ROW, NOT SILENCE. If rejecting writes
        nothing, the next rebuild re-proposes the same candidate and the reviewer
        answers the same 1,796 questions forever. The NYCHA crosswalk already
        solved this with a NO-MATCH marker (`-`), and that precedent is why
        `reject` is a first-class verb here rather than "just don't accept".
        """
        raise NotImplementedError


# ---------------------------------------------------------------------------
# THE STANDARD MATCH QUEUE (owner, 2026-10-08): "is this X the same entity as
# this PASSPort vendor?", the shape every organization-matching job takes.
# ---------------------------------------------------------------------------

class MatchQueue(Queue):
    """One organization-matching SOURCE, on the pattern the org<->vendor
    crosswalk set and the NYCHA crosswalk was brought to (2026-08-28):

      - the builder holds an unreviewed match in `candidate_supplier_id` and
        leaves the column consumers join on (`passport_supplier_id`) NULL, so a
        join can never publish a guess (safe by construction);
      - a decision lands in a version-controlled seed keyed on the item, with
        the supplier id for a YES and `-` (the NO-MATCH marker every builder
        understands) for a NO, so the pair is never proposed again;
      - the seed settles an item, read here so nobody is asked twice.

    A new matching job declares its table and columns and gets the queue, the
    export and the review pages for nothing; OrgMatchingQueue lists it beside
    the others. ⚠ Its builder must follow the first rule, or it is not a
    MatchQueue: `safe_by_construction` is what a volunteer's access rests on.
    """
    verbs = (ACCEPT, REJECT)
    safe_by_construction = True
    seed_in_git = True
    table = ""                    # the crosswalk the builder writes
    key_col = ""                  # the item's id, and the seed's first column
    name_col = ""                 # the organization's name
    candidate_name_col = "vendor_name"   # the candidate PASSPort vendor\'s name
    pending_where = ""            # the builder's own "held for review" predicate
    order_by = "match_score DESC NULLS LAST"
    source_label = ""             # what the merged queue calls this source

    def evidence(self, r) -> tuple:
        return ()

    def subject_of(self, r) -> str:
        return r[self.name_col] or str(r[self.key_col])

    async def in_flight(self, conn) -> typing.List[str]:
        """Source item ids decided in the workspace whose decision the DEPLOYED
        seed (the box's checkout, /app/seed) does not hold yet.

        ⚠ Listed by `fetch` even though the decision already took the row out of
        `pending_where` (it is applied live, curated): a reviewer must be able to
        revisit a decision they just made, and the export builds the seed row
        from the item. Once the seed holds it, the seed settles it and it drops
        out, as before."""
        decided = await source_decisions(conn, self.name)
        if not decided:
            return []
        rows = _seed_rows_of(self.seed_path)
        return sorted(k for k, d in decided.items()
                      if d["verb"] in SEEDING_VERBS and not self.in_seed(k, d["verb"], rows))

    async def fetch(self, conn, limit=50):
        flight = await self.in_flight(conn)
        rows = await conn.fetch(f"""
            SELECT *, candidate_supplier_id AS _candidate
              FROM {self.table}
             WHERE ({self.pending_where}) OR {self.key_col}::text = ANY($2::text[])
             ORDER BY {self.order_by}, {self.key_col}
             LIMIT $1""", limit, flight)
        out = []
        for r in rows:
            score = r["match_score"] or 0
            # ⚠ A row a decision applied live holds an accepted id in the LINK
            # column (and none in the candidate column): it is still the
            # proposal the decision was about. A pending row's link column is
            # NULL by construction, so this never reads a link as a proposal.
            proposal_value = r["_candidate"] or r.get("passport_supplier_id")
            out.append(Item(
                queue=self.name,
                item_id=str(r[self.key_col]),
                subject=self.subject_of(r),
                proposal=r[self.candidate_name_col] or "(no candidate)",
                proposal_value=proposal_value,
                # ⚠ The GENERATOR's self-assessment, never a measurement.
                confidence="medium" if score >= self.medium_at else "low",
                why=self.why(r, score),
                evidence=self.evidence(r) + (
                    Evidence("Supplier id", str(proposal_value or "—"), "code"),)))
        return out

    # ── DECISIONS APPLY LIVE (owner, 2026-10-08) ────────────────────────────
    # A decision used to change nothing until it had travelled export -> PR ->
    # merge -> pull -> the builder (monthly, for NYCHA). It now writes the
    # crosswalk row in the SAME transaction that records it (`record()` calls
    # `apply_live`), and every builder re-applies recorded decisions after its
    # seed (`apply_recorded`), so a rebuild cannot undo one. The seed is still
    # the durable record; this is what makes the decision visible today.
    live_set_sql = ""             # the subclass's SET clause beyond the two id columns

    def _live_key(self, key):
        return key

    async def apply_live(self, conn, decision):
        """Write ONE decision onto the crosswalk row. Returns
        {"applied": bool, "linked": supplier id or None}.

        ⚠ The candidate is never lost: a NO moves it to `candidate_supplier_id`
        (the link column NULL, so no join can publish it); a YES moves it into
        the link column. Either way `coalesce(candidate, link)` is the proposal,
        so a changed mind (YES after NO, or NO after YES) needs nothing else.
        ⚠ A YES on a row with no id at all REFUSES (ValueError, so the caller's
        transaction rolls the recorded decision back too): a curated row with a
        NULL id IS a no-match, and a YES must never be written as one."""
        if decision.verb not in (ACCEPT, REJECT):
            return None
        accept = decision.verb == ACCEPT
        key = self._live_key(decision.item_id)
        note = (decision.note or "").strip() or "reviewed in the workspace (not yet in the seed)"
        # ⚠ BOUND TO WHAT THE DECIDER SAW (review 2026-11-14 M8). A decision carrying a
        # proposal_sig applies only while the row still proposes the supplier it was
        # shown (`seen`); a rebuild that changed the candidate makes it refuse, rather
        # than link a supplier nobody looked at. Unbound (a decision from before
        # 2026-11-14): apply_recorded decides what to do with it, never this.
        bound = bool((getattr(decision, "proposal_sig", "") or "").strip())
        seen = seen_text(getattr(decision, "seen", None)) if bound else None
        row = await conn.fetchrow(f"""
            UPDATE {self.table} SET
                   passport_supplier_id = CASE WHEN $2 THEN coalesce(candidate_supplier_id, passport_supplier_id) END,
                   candidate_supplier_id = CASE WHEN $2 THEN NULL
                                                ELSE coalesce(candidate_supplier_id, passport_supplier_id) END,
                   curated = true, curated_note = $3, derived_at = now(), {self.live_set_sql}
             WHERE {self.key_col} = $1
               AND (NOT $2 OR coalesce(candidate_supplier_id, passport_supplier_id) IS NOT NULL)
               AND (NOT $4 OR coalesce(candidate_supplier_id, passport_supplier_id)::text
                              IS NOT DISTINCT FROM $5::text)
         RETURNING passport_supplier_id""", key, accept, note, bound, seen)
        if row is not None:
            return {"applied": True, "linked": row["passport_supplier_id"]}
        current = await conn.fetchrow(
            f"SELECT coalesce(candidate_supplier_id, passport_supplier_id)::text AS proposed "
            f"FROM {self.table} WHERE {self.key_col} = $1", key)
        exists = current is not None
        if exists and bound and current["proposed"] != seen:
            raise ProposalChanged(
                f"{self.name} {decision.item_id!r}: the proposal changed since you opened it "
                f"(it was supplier {seen or 'none'}, it is now {current['proposed'] or 'none'}); "
                f"reload and decide again")
        if exists and accept:
            raise ValueError(f"{self.name} {decision.item_id!r}: a YES needs the candidate's "
                             f"supplier id, and this row has none")
        # The row is gone (a source change): recorded, applied by nothing yet;
        # the status reports it as not applied rather than pretending.
        return {"applied": False, "linked": None}

    async def live_state(self, conn, keys) -> dict:
        """{item id: (curated, linked, the linked supplier id as text)} for these
        source item ids, one query."""
        if not keys:
            return {}
        rows = await conn.fetch(f"""
            SELECT {self.key_col}::text AS k, curated, passport_supplier_id IS NOT NULL AS linked,
                   passport_supplier_id::text AS link
              FROM {self.table} WHERE {self.key_col}::text = ANY($1::text[])""", list(keys))
        return {r["k"]: (bool(r["curated"]), bool(r["linked"]), r["link"]) for r in rows}

    async def republish(self, conn, item_id=None):
        """Rewrite whatever derived file the links need (default: none)."""
        return None

    medium_at = 0.95

    def why(self, r, score) -> str:
        return f"match, score {score:.3f}"

    def seed_key(self, item):
        return item.item_id.strip().lower()

    async def already_decided(self, conn):
        """item keys the curated seed already settles, links AND rejections.

        ⚠ A rejection in the seed is an id of `-`, and it must count as decided:
        it exists precisely so the pair never returns to the queue."""
        return frozenset(row[0].strip().lower() for row in _seed_rows_of(self.seed_path)
                         if row and row[0].strip())

    def in_seed(self, item_id, verb, rows, want=None):
        # The row keyed on the item, AND the kind of answer: `-` for a NO, an id
        # for a YES. A row saying the opposite is a different decision. With `want`,
        # the supplier id itself: a YES for another supplier is another decision.
        key = (item_id or "").strip().lower()
        for row in rows:
            if row and row[0].strip().lower() == key and len(row) > 1:
                if want:
                    return self._answer_is(row, want, (1,))
                return (row[1].strip() == "-") == (verb == REJECT)
        return False

    def landed_rows(self, item_id, verb, seen):
        # ⚠ A YES bound to the supplier its decider saw LANDED only if the seed's row
        # names THAT supplier (review 2026-11-20 L23): matching key and kind alone marked a
        # YES on supplier B exported when the seed held a YES on A. A NO is always `-`.
        # An unbound YES (recorded before 2026-11-14) says nothing to compare: None, so it
        # is still checked by key and kind.
        if verb == REJECT:
            return [[item_id, "-", ""]]
        shown = seen_text(seen) if verb == ACCEPT else None
        return [[item_id, shown, ""]] if shown else None

    def seed_rows(self, item, decision):
        # ⚠⚠ THE SUPPLIER ID IS THE CANDIDATE COLUMN'S. Reading the link column
        # (empty for every held match) turned a YES into `-`, a recorded NO: the
        # NYCHA queue did exactly that from 2026-08-28, when its builder moved
        # held matches out of the link column, until 2026-10-08.
        if decision.verb == ACCEPT and not item.proposal_value:
            raise ValueError(f"{self.name} {item.item_id!r}: a YES needs the candidate's "
                             f"supplier id, and this item has none")
        # A decision bound to what its decider was shown writes THAT supplier (review
        # 2026-11-20 M16); the export has already refused one whose item now proposes
        # another (export_review_decisions.collect), so the two agree when we get here.
        bound = bool((getattr(decision, "proposal_sig", "") or "").strip())
        shown = seen_text(decision.seen) if bound else None
        if decision.verb == ACCEPT and bound and shown != seen_text(item.proposal_value):
            raise ValueError(f"{self.name} {item.item_id!r}: the YES was decided on supplier "
                             f"{shown or 'none'}, the item now proposes "
                             f"{item.proposal_value or 'none'}")
        sid = "-" if decision.verb == REJECT else str(shown if bound else item.proposal_value)
        return [[item.item_id, sid, decision.note]]


class NychaVendorQueue(MatchQueue):
    name = "nycha-vendors"
    verb_labels = {ACCEPT: "Yes \u2014 same firm",
                   REJECT: "No \u2014 different firms"}
    pair_labels = ("NYCHA vendor", "PASSPort vendor")
    pair_question = "Same firm?"
    question = "Is this NYCHA vendor the same firm as this PASSPort vendor?"
    source_label = "NYCHA vendor"
    # ✅ IN GIT since #320 rescued 214 decisions off the prod box; the builder
    # defaults to this path.
    seed_path = "api/seed/nycha_curated_xwalk.csv"
    # ✅ Safe by construction since 2026-08-28: the builder holds a fuzzy-review
    # match in `candidate_supplier_id` (build_nycha_vendor_crosswalk._DDL). Still
    # NOT open to volunteers (owner, 2026-10-08): reviewers only.
    table = "nycha_vendor_crosswalk"
    key_col = name_col = "nycha_vendor_name"
    candidate_name_col = "passport_vendor_name"
    pending_where = "curated IS NOT TRUE AND confidence = 'fuzzy-review'"
    order_by = "match_score DESC NULLS LAST"
    medium_at = 0.9
    # The builder's curated tier says `curated`/`curated-csv`; a decision
    # applied live says `review-decision` until the seed's row replaces it.
    live_set_sql = "confidence = 'curated', match_source = 'review-decision'"

    async def republish(self, conn, item_id=None):
        """⚠⚠ THE NYCHA PAGES LINK THROUGH A PARQUET FILE, NOT THIS TABLE.
        /oce/nycha/* LEFT JOIN /data/nycha_vendor_crosswalk.parquet, which only
        build_nycha_vendor_crosswalk.py wrote — MONTHLY (oce-refresh-nycha.sh,
        the 8th). So a decision rewrites it here, after the decision commits,
        with the builder's own query and writer (one definition of the file).
        Returns the row count written, or None when there is no local lake."""
        try:
            import build_nycha_vendor_crosswalk as bx
        except ImportError:                             # pragma: no cover
            return None
        path = bx.parquet_path()
        if not path:
            return None
        rows = await conn.fetch(bx.PARQUET_SQL)
        pairs = [(r["nycha_vendor_name"], r["passport_supplier_id"]) for r in rows]
        try:
            from modules.duckpool import to_duckdb_thread
        except ImportError:                             # pragma: no cover
            from duckpool import to_duckdb_thread
        await to_duckdb_thread(bx.write_parquet, pairs, path)
        return len(pairs)

    def why(self, r, score):
        return f"{r['confidence']} match, score {score:.3f}"

    def evidence(self, r):
        return (Evidence("NYCHA name", r["nycha_vendor_name"]),
                Evidence("PASSPort name", r["passport_vendor_name"] or "—"),
                Evidence("Score", f"{r['match_score'] or 0:.3f}", "number"))


# ---------------------------------------------------------------------------
# QUEUE 2 — a CLASSIFICATION, where AMEND is the useful verb.
# ---------------------------------------------------------------------------

class ProgramNameQueue(Queue):
    name = "program-names"
    open_to_volunteers = True    # decision 10: safe by construction, opens first
    # ⚠ Its existing wording, kept verbatim — this queue is where "Not a program"
    # is correct, and it is the only one.
    verb_labels = {ACCEPT: "Accept", REJECT: "Not a program",
                   AMEND: "Amend to the kind above"}
    question = "Is this token the name of a program or system the City runs?"
    amend_label = "Kind"

    @property
    def amend_values(self):
        # The classifier's own kinds, in its order: the one owner (a typed list
        # once omitted three of the nine).
        try:
            from build_program_name_candidates import KINDS
        except ImportError:                             # pragma: no cover
            return ()
        return tuple(KINDS)
    seed_path = "api/seed/program_curated.csv"
    # ⚠ Read by `build_program_name_candidates`, which EXCLUDES these names from
    # the candidate list. That is what makes a rejection stick: the membership
    # builder has no use for one, and without a reader the file would be the
    # "seed nothing reads" defect this repo has already paid for.
    reject_seed_path = "api/seed/program_name_rejected.csv"
    seed_in_git = True
    # ⚠ AMEND matters here in a way it does not for a match: the common correction
    # is not "wrong" but "wrong KIND" — a `system` that is really a `vehicle`.
    # Collapsing that to reject would discard the reviewer's actual finding.
    verbs = (ACCEPT, REJECT, AMEND)

    async def _title_rows(self, conn, titles):
        """{title: /procurement/contract/<ctr_id>} for titles that resolve to ONE
        contract.

        ⚠ ONE QUERY FOR THE WHOLE PAGE, not one per item: this runs for every
        candidate on the list view, and 132 round trips to decorate evidence
        would be a self-inflicted N+1 on a page that already works.

        ⚠⚠ AN AMBIGUOUS TITLE IS LEFT UNLINKED, deliberately. `contracts` holds
        one row per AMENDMENT and each carries its own `ctr_id`, so a repeated
        title has several. Linking to an arbitrary one of them sends a reviewer
        to a contract that is not the one the evidence meant — the DOS-crosswalk
        rule, where an ambiguous name stays unlinked rather than resolving to a
        guess. Measured on the NG911 set: 126 distinct titles, 0 ambiguous, so
        this costs nothing today and cannot mislead later.
        """
        if not titles:
            return {}
        try:
            rows = await conn.fetch(
                """SELECT contract_title,
                          min(ctr_id::text)          AS ctr,
                          count(DISTINCT ctr_id)     AS n,
                          min(agency)                AS agency,
                          min(contract_id)           AS contract_id,
                          max(start_date)            AS start_date,
                          max(end_date)              AS end_date,
                          max(coalesce(current_amount, award_amount, 0)) AS amount
                     FROM contracts
                    WHERE contract_title = ANY($1::text[])
                      AND ctr_id IS NOT NULL
                    GROUP BY contract_title""", list(titles))
        except Exception:                               # noqa: BLE001
            # ⚠ WARNING, not an error: the panel degrades to plain titles, which
            # is what it was before this existed. A missing link must not cost a
            # reviewer the evidence itself.
            return {}
        out = {}
        for r in rows:
            if r["n"] != 1:
                continue                    # ambiguous — see the docstring
            amount = float(r["amount"] or 0)
            # ⚠⚠ A CEILING IS NOT SPEND. A master agreement's figure is headroom
            # agencies buy against, drawn down under other ids — #261/#294/#301,
            # the same defect found three times. The row says WHICH, and the two
            # are never added, because a reviewer eyeballing a column of numbers
            # would otherwise read a $400M undrawn ceiling as money spent.
            master = contractkind.is_master(r["contract_id"])
            start = str(r["start_date"] or "")[:10]
            end = str(r["end_date"] or "")[:10]
            # ⚠ Composed server-side so the view stays dumb, and with a plain
            # ASCII hyphen rather than an en dash — these pages follow the
            # repo's ASCII rule (#66), and an entity would trip the
            # entity-free guard other views carry.
            term = f"{start} - {end}" if (start and end) else (start or end)
            out[r["contract_title"]] = {
                "href": f"/procurement/contract/{r['ctr']}",
                "agency": r["agency"] or "",
                "start": start,
                "end": end,
                "term": term,
                "amount": amount,
                "is_ceiling": master,
            }
        return out

    async def fetch(self, conn, limit=50):
        rows = await conn.fetch("""
            SELECT name_key, display, kind, confidence, why, examples,
                   n_contracts, n_vendors, n_agencies, total_value
              FROM program_name_candidates
             WHERE is_program IS TRUE
             ORDER BY total_value DESC, name_key
             LIMIT $1""", limit)
        wanted = set()
        for r in rows:
            for t in (r["examples"] or "").split(" | ")[:5]:
                if t.strip():
                    wanted.add(t.strip())
        links = await self._title_rows(conn, wanted)
        out = []
        for r in rows:
            ev = [Evidence("contracts", str(r["n_contracts"]), "number"),
                  Evidence("vendors", str(r["n_vendors"]), "number"),
                  Evidence("agencies", str(r["n_agencies"]), "number"),
                  Evidence("value", f"${(r['total_value'] or 0)/1e6:,.1f}M", "money")]
            recs = []
            for t in (r["examples"] or "").split(" | ")[:5]:
                t = t.strip()
                if not t:
                    continue
                row = dict(links.get(t) or {})
                row["title"] = t
                recs.append(row)
            out.append(Item(
                queue=self.name, item_id=r["name_key"], subject=r["display"],
                proposal=r["kind"] or "unclear", proposal_value=r["kind"],
                confidence=r["confidence"] or "none", why=r["why"] or "",
                evidence=tuple(ev),
                records=tuple(recs),
                record_columns=(("title", "Contract", "left"),
                                ("agency", "Agency", "left"),
                                ("term", "Term", "left"),
                                ("amount", "Amount", "right")),
                # ⚠ Says it is a SAMPLE. The extractor stores up to 5 examples,
                # and a table of five under a heading reading "contracts it
                # matched" would imply the name matched five.
                records_note="Up to five examples of the contracts this name "
                             "matched, not the full set."))
        return out

    async def already_decided(self, conn):
        """Names whose token rule is already in the curated seed.

        ⚠ Matched on the TOKEN value, not the slug, and that is exact rather
        than lucky: `seed_rows` below writes the token as the lowercased name,
        so `ACCESS HRA` -> `access hra` is the same string on both sides. Slugs
        are not (`access-hra`), and a fuzzy name match would be a guess.
        """
        try:
            from build_program_groups import load_curated
        except ImportError:                             # pragma: no cover
            return frozenset()
        tokens = set()
        for p in load_curated().values():
            tokens.update(t.strip().lower() for t in p.get("tokens", []) if t.strip())
        return frozenset(tokens)

    def seed_rows(self, item, decision):
        # ⚠ A program row is a RULE that generates membership, not a link — so an
        # accepted name becomes a `token` rule. This is why serialization belongs
        # to the queue: the NYCHA row above is a pair, and this is a rule.
        slug = item.item_id.lower()
        if decision.verb == REJECT:
            # ⚠⚠ A DIFFERENT FILE AND A DIFFERENT SHAPE. This used to emit
            # rule="rejected" into the curated seed, which `load_curated`
            # refuses — so the row was skipped and the rejection did nothing
            # while looking recorded. It now goes to reject_seed_path, whose
            # columns are (name, reason, decided_by), and the candidate builder
            # reads it. Same reasoning as the NYCHA NO-MATCH marker: a rejection
            # recorded as silence comes back every rebuild.
            return [[item.subject,
                     decision.note or "not the name of a program or system",
                     decision.actor]]
        kind = decision.value if decision.verb == AMEND else item.proposal_value
        return [[slug, item.subject, "token", item.item_id.lower(),
                 decision.note or f"kind={kind}"]]


# ---------------------------------------------------------------------------
# QUEUE 3 — a MATCH decision: the pattern MatchQueue standardizes.
# ---------------------------------------------------------------------------

class OrgVendorQueue(MatchQueue):
    name = "org-vendors"
    open_to_volunteers = True    # decision 10: safe by construction, opens first
    question = "Is this civic organization the same entity as this PASSPort vendor?"
    verb_labels = {ACCEPT: "Yes \u2014 same entity",
                   REJECT: "No \u2014 different entities"}
    pair_labels = ("Civic organization", "PASSPort vendor")
    pair_question = "Same entity?"
    source_label = "Org register"
    seed_path = "api/seed/org_vendor_curated.csv"
    # ⭐ The table MatchQueue is modelled on: an unreviewed match sits in
    # `candidate_supplier_id` while `passport_supplier_id` stays NULL, so a join
    # CANNOT publish a guess. `routers/oce.py`'s vendor-profile reverse lookup runs
    # `WHERE passport_supplier_id = $1` with NO tier filter and is correct anyway.
    # ⚠ The seed is keyed on org_id, not the org name: a name is editable
    # (display_name exists precisely because renaming one breaks joins) and the
    # id is what the builder writes.
    table = "org_vendor_crosswalk"
    key_col, name_col = "org_id", "org_name"
    # ⚠ `curated IS NOT TRUE`: a NO applied live keeps the candidate (so a
    # changed mind can still say YES), and must not read as awaiting review.
    pending_where = ("candidate_supplier_id IS NOT NULL AND passport_supplier_id IS NULL "
                     "AND curated IS NOT TRUE")
    order_by = "match_score DESC NULLS LAST, org_name"
    # The builder's own tiers for a human YES / NO (LINK_TIERS has `curated`).
    live_set_sql = "match_tier = CASE WHEN $2 THEN 'curated' ELSE 'rejected' END"

    def _live_key(self, key):
        try:
            return int(str(key).strip())
        except ValueError:
            raise ValueError(f"org-vendors items are org ids, not {key!r}")

    def why(self, r, score):
        return f"{r['match_tier']} match, score {score:.3f}"

    def evidence(self, r):
        return (Evidence("Org name", r["org_name"] or "—"),
                Evidence("Name the match used", r["matched_variant"] or "—"),
                Evidence("PASSPort vendor", r["vendor_name"] or "—"),
                Evidence("Match tier", r["match_tier"] or "—"),
                Evidence("Score", f"{r['match_score'] or 0:.3f}", "number"),
                Evidence("Org page", f"/o/{r['org_id']}", "link", f"/o/{r['org_id']}"))


class OrgMatchingQueue(Queue):
    """Organization matching (owner, 2026-10-08): ONE queue over every
    MatchQueue source, so a new matching job joins it rather than adding a menu
    item. Each item keeps its source's evidence and lands in its source's seed;
    its id is `<source>:<source item id>`.

    ⚠⚠ ACCESS IS PER SOURCE, NOT PER QUEUE. Volunteers may answer an org-register
    item (open_to_volunteers) and never a NYCHA one (reviewers only):
    `volunteer_item()` is what the router checks for every item a volunteer is
    shown or answers.

    ⚠ The sources stay registered under their own names (`hidden`): their past
    decisions, history and links are recorded under those names, and their
    pages stay reachable. A decision recorded under a source's name that is not
    exported yet still settles the item here.
    """
    name = "org-matching"
    question = "Is this organization the same entity as this PASSPort vendor?"
    open_to_volunteers = True      # per item: see volunteer_item()
    verbs = (ACCEPT, REJECT)
    verb_labels = {ACCEPT: "Yes \u2014 same entity", REJECT: "No \u2014 different entities"}
    pair_labels = ("Organization", "PASSPort vendor")
    pair_question = "Same entity?"
    seed_in_git = True
    safe_by_construction = True

    def __init__(self, sources=None):
        self.sources = {s.name: s for s in (sources or (NychaVendorQueue(), OrgVendorQueue()))}
        assert all(isinstance(s, MatchQueue) for s in self.sources.values())
        self.seed_path = " + ".join(s.seed_path for s in self.sources.values())

    def split(self, item_id: str):
        """(source queue, the source's own item id) for a merged item id."""
        src, _, rest = (item_id or "").partition(":")
        q = self.sources.get(src)
        if q is None or not rest:
            raise ValueError(f"{item_id!r} names no source of {self.name}")
        return q, rest

    def volunteer_item(self, item_id: str) -> bool:
        try:
            return bool(self.split(item_id)[0].open_to_volunteers)
        except ValueError:
            return False

    async def fetch(self, conn, limit=50):
        out = []
        for q in self.sources.values():
            for i in await q.fetch(conn, limit=limit):
                out.append(dataclasses.replace(
                    i, queue=self.name, item_id=f"{q.name}:{i.item_id}",
                    evidence=(Evidence("Source", q.source_label),) + tuple(i.evidence)))
        return out[:limit]

    async def item(self, conn, item_id):
        """Only the item's own source is read."""
        try:
            q, rest = self.split(item_id)
        except ValueError:
            return None
        i = await q.item(conn, rest)
        return None if i is None else dataclasses.replace(
            i, queue=self.name, item_id=f"{q.name}:{i.item_id}",
            evidence=(Evidence("Source", q.source_label),) + tuple(i.evidence))

    def _source_item(self, item):
        q, rest = self.split(item.item_id)
        return q, dataclasses.replace(item, queue=q.name, item_id=rest)

    def seed_key(self, item):
        q, src_item = self._source_item(item)
        return f"{q.name}:{q.seed_key(src_item)}"

    async def already_decided(self, conn):
        out = set()
        for q in self.sources.values():
            out |= {f"{q.name}:{k}" for k in await q.already_decided(conn)}
            # recorded under the source's own name and not exported yet
            out |= {f"{q.name}:{k.strip().lower()}" for k in await decisions_for(conn, q.name)}
        return frozenset(out)

    def seed_path_for(self, verb, item_id=None):
        if item_id is None:
            return self.seed_path
        return self.split(item_id)[0].seed_path_for(verb)

    def in_seed(self, item_id, verb, rows, want=None):
        try:
            q, rest = self.split(item_id)
        except ValueError:
            return False
        return q.in_seed(rest, verb, rows, want)

    def landed_rows(self, item_id, verb, seen):
        try:
            q, rest = self.split(item_id)
        except ValueError:
            return None
        return q.landed_rows(rest, verb, seen)

    def seed_rows(self, item, decision):
        q, src_item = self._source_item(item)
        return q.seed_rows(src_item, dataclasses.replace(decision, item_id=src_item.item_id))

    async def apply_live(self, conn, decision):
        q, rest = self.split(decision.item_id)
        return await q.apply_live(conn, dataclasses.replace(decision, item_id=rest))

    async def republish(self, conn, item_id=None):
        """The derived files the links of THIS item's source need (all sources
        when no item is named)."""
        if item_id is not None:
            return {self.split(item_id)[0].name: await self.split(item_id)[0].republish(conn)}
        return {q.name: await q.republish(conn) for q in self.sources.values()}


# ---------------------------------------------------------------------------
# QUEUE 4 — a JUDGEMENT about a substitute, where the rejection is a FINDING.
# ---------------------------------------------------------------------------

class LicenseReplacementQueue(Queue):
    """Is this open-source product a viable replacement for this licensed product?

    ⭐ ONE ITEM PER ASSESSMENT UNIT (owner ruling 5, docs/OPPORTUNITIES-PLAN.md §2;
    modules/assessmentunit): a PRODUCT LINE when its publisher has more than one, else the
    PUBLISHER. Item id = the unit's name (the line's, or the publisher's), which is also the
    first column of its seed row. Splunk and Webex are two questions though Cisco publishes
    both; one answer about "Cisco" would have covered both and neither.

    ⭐ DECISIONS APPLY LIVE (owner, 2026-10-21; the MatchQueue / classification-cases
    pattern): `apply_live` writes the curated row (source 'workspace') in the transaction
    that records the decision, so the Products pages show it on their next build of the
    payload, and the daily seed PR carries the seed row into git. The nightly build keeps a
    workspace row until the seed decides its unit (build_license_procurement.py).

    ⭐ OPEN TO VOLUNTEERS (owner ruling 3): anyone signed in may answer; the answer waits in
    Data answers for a moderator, except from a person the project trusts, whose answer is
    the decision at once and is spot-checked (the existing trust model)."""
    name = "license-replacements"
    open_to_volunteers = True
    verb_labels = {ACCEPT: "Yes — viable replacement",
                   REJECT: "No — not a replacement",
                   AMEND: "Amend to the candidate above"}
    pair_labels = ("Licensed product", "Open-source candidate")
    pair_question = "A replacement?"
    question = ("Is this open-source product a viable replacement for the "
                "licensed product the City buys?")
    # AMEND here corrects the CONFIDENCE (see `verbs` below): the values the
    # curated seed uses. `none` is what a rejection writes, so it is not one.
    amend_label = "Confidence"
    amend_values = ("strong", "partial", "adjacent")
    seed_path = "api/seed/license_replacement_candidates.csv"
    seed_in_git = True
    # ⚠⚠ FALSE, and measured: `routers/licenses.py` selects this table
    # `WHERE tier = 'curated'`, so an unreviewed row sits in the same
    # `candidate` column consumers read and only the tier filter separates a
    # guess from a published claim about a named City product (#146). Reported
    # rather than fixed here: adding a candidate column is a builder change.
    safe_by_construction = False
    # ⚠ AMEND matters here for the same reason it does for program names: the
    # common correction is not "wrong product" but "wrong CONFIDENCE" — a
    # `strong` that is really `partial`. Collapsing that into reject would
    # discard the reviewer's actual finding and lose a real substitute.
    verbs = (ACCEPT, REJECT, AMEND)
    TABLE = "license_replacement_candidate"

    @staticmethod
    def _unit_of(r) -> str:
        """The unit's name for a RESOLVED row (assessmentunit.resolved_sql)."""
        return r["product_line"] if r["unit_state"] == au.LINE else r["publisher"]

    async def _rendered(self, conn, where):
        if not await conn.fetchval(f"SELECT to_regclass('public.{self.TABLE}') IS NOT NULL"):
            return []
        return await conn.fetch(au.rendered_sql(self.TABLE, where)
                                + " ORDER BY publisher, product_line, candidate, tier")

    async def _decided_units(self, conn) -> set:
        """Folded names of the units a reviewed row already answers (seed or Workspace)."""
        return {au.fold(self._unit_of(r)) for r in await self._rendered(conn, "a.tier = 'curated'")}

    # ── two kinds of item ─────────────────────────────────────────────────────
    # A CATALOGUE item: one per unit with no reviewed answer, item id = the unit's name,
    #   decided into license_replacement_candidates.csv (its first column = the unit).
    # A SUGGESTION item (assessmentunit.suggest_candidate, steps 3-4 "Add to this entry"):
    #   one per (unit, candidate) a person suggested, item id = "<unit>|<candidate>",
    #   listed even when the unit already has reviewed answers (it adds one), decided into
    #   license_replacement_suggestions.csv, keyed on that id, so the export never refuses
    #   it for a unit the main seed already names. A rejected suggestion is kept as tier
    #   'rejected' (rendered nowhere) so it is never asked again.
    SUGGEST_SEP = "|"
    extra_seed_paths = (au.SUGGEST_SEED,)     # the daily seed PR carries it too

    @classmethod
    def _is_suggestion(cls, item_id) -> bool:
        return cls.SUGGEST_SEP in (item_id or "")

    def seed_path_for(self, verb, item_id=None):
        return au.SUGGEST_SEED if self._is_suggestion(item_id) else self.seed_path

    async def _proposals(self, conn) -> dict:
        """{item id: its proposal row (resolved)}: the catalogue's one per unit, and every
        person's suggestion."""
        out = {}
        for r in await self._rendered(conn, f"a.tier IN ('auto', '{au.SUGGESTED}')"):
            unit = self._unit_of(r)
            if r["tier"] == au.SUGGESTED:
                out[f"{unit}{self.SUGGEST_SEP}{r['candidate']}"] = r
            else:
                out.setdefault(unit, r)
        return out

    async def submitted_by(self, conn, item_id):
        """The person whose SUGGESTION this item is (nobody decides their own), or None
        for the catalogue's proposal."""
        if not self._is_suggestion(item_id):
            return None
        r = (await self._proposals(conn)).get(item_id)
        src = (r["source"] or "") if r is not None else ""
        return int(src[7:]) if src.startswith("person:") and src[7:].isdigit() else None

    async def fetch(self, conn, limit=50):
        # ⚠⚠ NOT `tier <> 'curated'`. A catalogue proposal for a unit that ALREADY has a
        # reviewed answer is the pass re-proposing what a human settled (measured
        # 2026-08-31: 33 of 74 auto rows), so it is not listed. An item decided HERE stays
        # listed, as decided, so a reviewer can revisit it and the export can build its
        # seed row (every queue's convention).
        props = await self._proposals(conn)
        decided = await self._decided_units(conn)
        judged = {(au.fold(self._unit_of(r)), au.fold(r["candidate"])) for r in
                  await self._rendered(conn, "a.tier IN ('curated', 'rejected')")}
        mine = {k.strip().lower() for k in await decisions_for(conn, self.name)}
        rows = []
        for iid, r in props.items():
            if iid.strip().lower() in mine:
                rows.append((iid, r))
            elif self._is_suggestion(iid):
                if (au.fold(self._unit_of(r)), au.fold(r["candidate"])) not in judged:
                    rows.append((iid, r))
            elif au.fold(iid) not in decided:
                rows.append((iid, r))
        rows.sort(key=lambda t: (t[1]["tier"] != au.SUGGESTED, -(t[1]["gov_adopters"] or 0),
                                 t[1]["publisher"], t[1]["product_line"], t[0]))
        out = []
        for iid, r in rows[:limit]:
            adopters = r["gov_adopters"]
            unit = self._unit_of(r)
            line_unit = r["unit_state"] == au.LINE
            suggested = r["tier"] == au.SUGGESTED
            out.append(Item(
                queue=self.name,
                item_id=iid,
                subject=(f"{unit} ({r['publisher']})" if line_unit else unit),
                proposal=r["candidate"] or "(no replacement found)",
                proposal_value=r["confidence"],
                confidence=("high" if r["confidence"] == "strong"
                            else "medium" if r["confidence"] == "partial"
                            else "low"),
                why=r["why"] or "",
                evidence=(
                    Evidence("Licensed product", unit),
                    Evidence("Publisher", r["publisher"] or "—"),
                    # ⭐ Owner ruling 5: which unit the answer is filed under, said in words
                    # (the code beside it is what the seed row records).
                    Evidence("Filed under",
                             (f"the product line {unit} ({r['publisher']} has "
                              f"{r['n_lines']} product lines)") if line_unit
                             else f"the publisher {unit} (one product line)"),
                    Evidence("Assessment unit", au.LINE if line_unit else au.PUBLISHER, "code"),
                    Evidence("Product line", r["product_line"] or "—"),
                    Evidence("Proposed replacement", r["candidate"] or "—"),
                    Evidence("Kind", r["candidate_kind"] or "—"),
                    Evidence("Catalogue confidence", r["confidence"] or "—"),
                    Evidence("Open-source licence", r["licence"] or "—"),
                    # ⚠ The catalogue's strongest signal, and the one the OSS
                    # work already leans on: QGIS won on 69 government
                    # adopters. Shown as a number so it cannot read as a rank.
                    Evidence("Government adopters",
                             "—" if adopters is None else str(adopters), "number"),
                    Evidence("Source", r["url"] or "—", "link", r["url"] or ""),
                    Evidence("Proposed by", "a person (a suggestion)" if suggested
                             else "the govoss.cat catalogue match"),
                ),
                proposed_by=PUBLIC if suggested and r["url"] else GENERATOR,
                source_url=r["url"] or ""))
        return out

    def seed_key(self, item):
        return (item.item_id or "").strip().lower()

    async def already_decided(self, conn):
        """Item ids the seeds already answer: units in the candidates seed (its first
        column), "<unit>|<candidate>" in the suggestions seed.

        ⚠ A catalogue item is keyed on the UNIT, not the candidate, and that is
        deliberate: a unit with a curated answer is settled whatever the auto pass now
        proposes for it.

        ⚠ An empty `candidate` with confidence `none` is a curated answer too —
        somebody looked and found no substitute. That is a FINDING, and the
        Products page gives it its own band rather than hiding it, so it must
        count as decided here as well.
        """
        settled = set()
        for path in (self.seed_path, au.SUGGEST_SEED):
            for row in _seed_rows_of(path):
                if row and row[0].strip() and row[0].strip().lower() not in ("unit", "case"):
                    settled.add(row[0].strip().lower())
        return frozenset(settled)

    def in_seed(self, item_id, verb, rows, want=None):
        # The item AND the kind of answer: for a catalogue item an empty candidate (`none`)
        # is a NO and a named one a YES or an amend; for a suggestion `rejected` is the NO.
        # With `want`, the answer itself: the candidate and its confidence.
        key = (item_id or "").strip().lower()
        for row in rows:
            if row and row[0].strip().lower() == key and len(row) > 6:
                if want:
                    if self._answer_is(row, want, (4, 6)):
                        return True
                    continue
                no = (row[6].strip() == au.REJECTED) if self._is_suggestion(item_id) \
                    else not row[4].strip()
                if no == (verb == REJECT):
                    return True
        return False

    @staticmethod
    def _ev(item):
        ev = {e.label: e.value for e in item.evidence}

        def _val(label):
            v = ev.get(label, "")
            return "" if v == "—" else v
        return _val

    def seed_rows(self, item, decision):
        """ONE row of license_replacement_candidates.csv (a catalogue item) or of
        license_replacement_suggestions.csv (a suggestion; first column its item id):
        unit, unit_kind, publisher, product_line, candidate, candidate_kind, confidence,
        licence, gov_adopters, url, why."""
        _val = self._ev(item)
        head = [item.item_id, _val("Assessment unit") or au.PUBLISHER,
                _val("Publisher"), _val("Product line")]
        if decision.verb == REJECT and self._is_suggestion(item.item_id):
            return [head + [_val("Proposed replacement"), _val("Kind") or "oss-replacement",
                            au.REJECTED, _val("Open-source licence"), "", _val("Source"),
                            decision.note or "reviewed: not a replacement"]]
        if decision.verb == REJECT:
            # ⚠⚠ A REJECTION IS A ROW IN THE SAME SEED, NOT A SEPARATE FILE and
            # NOT SILENCE. Eight curated rows already carry an empty candidate
            # with confidence `none` — "somebody looked and found nothing" — and
            # the Products page renders them in their own band, because knowing
            # a product has no substitute is a finding. The KIND is kept, as
            # those rows keep theirs (`hosting-alt`), so the row still says what
            # kind of question was asked.
            return [head + ["", _val("Kind") or "oss-replacement",
                            "none", "", "", "",
                            decision.note or "reviewed: no viable replacement found"]]

        confidence = decision.value if decision.verb == AMEND else _val(
            "Catalogue confidence")
        return [head + [_val("Proposed replacement"),
                        _val("Kind") or "oss-replacement", confidence,
                        _val("Open-source licence"), _val("Government adopters"),
                        _val("Source"), decision.note or item.why]]

    async def apply_live(self, conn, decision):
        """Write ONE decision as a reviewed row (source 'workspace'), replacing any earlier
        Workspace answer to the same item. Returns {"applied": bool, ...}.

        ⚠ Refuses (ValueError, so the recorded decision rolls back with it) an id that is
        not an item of this queue: a curated row for a product nobody proposed anything for
        would bypass the queue. ⚠ Never overwrites a SEED row (the conflict clause)."""
        if decision.verb not in (ACCEPT, REJECT, AMEND):
            return None
        r = (await self._proposals(conn)).get(decision.item_id)
        if r is None:
            raise ValueError(f"{decision.item_id!r} is not a product line or publisher with a "
                             f"proposal in this queue")
        kind = au.LINE if r["unit_state"] == au.LINE else au.PUBLISHER
        suggestion = self._is_suggestion(decision.item_id)
        reject = decision.verb == REJECT
        confidence = (au.REJECTED if reject and suggestion else "none" if reject else
                      str(decision.value) if decision.verb == AMEND else r["confidence"])
        if not reject and confidence not in self.amend_values:
            raise ValueError(f"confidence {confidence!r} is not one of {self.amend_values}")
        tier = "rejected" if reject and suggestion else "curated"
        keep_candidate = suggestion or not reject
        note = (decision.note or "").strip() or (
            "reviewed: not a replacement" if reject and suggestion
            else "reviewed: no viable replacement found" if reject
            else (r["why"] or "reviewed in the Workspace"))
        if suggestion:
            await conn.execute(
                f"DELETE FROM {self.TABLE} WHERE tier IN ('curated', 'rejected') AND source = 'workspace' "
                f"AND family = $1 AND product_line = $2 AND candidate = $3",
                r["publisher"], r["product_line"], r["candidate"])
        else:
            # A catalogue decision answers the UNIT: an earlier Workspace answer to the
            # unit (not a suggestion's row) is replaced.
            await conn.execute(
                f"DELETE FROM {self.TABLE} WHERE tier = 'curated' AND source = 'workspace' "
                f"AND family = $1 AND product_line = $2 AND (candidate = $3 OR candidate = '')",
                r["publisher"], r["product_line"], r["candidate"] or "")
        row = await conn.fetchrow(
            f"""INSERT INTO {self.TABLE}
                   (family, candidate, candidate_kind, confidence, licence, gov_adopters, url,
                    why, tier, product_line, unit_kind, source)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $11, $9, $10, 'workspace')
               ON CONFLICT (family, product_line, candidate, tier) DO UPDATE
                  SET candidate_kind = EXCLUDED.candidate_kind, confidence = EXCLUDED.confidence,
                      licence = EXCLUDED.licence, gov_adopters = EXCLUDED.gov_adopters,
                      url = EXCLUDED.url, why = EXCLUDED.why, unit_kind = EXCLUDED.unit_kind
                WHERE {self.TABLE}.source = 'workspace'
            RETURNING candidate""",
            r["publisher"], (r["candidate"] or "") if keep_candidate else "",
            r["candidate_kind"] or "oss-replacement", confidence,
            (r["licence"] or "") if keep_candidate else "",
            r["gov_adopters"] if keep_candidate and not reject else None,
            (r["url"] or "") if keep_candidate else "", note, r["product_line"], kind, tier)
        shown = row is not None and tier == "curated"
        return {"applied": row is not None, "target": self.TABLE, "unit": kind,
                "publisher": r["publisher"], "product_line": r["product_line"],
                # the Products payload is cached: the router clears it (as for the
                # classification cases)
                "refresh_digital_reform": shown, "refresh_licenses": shown}

    async def live_holds(self, conn, decisions) -> dict:
        """{item id: a reviewed row of the kind this decision gives is live for it}."""
        if not decisions:
            return {}
        rows = await self._rendered(conn, "a.tier IN ('curated', 'rejected')")
        have, pair = {}, {}
        for r in rows:
            u = self._unit_of(r)
            if r["tier"] == "curated":
                have.setdefault(u, set()).add(bool((r["candidate"] or "").strip()))
            pair[f"{u}{self.SUGGEST_SEP}{r['candidate']}"] = r["tier"]
        out = {}
        for iid, d in decisions.items():
            if self._is_suggestion(iid):
                out[iid] = pair.get(iid) == ("rejected" if d["verb"] == REJECT else "curated")
            else:
                out[iid] = ((False in have.get(iid, set())) if d["verb"] == REJECT
                            else (True in have.get(iid, set())))
        return out


class AiCodingQueue(Queue):
    """Confirm or correct the classifier's AI-coding assessment of a unit (owner rulings 2,
    3, 5; classify_ai_coding.py proposes, tier 'ai'). One item per unit (a product line of
    a publisher with several, else the publisher) with an AI proposal and no reviewed
    answer. A decision APPLIES LIVE as the unit's reviewed row (tier 'curated', source
    'workspace') and lands in api/seed/ai_coding_assessment_curated.csv through the daily
    seed PR; build_license_procurement.py reloads that seed nightly. Open to volunteers:
    moderated, or counted at once for a person the project trusts (spot-checked)."""
    name = "ai-coding"
    question = ("Could a small City team build and maintain this with AI coding tools (forms, "
                "case tracking, dashboards, simple workflows; not a platform or a regulated "
                "system of record), including by customising an open-source alternative?")
    open_to_volunteers = True
    verbs = (ACCEPT, AMEND)
    verb_labels = {ACCEPT: "The AI's assessment is right",
                   AMEND: "Correct it to the assessment chosen above"}
    amend_label = "Assessment"
    AMENDS = {"strong: build fresh": ("strong", "build-fresh"),
              "strong: customise an open-source base": ("strong", "customise-open-source"),
              "possible: build fresh": ("possible", "build-fresh"),
              "possible: customise an open-source base": ("possible", "customise-open-source"),
              "no: not an AI-coding opportunity": ("no", "")}
    amend_values = tuple(AMENDS)
    seed_path = au.AI_SEED
    seed_in_git = True
    # ✅ An unreviewed proposal sits in its own tier, and readers prefer the reviewed row;
    # an AI value is shown, marked AI, by ruling 1, never as reviewed.
    safe_by_construction = True
    records_label = "What the classifier read"
    TABLE = au.AI_TABLE

    @staticmethod
    def _unit_of(r):
        return r["product_line"] if r["unit_state"] == au.LINE else r["publisher"]

    async def _rows(self, conn, tier):
        if not await conn.fetchval(f"SELECT to_regclass('public.{self.TABLE}') IS NOT NULL"):
            return {}
        out = {}
        for r in await conn.fetch(au.rendered_sql(self.TABLE, f"a.tier = '{tier}'")
                                  + " ORDER BY publisher, product_line"):
            out.setdefault(self._unit_of(r), r)
        return out

    async def fetch(self, conn, limit=50):
        ai = await self._rows(conn, "ai")
        reviewed = {au.fold(u) for u in await self._rows(conn, "curated")}
        mine = {k.strip().lower() for k in await decisions_for(conn, self.name)}
        # strongest proposals first: a confirmed opportunity is what the list needs most
        order = {"strong": 0, "possible": 1, "no": 2}
        rows = [(u, r) for u, r in ai.items() if au.fold(u) not in reviewed or u.strip().lower() in mine]
        rows.sort(key=lambda t: (order.get(t[1]["verdict"], 3), t[1]["publisher"], t[0]))
        rows = rows[:limit]
        # ⚠ Every unit's candidates in ONE batch, never one candidates_for per unit: the
        # sidebar and /my count this queue on every render (883 units: 3.3 s → one batch).
        best = await au.candidates_for_many(conn, [self._lookup_of(r) for _, r in rows])
        return [self._item_of(unit, r, b) for (unit, r), b in zip(rows, best)]

    async def item(self, conn, item_id):
        """One unit: its AI row and its candidates_for (fetch reads them all in one batch)."""
        r = (await self._rows(conn, "ai")).get(item_id)
        if r is None:
            return None
        reviewed = {au.fold(u) for u in await self._rows(conn, "curated")}
        if au.fold(item_id) in reviewed and item_id.strip().lower() not in {
                k.strip().lower() for k in await decisions_for(conn, self.name)}:
            return None
        return self._item_of(item_id, r, await au.candidates_for(conn, *self._lookup_of(r)))

    @staticmethod
    def _lookup_of(r):
        """(product_line, publisher) the unit's open-source candidates are read at."""
        return (r["product_line"] if r["unit_state"] == au.LINE else "", r["publisher"])

    def _item_of(self, unit, r, best):
        line_unit = r["unit_state"] == au.LINE
        # `best`: the unit's REVIEWED open-source candidates (candidates_for), whose first
        # is the base a "customise" answer starts from when the AI named none (the
        # open-source and AI-coding judgements of one unit read each other).
        best_name = next((c["candidate"] for c in best["candidates"] if c["candidate"]), "")
        return Item(
            queue=self.name, item_id=unit,
            subject=f"{unit} ({r['publisher']})" if line_unit else unit,
            proposal=f"{r['verdict']}" + (f": {r['kind']}" if r["kind"] else "")
                     + (f" ({r['oss_base']})" if r["oss_base"] else ""),
            proposal_value=r["verdict"],
            confidence="none", why=r["scope_notes"] or "",
            evidence=(Evidence("Licensed product", unit),
                      Evidence("Publisher", r["publisher"]),
                      Evidence("Assessment unit", au.LINE if line_unit else au.PUBLISHER, "code"),
                      Evidence("Product line", r["product_line"] or "—"),
                      Evidence("AI verdict", r["verdict"]),
                      Evidence("AI kind", r["kind"] or "—"),
                      Evidence("Open-source base", r["oss_base"] or "—"),
                      Evidence("Reviewed open-source candidate", best_name or "—"),
                      Evidence("Scope", r["scope_notes"] or "—"),
                      Evidence("Evidence the AI cited", r["evidence"] or "—"),
                      Evidence("Model", r["model"] or "—")))

    def seed_key(self, item):
        return (item.item_id or "").strip().lower()

    async def already_decided(self, conn):
        return frozenset(r[0].strip().lower() for r in _seed_rows_of(self.seed_path)
                         if r and r[0].strip() and r[0].strip().lower() != "unit")

    def in_seed(self, item_id, verb, rows, want=None):
        # With `want`, the answer (verdict and kind), never only "a row exists".
        key = (item_id or "").strip().lower()
        return any(r and r[0].strip().lower() == key and len(r) > 4 and r[4].strip()
                   and (not want or self._answer_is(r, want, (4, 5))) for r in rows)

    def _answer(self, verdict, kind, value):
        """(verdict, kind) a decision gives: the AI's for accept, the chosen one for amend."""
        if value is None:
            return verdict, kind
        if str(value) not in self.AMENDS:
            raise ValueError(f"{value!r} is not one of {list(self.AMENDS)}")
        return self.AMENDS[str(value)]

    def seed_rows(self, item, decision):
        ev = {e.label: ("" if e.value == "—" else e.value) for e in item.evidence}
        verdict, kind = self._answer(ev.get("AI verdict", ""), ev.get("AI kind", ""),
                                     decision.value if decision.verb == AMEND else None)
        base = ((ev.get("Open-source base", "") or ev.get("Reviewed open-source candidate", ""))
                if kind == "customise-open-source" else "")
        same = (verdict, kind) == (ev.get("AI verdict", ""), ev.get("AI kind", ""))
        # A corrected answer does not keep the AI's scope sentence (it argued the other way).
        scope = ev.get("Scope", "") if same else (decision.note or "").strip()
        return [[item.item_id, ev.get("Assessment unit") or au.PUBLISHER, ev.get("Publisher", ""),
                 ev.get("Product line", ""), verdict, kind, base, scope,
                 ((decision.note or "").strip() + " " if decision.note else "")
                 + f"Workspace review of the AI's assessment ({ev.get('Model', '')})."]]

    async def apply_live(self, conn, decision):
        """Write the unit's reviewed row. Refuses an id with no AI proposal, and a
        customise-open-source answer with no open-source base to start from."""
        if decision.verb not in (ACCEPT, AMEND):
            return None
        r = (await self._rows(conn, "ai")).get(decision.item_id)
        if r is None:
            raise ValueError(f"{decision.item_id!r} has no AI-coding proposal in this queue")
        verdict, kind = self._answer(r["verdict"], r["kind"],
                                     decision.value if decision.verb == AMEND else None)
        base = r["oss_base"] if kind == "customise-open-source" else ""
        if kind == "customise-open-source" and not base:
            # the unit's best reviewed open-source candidate, if it has one
            best = await au.candidates_for(conn, r["product_line"] if r["unit_state"] == au.LINE else "",
                                           r["publisher"])
            base = next((c["candidate"] for c in best["candidates"] if c["candidate"]), "")
            if not base:
                raise ValueError("customise an open-source base: but this unit names none (the AI gave "
                                 "none and it has no reviewed open-source candidate); choose build fresh")
        note = (decision.note or "").strip()
        same = (verdict, kind) == (r["verdict"], r["kind"] or "")
        row = await conn.fetchrow(
            f"""INSERT INTO {self.TABLE} (family, product_line, unit_kind, verdict, kind, oss_base,
                       scope_notes, evidence, tier, model, source)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, 'curated', $9, 'workspace')
                ON CONFLICT (family, product_line, tier) DO UPDATE
                   SET unit_kind = EXCLUDED.unit_kind, verdict = EXCLUDED.verdict, kind = EXCLUDED.kind,
                       oss_base = EXCLUDED.oss_base, scope_notes = EXCLUDED.scope_notes,
                       evidence = EXCLUDED.evidence, source = 'workspace', assessed_at = now()
                 WHERE {self.TABLE}.source = 'workspace'
            RETURNING verdict""",
            r["family"], r["product_line"], r["unit_kind"], verdict, kind, base,
            (r["scope_notes"] or "") if same else note,
            (note + " " if note else "") + f"Reviewed in the Workspace; the AI ({r['model']}) said {r['verdict']}.",
            r["model"] or "")
        return {"applied": row is not None, "target": self.TABLE, "verdict": verdict,
                "refresh_digital_reform": row is not None, "refresh_licenses": row is not None}

    async def live_holds(self, conn, decisions) -> dict:
        have = await self._rows(conn, "curated")
        out = {}
        for u, d in decisions.items():
            r = have.get(u)
            if r is None:
                out[u] = False
                continue
            try:
                ai = (await self._rows(conn, "ai")).get(u)
                want = self._answer(ai["verdict"] if ai else r["verdict"], ai["kind"] if ai else r["kind"],
                                    d.get("value") if d["verb"] == AMEND else None)
            except ValueError:
                out[u] = False
                continue
            out[u] = (r["verdict"], r["kind"]) == want
        return out


class AssessmentRehomeQueue(Queue):
    """Reviewed assessments that have LOST their unit (owner ruling 5): a publisher-level
    assessment whose publisher has gained a second product line, or one whose line or
    publisher no longer exists. Written by assessmentunit.requeue() after every family
    and replacement build (kind 'assessment-rehome' in classification_review_candidate);
    such a row stops rendering at once, and stays off every page until a reviewer chooses
    the product line it is about.

    The decision is a line (amend). It applies live (the row moves to the line) and lands
    in api/seed/license_assessment_rehome.csv, which the replacement build applies on top
    of the candidates seed, so the re-homed row survives every rebuild."""
    name = "assessment-rehome"
    question = "Which product line is this assessment about?"
    kind = "data"
    verbs = (AMEND,)
    verb_labels = {AMEND: "It is about the product line chosen above"}
    amend_label = "Product line"
    seed_path = au.REHOME_SEED
    seed_in_git = True
    # ✅ Nothing public reads the case table, and a row waiting here renders nowhere
    # (assessmentunit.RENDERED): a mistake here is one row on the wrong line.
    safe_by_construction = True
    open_to_volunteers = False
    records_label = "The publisher's product lines"

    async def _cases(self, conn):
        if not await cc.table_exists(conn):
            return []
        return await conn.fetch(
            f"SELECT item_key, title, reason FROM {cc.TABLE} WHERE kind = $1 ORDER BY item_key",
            au.REHOME_KIND)

    async def _lines(self, conn, publisher) -> list:
        if not await conn.fetchval("SELECT to_regclass('public.license_family') IS NOT NULL"):
            return []
        return [r["product_line"] for r in await conn.fetch(
            "SELECT DISTINCT product_line FROM license_family WHERE family = $1 AND NOT is_generic "
            "AND product_line <> '' ORDER BY product_line", publisher)]

    async def fetch(self, conn, limit=50):
        seeded = await self.already_decided(conn)
        cases = list(await self._cases(conn))
        # A case decided here leaves the case table at the next build (its row now sits
        # on a line), but stays LISTED until the seed holds it: a reviewer can revisit it
        # and the export builds its seed row from the item (every queue's convention).
        have = {r["item_key"] for r in cases}
        for iid in sorted(await decisions_for(conn, self.name)):
            if iid not in have and iid.strip().lower() not in seeded:
                cases.append({"item_key": iid, "title": iid, "reason": "decided in the Workspace"})
        out = []
        for r in cases[:limit]:
            i = await self._item_of(conn, r, seeded)
            if i is not None:
                out.append(i)
        return out

    async def item(self, conn, item_id):
        """One case and ONE _lines (fetch runs one per case)."""
        seeded = await self.already_decided(conn)
        r = next((c for c in await self._cases(conn) if c["item_key"] == item_id), None)
        if r is None and item_id in await decisions_for(conn, self.name):
            r = {"item_key": item_id, "title": item_id, "reason": "decided in the Workspace"}
        return None if r is None else await self._item_of(conn, r, seeded)

    async def _item_of(self, conn, r, seeded):
        if r["item_key"].strip().lower() in seeded:
            return None
        try:
            assessment, publisher, key = au.parse_rehome_key(r["item_key"])
        except ValueError:
            return None
        lines = await self._lines(conn, publisher)
        return (Item(
            queue=self.name, item_id=r["item_key"], subject=r["title"] or r["item_key"],
            proposal="Product line not chosen", proposal_value=None, confidence="none",
            why=r["reason"] or "",
            evidence=(Evidence("Assessment", au.ASSESSMENTS[assessment]["label"]),
                      Evidence("Publisher", publisher),
                      Evidence(au.ASSESSMENTS[assessment]["label"], key or "(none found)"),
                      Evidence("Why it left its unit", r["reason"] or "—"),
                      Evidence("Product lines now", str(len(lines)), "number")),
            records=tuple({"line": ln} for ln in lines),
            record_columns=(("line", "Product line", "left"),),
            amend_options=tuple((ln, ln) for ln in lines)))

    def seed_key(self, item):
        return (item.item_id or "").strip().lower()

    async def already_decided(self, conn):
        return frozenset(r[0].strip().lower() for r in _seed_rows_of(self.seed_path)
                         if r and r[0].strip() and r[0].strip().lower() != "case")

    def in_seed(self, item_id, verb, rows, want=None):
        # With `want`, the product line chosen, never only "a row exists".
        key = (item_id or "").strip().lower()
        return any(r and r[0].strip().lower() == key and len(r) > 1 and r[1].strip()
                   and (not want or self._answer_is(r, want, (1,))) for r in rows)

    def seed_rows(self, item, decision):
        return [[item.item_id, str(decision.value).strip(),
                 (decision.note or "").strip() or "Workspace review: re-homed onto this line"]]

    async def amend_lookup(self, conn):
        """Every product line a reviewer may choose: the lines of the publishers with a case.
        Each item offers only its own publisher's (amend_options); `line_of` is the check."""
        pubs = sorted({au.parse_rehome_key(r["item_key"])[1] for r in await self._cases(conn)})
        out = []
        for p in pubs:
            out += [(ln, f"{ln} ({p})") for ln in await self._lines(conn, p)]
        return out

    async def line_of(self, conn, item_id, value) -> str:
        """The check an amend's value passes where it is applied: one of THIS case's
        publisher's product lines now."""
        _a, publisher, _k = au.parse_rehome_key(item_id)
        line = str(value or "").strip()
        if line not in await self._lines(conn, publisher):
            raise ValueError(f"{line!r} is not one of {publisher}'s product lines")
        return line

    async def apply_live(self, conn, decision):
        assessment, publisher, key = au.parse_rehome_key(decision.item_id)
        line = await self.line_of(conn, decision.item_id, decision.value)
        # ⚠ The reviewed row itself must exist (record() has already written the decision
        # by now, so the decision table cannot be the check): a re-home for a row nobody
        # reviewed would invent one.
        spec = au.ASSESSMENTS[assessment]
        if not await conn.fetchval(
                f"SELECT 1 FROM {spec['table']} WHERE tier = 'curated' AND family = $1 AND {spec['key']} = $2",
                publisher, key):
            raise ValueError(f"{decision.item_id!r} names no reviewed assessment")
        n = await au.rehome(conn, assessment, publisher, key, line)
        return {"applied": bool(n), "target": au.ASSESSMENTS[assessment]["table"],
                "product_line": line, "refresh_digital_reform": bool(n), "refresh_licenses": bool(n)}


def _seed_rows_of(rel_path):
    """Parsed rows of a seed file, comments skipped, or () if it is absent.

    ⚠ Every file in api/seed carries a `#` comment header explaining its
    judgements — the NYCHA seed's header once parsed as a VENDOR NAME because a
    parser did not skip them (#320). Skip them here, once, rather than in each
    queue.

    ⚠ Absent is not an error HERE, unlike in the export: a queue that cannot
    read its seed reports nothing settled, which asks a reviewer a question they
    may have answered — annoying. The export's silent truncation destroys
    committed work, which is why that path raises instead.
    """
    import csv as _csv
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    rel = rel_path[4:] if rel_path.startswith("api/") else rel_path
    full = os.path.join(here, rel)
    if not os.path.exists(full):
        return ()
    with io.open(full, encoding="utf-8") as fh:
        lines = [l for l in fh.read().splitlines()
                 if l.strip() and not l.lstrip().startswith("#")]
    # One stream, never line by line: a quoted note with a line break is one row
    # (review 2026-11-14 L24).
    return [r for r in _csv.reader(io.StringIO("\n".join(lines))) if r]


# ---------------------------------------------------------------------------
# QUEUE 5 — what signed-in volunteers contributed about a contract.
# ---------------------------------------------------------------------------

class ContractAnnotationQueue(Queue):
    """Volunteer corrections and notes on Renewal Review contracts
    (modules/annotate.py; docs/VOLUNTEER-ANNOTATION-PLAN.md §5), and on upcoming
    solicitations (docs/UPCOMING-SOLICITATIONS-PLAN.md PR 3b): one moderation
    queue for every target kind, each item showing its own target's facts.

    ⚠ The first queue whose proposals come from the PUBLIC, so the admission
    gate above applies for real: a pending submission sits in its own table,
    which no public page reads. Only an accept writes the overlay those pages
    read, and it does so in the same transaction as the decision (`on_decision`).

    ⚠ No seed: the database is the record (plan §5.5), so `seed_in_git` is
    honestly False and `health()` reports it.

    SPOT CHECKS (owner, 2026-10-08): a trusted volunteer's contribution is
    published at once (annotate.submit), so it never waits here; the sampled
    share (1 in 10) is listed FIRST, as a spot check of something already live.
    Accept confirms it; reject or dismiss overturns it (annotate.decide). A
    trusted contribution that was not sampled is never listed: nobody was asked
    to look at it.
    """
    name = "contract-annotations"
    kind = "moderation"         # its items are volunteers' submissions
    question = "Is this volunteer contribution right, and sourced well enough to publish?"
    seed_path = "database: annotation_overlay (plan §5.5, no seed file)"
    seed_in_git = False
    record_in_database = True
    safe_by_construction = True
    accepts_public = True
    verbs = (ACCEPT, REJECT, DISMISS)
    verb_labels = {ACCEPT: "Accept \u2014 publish it",
                   REJECT: "Reject \u2014 not right",
                   DISMISS: "Dismiss \u2014 spam or abuse"}

    async def fetch(self, conn, limit=50):
        return await self._fetch(conn, limit)

    async def item(self, conn, item_id):
        """The one submission (fetch reads a review's evidence per item)."""
        try:
            sid = int(item_id)
        except (TypeError, ValueError):
            return None
        got = await self._fetch(conn, 1, only=sid)
        return got[0] if got else None

    async def _fetch(self, conn, limit, only=None):
        try:
            import annotate
        except ImportError:                             # pragma: no cover
            from modules import annotate
        await annotate.ensure_schema(conn)
        # Open spot checks first (already published: an error in one is live until
        # someone looks), then pending, then what was decided or checked in the
        # last two weeks, so a reviewer can still revise a decision they just made.
        # ⚠ solicitations and solicitation_enrichment may not exist (a fresh database;
        # the classifier not yet run): each join is added only when its table does,
        # so the queue still lists contracts.
        sol_enrich = await conn.fetchval(
            "SELECT to_regclass('public.solicitation_enrichment') IS NOT NULL")
        sol_cols = ("se.function_category AS sol_category, se.tech_relevant AS sol_tech, "
                    "se.curated AS sol_curated" if sol_enrich else
                    "NULL::text AS sol_category, NULL::boolean AS sol_tech, "
                    "NULL::boolean AS sol_curated")
        sol_join = ("LEFT JOIN solicitation_enrichment se ON s.target_kind = 'solicitation' "
                    "AND se.epin = s.target_id" if sol_enrich else "")
        sol_facts = (
            """SELECT x."Procurement Name" AS name, x."Agency" AS agency, x."Due Date" AS due
                 FROM solicitations x WHERE s.target_kind = 'solicitation' AND x."EPIN" = s.target_id
                ORDER BY x.ctid DESC LIMIT 1"""
            if await conn.fetchval("SELECT to_regclass('public.solicitations') IS NOT NULL")
            else "SELECT NULL::text AS name, NULL::text AS agency, NULL::text AS due")
        rows = await conn.fetch(f"""
            SELECT s.id, s.target_kind, s.target_id, s.field, s.value, s.body, s.source_url,
                   s.person_id, s.status, s.created_at,
                   s.trusted, s.spot_check, s.check_result,
                   c.ctr_id, c.vendor_name, c.agency, c.title,
                   e.function_category AS ai_category, e.tech_relevant AS ai_tech,
                   e.build_vs_buy, e.curated,
                   so.name AS sol_name, so.agency AS sol_agency, so.due AS sol_due,
                   {sol_cols}
              FROM annotation_submission s
              LEFT JOIN LATERAL (
                   SELECT ctr_id, vendor_name, agency, contract_title AS title
                     FROM contracts WHERE s.target_kind IN ('contract', 'review') AND contract_id = s.target_id
                    ORDER BY coalesce(current_amount, award_amount) DESC NULLS LAST, ctid
                    LIMIT 1) c ON true
              LEFT JOIN digital_contract_enrichment e
                     ON s.target_kind = 'contract' AND e.contract_id = s.target_id
              LEFT JOIN LATERAL ({sol_facts}) so ON true
              {sol_join}
             WHERE s.kind IN ('correction', 'note')
               AND (NOT s.trusted OR s.spot_check)
               AND (s.status = 'pending'
                    OR (s.spot_check AND s.check_result IS NULL AND s.status = 'accepted')
                    OR (s.status IN ('accepted', 'rejected', 'dismissed')
                        AND coalesce(s.checked_at, s.decided_at) > now() - interval '14 days'))
               AND ($2::bigint IS NULL OR s.id = $2)
             ORDER BY (s.spot_check AND s.check_result IS NULL AND s.status = 'accepted') DESC,
                      (s.status = 'pending') DESC, s.created_at, s.id
             LIMIT $1""", limit, only)
        names = {}
        try:
            try:
                import useridentity
            except ImportError:                         # pragma: no cover
                from modules import useridentity
            pool = await useridentity._accounts()
            async with pool.acquire() as acc:
                for r in await acc.fetch(
                        "SELECT id, display_name FROM person WHERE id = ANY($1::bigint[])",
                        sorted({r["person_id"] for r in rows})):
                    names[r["id"]] = r["display_name"]
        except Exception:                               # noqa: BLE001
            names = {}                                  # ids still identify them
        out = []
        for r in rows:
            value = r["value"]
            if isinstance(value, str):
                import json as _json
                value = _json.loads(value)
            who = names.get(r["person_id"]) or f"person {r['person_id']}"
            if r["target_kind"] == "solicitation":
                out.append(self._solicitation_item(r, value, who, annotate))
                continue
            if r["target_kind"] == "review":
                out.append(await self._review_item(conn, r, value, who, annotate))
                continue
            if r["target_kind"] == "opportunity":
                out.append(self._opportunity_item(r, value, who, annotate))
                continue
            current = {
                "category": ("not digital" if r["ai_tech"] is False
                             else (r["ai_category"] or "\u2014"))
                            + (" (already corrected)" if r["curated"] else " (AI)"),
                "successor": "computed from the same vendor and agency only",
            }.get(r["field"], "")
            evidence = [
                Evidence("Contract", r["target_id"], "link",
                         f"/procurement/contract/{r['ctr_id'] or r['target_id']}"),
                Evidence("Vendor", r["vendor_name"] or "\u2014"),
                Evidence("Agency", r["agency"] or "\u2014"),
                Evidence("Title", r["title"] or "\u2014"),
                Evidence("Contribution", annotate.describe(r["field"], value)),
            ]
            if current:
                evidence.append(Evidence("Shown today", current))
            if r["field"] == "successor" and value:
                evidence.append(Evidence(
                    "Proposed successor", value.get("contract_id", ""), "link",
                    f"/procurement/contract/{value.get('contract_id', '')}"))
            if r["body"]:
                evidence.append(Evidence("Their words", r["body"]))
            evidence += [
                Evidence("Source", r["source_url"] or "\u2014", "link", r["source_url"] or ""),
                Evidence("Contributor", who),
                Evidence("Sent", _sent(r["created_at"])),
            ]
            check = self._spot_check(r, who)
            out.append(Item(
                queue=self.name, item_id=str(r["id"]), unit=self.unit_for(r["target_kind"]),
                subject=(check[0] if check else "")
                        + f"{r['target_id']} \u00b7 {r['vendor_name'] or 'unknown vendor'}",
                proposal=annotate.describe(r["field"], value),
                proposal_value=value, confidence="none",
                why=check[1] if check else f"contributed by {who}",
                evidence=(check[2],) + tuple(evidence) if check else tuple(evidence),
                proposed_by=PUBLIC,
                source_url=r["source_url"] or ""))
        return out

    @staticmethod
    def _spot_check(r, who):
        """(subject prefix, why, evidence) for a trusted volunteer's contribution
        sampled for a spot check, else None. It is ALREADY published: the
        moderator is told so, and what each verb does to it."""
        if not (r.get("trusted") and r.get("spot_check")):
            return None
        state = {"passed": "checked: confirmed", "failed": "checked: overturned"}.get(
            r.get("check_result"), "not yet checked")
        return ("Spot check \u00b7 ",
                f"spot check: {who} is trusted for this queue, so this was published "
                f"at once ({state})",
                Evidence("Spot check",
                         "Already published (a trusted volunteer). Accept confirms it and "
                         "changes nothing; Reject or Dismiss overturns it and withdraws it "
                         "from the site."))

    def _solicitation_item(self, r, value, who, annotate):
        """A contribution about an upcoming solicitation: its brief, what the page
        shows today, and the proposal."""
        epin = r["target_id"]
        current = {
            "category": ("not technology" if r["sol_tech"] is False
                         else (r["sol_category"] or "\u2014"))
                        + (" (already corrected)" if r["sol_curated"] else " (AI)"),
            "current_contract": "possible matches on words only (the brief's table)",
        }.get(r["field"], "")
        evidence = [
            Evidence("Solicitation", epin, "link", f"/review/opportunities/upcoming/{epin}"),
            Evidence("Name", r["sol_name"] or "\u2014"),
            Evidence("Agency", r["sol_agency"] or "\u2014"),
            Evidence("Due", r["sol_due"] or "\u2014"),
            Evidence("Contribution", annotate.describe(r["field"], value)),
        ]
        if current:
            evidence.append(Evidence("Shown today", current))
        if r["field"] == "current_contract" and value and value.get("contract_id"):
            evidence.append(Evidence(
                "Proposed current contract", value["contract_id"], "link",
                f"/procurement/contract/{value['contract_id']}"))
        if r["body"]:
            evidence.append(Evidence("Their words", r["body"]))
        evidence += [
            Evidence("Source", r["source_url"] or "\u2014", "link", r["source_url"] or ""),
            Evidence("Contributor", who),
            Evidence("Sent", _sent(r["created_at"])),
        ]
        check = self._spot_check(r, who)
        return Item(
            queue=self.name, item_id=str(r["id"]), unit=self.unit_for(r["target_kind"]),
            subject=(check[0] if check else "")
                    + f"Solicitation {epin} \u00b7 {r['sol_name'] or 'unknown'}",
            proposal=annotate.describe(r["field"], value),
            proposal_value=value, confidence="none",
            why=check[1] if check else f"contributed by {who}",
            evidence=(check[2],) + tuple(evidence) if check else tuple(evidence),
            proposed_by=PUBLIC,
            source_url=r["source_url"] or "")

    async def _review_item(self, conn, r, value, who, annotate):
        """Context on a contract on the public review list: the contract, why the list
        shows it, the role the person writes as, and their words. Accept publishes it
        beside the listing; nothing is shown before."""
        why = []
        if await conn.fetchval("SELECT to_regclass('public.review_priority_flag') IS NOT NULL"):
            why = [x["reason"] for x in await conn.fetch(
                "SELECT reason FROM review_priority_flag WHERE contract_id = $1 ORDER BY severity DESC",
                r["target_id"])]
        evidence = [
            Evidence("Contract", r["target_id"], "link", f"/procurement/contract/{r['target_id']}"),
            Evidence("Vendor", r["vendor_name"] or "\u2014"),
            Evidence("Agency", r["agency"] or "\u2014"),
            Evidence("Listed because", " / ".join(why) or "no longer listed"),
            Evidence("Writes as", (value or {}).get("role", "\u2014")),
            Evidence("Their words", r["body"] or "\u2014"),
            Evidence("Source", r["source_url"] or "\u2014", "link", r["source_url"] or ""),
            Evidence("Contributor", who),
            Evidence("Sent", _sent(r["created_at"])),
        ]
        return Item(
            queue=self.name, item_id=str(r["id"]), unit=self.unit_for(r["target_kind"]),
            subject=f"Review list context \u00b7 {r['target_id']} \u00b7 {r['vendor_name'] or 'unknown vendor'}",
            proposal=annotate.describe(r["field"], value), proposal_value=value, confidence="none",
            why=f"contributed by {who}: publish it beside the listing if it is relevant, civil and not "
                f"personal information",
            evidence=tuple(evidence), proposed_by=PUBLIC, source_url=r["source_url"] or "")

    def _opportunity_item(self, r, value, who, annotate):
        """A short review, or context written as a role, on an Opportunities entry (plan
        step 4). Accept publishes it on the entry's public page: a review credited per the
        person's public-credit setting, context labelled with the role and no name."""
        kind, _, eid = (r["target_id"] or "").partition(":")
        href = f"/sites/digital-services/opportunities/{kind}/{eid}"
        role = (value or {}).get("role")
        evidence = [
            Evidence("Entry", r["target_id"], "link", href),
            Evidence("Contribution", annotate.describe(r["field"], value)),
        ]
        if role:
            evidence.append(Evidence("Writes as", role + (" (unofficial: never the agency's position)"
                                                          if role == "agency" else "")))
        evidence += [
            Evidence("Their words", r["body"] or "—"),
            Evidence("Source", r["source_url"] or "—", "link", r["source_url"] or ""),
            Evidence("Contributor", who),
            Evidence("Sent", _sent(r["created_at"])),
        ]
        check = self._spot_check(r, who)
        return Item(
            queue=self.name, item_id=str(r["id"]), unit=self.unit_for(r["target_kind"]),
            subject=(check[0] if check else "") + f"Opportunity · {r['target_id']}",
            proposal=annotate.describe(r["field"], value), proposal_value=value, confidence="none",
            why=check[1] if check else (
                f"contributed by {who}: publish it on the entry if it is relevant, civil, sourced where "
                f"it states a fact, and not personal information"
                + ("; it will show with the role only, never the name" if role else "")),
            evidence=(check[2],) + tuple(evidence) if check else tuple(evidence),
            proposed_by=PUBLIC, source_url=r["source_url"] or "")

    def unit_for(self, target_kind) -> str:
        """`contract-annotations#contract` or `#solicitation`: a contribution is
        in the project of the task its target belongs to (owner, 2026-10-08:
        moderation follows the ITEM's project)."""
        return f"{self.name}#{target_kind or 'contract'}"

    async def unit_of_id(self, conn, item_id):
        try:
            sid = int(item_id)
        except (TypeError, ValueError):
            return self.name
        try:
            import annotate
        except ImportError:                             # pragma: no cover
            from modules import annotate
        await annotate.ensure_schema(conn)
        kind = await conn.fetchval(
            "SELECT target_kind FROM annotation_submission WHERE id = $1", sid)
        # ⚠ An unknown id is the bare queue: item-scoped, so a project grant
        # never matches it (and the decision itself fails on the missing row).
        return self.unit_for(kind) if kind else self.name

    async def submitted_by(self, conn, item_id):
        """An item here IS a volunteer's submission (item_id = its id)."""
        try:
            sid = int(item_id)
        except (TypeError, ValueError):
            return None
        return await conn.fetchval(
            "SELECT person_id FROM annotation_submission WHERE id = $1", sid)

    async def on_decision(self, conn, decision):
        try:
            import annotate
        except ImportError:                             # pragma: no cover
            from modules import annotate
        try:
            sub_id = int(decision.item_id)
        except ValueError:
            raise ValueError(f"not a contribution id: {decision.item_id!r}")
        return await annotate.decide(conn, sub_id, decision.verb, decision.actor)

    def seed_rows(self, item, decision):
        raise NotImplementedError(
            "contract-annotations has no seed: accepted contributions live in "
            "annotation_overlay (plan §5.5)")


class DataAnswersQueue(Queue):
    """Volunteers' answers to data tasks, for a moderator
    (docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.3).

    One item per data-queue item that has pending answers (item_id
    "{queue}:{item_id}"), with EVERY pending answer shown side by side
    (decision 7). The moderator accepts ONE answer, which becomes the data
    queue's decision credited to the volunteer, or rejects them all. Items whose
    data-queue item was settled meanwhile (decided, or curated into the seed)
    drop out: their answers no longer need a decision.
    """
    name = "data-answers"
    kind = "moderation"         # its items are volunteers' answers
    question = "Is this volunteer's answer right, and well enough supported to count?"
    seed_path = ""
    seed_in_git = False
    # ⚠ The moderation record lives in the database, like contract-annotations:
    # what it PUBLISHES is a decision on the data queue, which is exported to that
    # queue's seed as before (plan §5.5, owner decision 3).
    record_in_database = True
    safe_by_construction = True
    verbs = (ACCEPT, REJECT)
    verb_labels = {ACCEPT: "Accept this answer", REJECT: "Reject every answer"}
    records_label = "Volunteers' answers"

    async def fetch(self, conn, limit=200):
        return await self._fetch(conn, limit)

    async def item(self, conn, item_id):
        """The one moderation item: its answers and its data queue's ONE base item
        (fetch reads every answered data queue's whole list)."""
        try:
            import taskanswers
        except ImportError:                             # pragma: no cover
            from modules import taskanswers
        if (item_id or "").startswith(taskanswers.CHECK_PREFIX):
            a = await taskanswers.check_answer(conn, item_id)
            if a is None:
                return None
            only = (a["queue"], a["item_id"])
        else:
            queue, sep, data_item = (item_id or "").partition(":")
            if not sep:
                return None
            only = (queue, data_item)
        got = await self._fetch(conn, 10000, only=only)
        return next((i for i in got if i.item_id == item_id), None)

    async def _fetch(self, conn, limit, only=None):
        try:
            import taskanswers
        except ImportError:                             # pragma: no cover
            from modules import taskanswers
        await ensure_schema(conn)
        answers = await taskanswers.pending(conn)
        checks = await taskanswers.open_checks(conn)
        if only is not None:
            answers = [a for a in answers if (a["queue"], a["item_id"]) == only]
            checks = [c for c in checks if (c["queue"], c["item_id"]) == only]
        decided = {(r["queue"], r["item_id"]) for r in await conn.fetch(
            "SELECT queue, item_id FROM review_decision")}
        groups, order = {}, []
        for a in answers:
            k = (a["queue"], a["item_id"])
            if k in decided:
                continue
            if k not in groups:
                groups[k] = []
                order.append(k)
            groups[k].append(a)
        # The data queues' own items, for the subject and evidence a moderator
        # needs; an item no longer in its queue (settled in the seed) drops out.
        underlying = {}
        if only is not None:
            # ONE item (a decision's check, M8): its base item alone, via the data
            # queue's own `item()`, never each data queue's whole list.
            oq, oid = only
            q = REGISTRY.get(oq)
            base = await q.item(conn, oid) if q is not None else None
            if base is not None and q.seed_key(base) not in await q.already_decided(conn):
                underlying[oq] = {oid: base}
        for qname in (() if only is not None else sorted({k[0] for k in order} | {c["queue"] for c in checks})):
            q = REGISTRY.get(qname)
            if q is None:
                continue
            seeded = await q.already_decided(conn)
            try:
                listed = await q.fetch(conn, limit=10000)
            except QueueUnavailable:
                # Its answers wait until the queue can read its source again; the
                # sidebar shows that queue as erroring, so this is not silent.
                continue
            underlying[qname] = {i.item_id: i for i in listed if q.seed_key(i) not in seeded}
        names = await _person_names(conn, {a["person_id"] for a in answers}
                                    | {c["person_id"] for c in checks})
        out = []
        # Spot checks first: a trusted answer is ALREADY the decision, so an
        # error in it is live until someone looks (decision 8: 1 in 10).
        for c in checks:
            base = underlying.get(c["queue"], {}).get(c["item_id"])
            if base is None:
                continue                      # settled in the seed meanwhile
            answer = REGISTRY[c["queue"]].verb_labels.get(c["verb"], c["verb"].title())
            if c["value"] is not None:
                answer += f" \u2192 {c['value']}"
            who = names.get(c["person_id"]) or f"person {c['person_id']}"
            out.append(Item(
                queue=self.name, item_id=taskanswers.check_key(c["id"]),
                subject=base.subject, proposal=base.proposal,
                proposal_value=base.proposal_value, confidence=base.confidence,
                why=base.why, evidence=tuple(base.evidence),
                records=({"answer_id": c["id"], "who": who, "answer": answer,
                          "note": c["note"] or "", "source": c["source_url"] or "",
                          "sent": _sent(c["created_at"]),
                          "check": True, "of_queue": c["queue"], "of_item": c["item_id"]},),
                record_columns=(),
                records_note=f"Spot check: {who} is trusted for {c['queue']}, so this "
                             "answer already counts. Confirm it, or overturn it by "
                             "deciding the item on its own queue."))
            if len(out) >= limit:
                return out
        for qname, item_id in order:
            base = underlying.get(qname, {}).get(item_id)
            if base is None:
                continue
            rows = []
            for a in groups[(qname, item_id)]:
                answer = REGISTRY[qname].verb_labels.get(a["verb"], a["verb"].title())
                if a["value"] is not None:
                    answer += f" \u2192 {a['value']}"
                rows.append({"answer_id": a["id"],
                             "who": names.get(a["person_id"]) or f"person {a['person_id']}",
                             "answer": answer, "note": a["note"] or "",
                             "source": a["source_url"] or "",
                             "sent": _sent(a["created_at"])})
            out.append(Item(
                queue=self.name, item_id=f"{qname}:{item_id}",
                subject=base.subject, proposal=base.proposal,
                proposal_value=base.proposal_value, confidence=base.confidence,
                # the EXTRACTOR's reasoning, as on the data queue's own page; the
                # answers are the table
                why=base.why,
                evidence=tuple(base.evidence),
                records=tuple(rows),
                record_columns=(("answer_id", "#", "left"), ("who", "Volunteer", "left"),
                                ("answer", "Answer", "left"), ("note", "Note", "left"),
                                ("source", "Source", "left"), ("sent", "Sent", "left")),
                records_note="Accepting one answer makes it this item's decision, "
                             "credited to that volunteer; the others are rejected."))
            if len(out) >= limit:
                break
        return out

    def unit_of(self, item) -> str:
        """The answered DATA queue: an answer is moderated by that queue's
        project (owner, 2026-10-08)."""
        for r in getattr(item, "records", ()) or ():
            if r.get("check") and r.get("of_queue"):
                return r["of_queue"]
        queue, sep, _ = (getattr(item, "item_id", "") or "").partition(":")
        return queue if sep else self.name

    async def unit_of_id(self, conn, item_id):
        try:
            import taskanswers
        except ImportError:                             # pragma: no cover
            from modules import taskanswers
        if (item_id or "").startswith(taskanswers.CHECK_PREFIX):
            a = await taskanswers.check_answer(conn, item_id)
            return a["queue"] if a else self.name
        queue, sep, _ = (item_id or "").partition(":")
        return queue if sep else self.name

    async def submitted_by(self, conn, item_id):
        """Every volunteer with a pending answer here: none of them moderates it."""
        try:
            import taskanswers
        except ImportError:                             # pragma: no cover
            from modules import taskanswers
        if (item_id or "").startswith(taskanswers.CHECK_PREFIX):
            a = await taskanswers.check_answer(conn, item_id)
            return {int(a["person_id"])} if a else None   # nobody checks their own
        queue, sep, data_item = (item_id or "").partition(":")
        if not sep:
            return None
        return await taskanswers.answered_by(conn, queue, data_item)

    async def on_decision(self, conn, decision):
        try:
            import taskanswers
        except ImportError:                             # pragma: no cover
            from modules import taskanswers
        return await taskanswers.decide(conn, decision.item_id, decision.verb,
                                        decision.value, decision.actor,
                                        record=record, make_decision=Decision,
                                        proposal_sig=decision.proposal_sig, seen=decision.seen)

    def seed_rows(self, item, decision):
        raise NotImplementedError(
            "data-answers has no seed: an accepted answer becomes a decision on "
            "its data queue, which that queue's export writes")


async def _person_names(conn, ids) -> dict:
    """{person_id: display_name}; empty if the accounts database is unreachable
    (ids still identify people)."""
    try:
        try:
            import useridentity
        except ImportError:                             # pragma: no cover
            from modules import useridentity
        pool = await useridentity._accounts()
        async with pool.acquire() as acc:
            return {r["id"]: r["display_name"] for r in await acc.fetch(
                "SELECT id, display_name FROM person WHERE id = ANY($1::bigint[])",
                sorted(ids))}
    except Exception:                                   # noqa: BLE001
        return {}


class ContractReviewQueue(Queue):
    """Volunteers' reviews of Renewal Review contracts, for a moderator
    (docs/RENEWAL-REVIEW-RESEARCH-PLAN.md §4.4, PR 3; modules/contractreviews.py).

    One item per review (item_id = its id). Pending first, then what was decided in
    the last two weeks. The moderator sees the whole review AND the evidence it rests
    on, inline: the evidence answers are private to their author, so this queue is the
    only place a moderator can read them (the form tells reviewers so).

    ⚠ Safe by construction: a pending review is read by nothing public. Totals and
    published reviews read status = 'accepted' only (routers/contract_review.py), and
    only an accept here (or a trusted reviewer's own submission) sets it.
    """
    name = "contract-reviews"
    kind = "moderation"
    question = "Is this review supported by its evidence, and fit to count?"
    seed_path = "database: contract_review (no seed file)"
    seed_in_git = False
    record_in_database = True
    safe_by_construction = True
    accepts_public = True
    verbs = (ACCEPT, REJECT, DISMISS)
    verb_labels = {ACCEPT: "Accept \u2014 it counts",
                   REJECT: "Reject \u2014 not supported by its evidence",
                   DISMISS: "Dismiss \u2014 spam or abuse"}
    # The two-live-reviews pairs last reported as an ERROR (_ensure; review 2026-11-20 L24).
    _dupes_reported = frozenset()

    async def _ensure(self, conn):
        try:
            import contractreviews, reviewresearch
        except ImportError:                             # pragma: no cover
            from modules import contractreviews, reviewresearch
        for stmt in [x.strip() for x in (reviewresearch.DDL + ";" + contractreviews.DDL).split(";") if x.strip()]:
            await conn.execute(stmt)
        dupes = await contractreviews.ensure_one_live(conn.fetch, conn.execute)
        # ⚠ ONE event per change, not one per render (review 2026-11-20 L24): this runs on
        # every fetch, so on every sidebar render, and logged an ERROR (a Sentry event) each
        # time while the pairs stood. The same set again is a debug line; a new set, or the
        # set coming back after it cleared, is an ERROR again. Per process: a restart reports
        # a set that still stands once more.
        seen = frozenset(map(repr, dupes or ()))
        if dupes and seen != self._dupes_reported:
            logger.error("[review] %d person/contract pair(s) hold two live contract reviews; the "
                         "one-live-review index is not created until the older is superseded: %s",
                         len(dupes), dupes[:20])
        elif dupes:
            logger.debug("[review] still %d person/contract pair(s) with two live contract reviews",
                         len(dupes))
        self._dupes_reported = seen
        return contractreviews

    async def fetch(self, conn, limit=50):
        cv = await self._ensure(conn)
        rows = await conn.fetch("""
            SELECT r.*, c.ctr_id, c.vendor_name, c.agency, c.title
              FROM contract_review r
              LEFT JOIN LATERAL (
                   SELECT ctr_id, vendor_name, agency, contract_title AS title
                     FROM contracts WHERE contract_id = r.contract_id
                    ORDER BY coalesce(current_amount, award_amount) DESC NULLS LAST, ctid
                    LIMIT 1) c ON true
             WHERE r.status = 'pending'
                OR (r.status IN ('accepted', 'rejected', 'dismissed') AND r.decided_at > now() - interval '14 days')
             ORDER BY (r.status = 'pending') DESC, r.created_at, r.id
             LIMIT $1""", limit)
        ids = sorted({e for r in rows for e in (r["evidence_ids"] or [])})
        answers = {}
        if ids and await conn.fetchval("SELECT to_regclass('answer_record') IS NOT NULL"):
            for a in await conn.fetch(
                    """SELECT e.id, a.question, a.answer FROM review_evidence e
                         JOIN answer_record a ON a.id = e.answer_record_id
                        WHERE e.id = ANY($1::bigint[])""", ids):
                answers[a["id"]] = a
        out = []
        for r in rows:
            proposal = (f"{cv.RECOMMENDATIONS.get(r['recommendation'], r['recommendation'])} \u00b7 "
                        f"value for money {r['value_for_money']}/5 \u00b7 open-source opportunity {r['oss_opportunity']}/5")
            evidence = [
                Evidence("Contract", r["contract_id"], "link",
                         f"/procurement/contract/{r['ctr_id'] or r['contract_id']}"),
                Evidence("Vendor", r["vendor_name"] or "\u2014"),
                Evidence("Agency", r["agency"] or "\u2014"),
                Evidence("Recommendation", cv.RECOMMENDATIONS.get(r["recommendation"], r["recommendation"])),
                Evidence("Value for money", f"{r['value_for_money']} of 5", "number"),
                Evidence("Open-source opportunity", f"{r['oss_opportunity']} of 5", "number"),
                Evidence("Open-source alternative", r["oss_alternative"] or "\u2014",
                         "link" if r["oss_link"] else "text", r["oss_link"] or ""),
                Evidence("Proprietary alternative", r["proprietary_alt"] or "\u2014"),
                Evidence("Confidence", cv.CONFIDENCE.get(r["confidence"], r["confidence"])),
                Evidence("Their reasons", r["rationale"]),
            ]
            for n, eid in enumerate(r["evidence_ids"] or [], 1):
                a = answers.get(eid)
                evidence.append(Evidence(
                    f"Evidence {n}",
                    (f"{a['question']}\n\n{(a['answer'] or '')[:1200]}" if a else "(no longer available)")))
            evidence += [
                Evidence("Wants it published", "yes" if r["publish"] else "no"),
                Evidence("Reviewer", f"person {r['person_id']}"),
                Evidence("Sent", _sent(r["created_at"])),
            ]
            out.append(Item(
                queue=self.name, item_id=str(r["id"]),
                subject=f"{r['contract_id']} \u00b7 {r['title'] or r['vendor_name'] or 'contract'}",
                proposal=proposal,
                proposal_value={"recommendation": r["recommendation"], "value_for_money": r["value_for_money"],
                                "oss_opportunity": r["oss_opportunity"]},
                confidence="none", why=f"a volunteer's review ({r['status']})",
                evidence=tuple(evidence), proposed_by=PUBLIC,
                # The review's own page: its sources are the evidence shown above.
                source_url=f"/review/opportunities/renewal/{r['contract_id']}"))
        return out

    async def submitted_by(self, conn, item_id):
        try:
            rid = int(item_id)
        except (TypeError, ValueError):
            return None
        await self._ensure(conn)
        return await conn.fetchval("SELECT person_id FROM contract_review WHERE id = $1", rid)

    async def on_decision(self, conn, decision):
        status = {ACCEPT: "accepted", REJECT: "rejected", DISMISS: "dismissed"}.get(decision.verb)
        if status is None:
            raise ValueError(f"{decision.verb!r} does not apply to a review")
        try:
            rid = int(decision.item_id)
        except ValueError:
            raise ValueError(f"not a review id: {decision.item_id!r}")
        await self._ensure(conn)
        if status == "accepted":
            # ONE live review per person per contract (review 2026-11-14 L24): re-accepting
            # an older review the person has since replaced would make two count.
            other = await conn.fetchval(
                """SELECT o.id FROM contract_review r JOIN contract_review o
                       ON o.person_id = r.person_id AND o.contract_id = r.contract_id AND o.id <> r.id
                    WHERE r.id = $1 AND o.status IN ('pending', 'accepted') LIMIT 1""", rid)
            if other is not None:
                raise ValueError(f"review {rid} cannot be accepted: its author has another live "
                                 f"review of this contract (review {other}), which replaces it")
        # A superseded review is history: the reviewer replaced it, so it is never
        # decided (and never re-opened) from here.
        done = await conn.fetchval(
            """UPDATE contract_review SET status = $2, decided_at = now(), decided_by = $3
                WHERE id = $1 AND status IN ('pending', 'accepted', 'rejected', 'dismissed') RETURNING id""",
            rid, status, decision.actor)
        if done is None:
            raise ValueError(f"review {rid} cannot be decided (replaced, voided or missing)")
        return {"review_id": rid, "status": status}

    def seed_rows(self, item, decision):
        raise NotImplementedError("contract-reviews has no seed: reviews live in contract_review")


class SiteCommentsQueue(Queue):
    """Answers and comments on project sites, for the project's reviewers, AFTER
    they are published (docs/PROJECT-SITES-PLAN.md decision 16: a commenter's
    answer shows at once; reviewers hide after the fact). modules/sitecomments.py.

    One item per answer or comment (item_id = its id): every one nobody has
    moderated yet, oldest first, then what was moderated in the last two weeks so
    a reviewer can change their mind. Keep marks it looked at; Hide and Hide as
    spam take it off the site; Keep on a hidden one puts it back.

    ⚠ NOT safe by construction, and declared so: an unreviewed answer IS on the
    page (the owner's choice, revisited if bad comments arrive). This queue
    publishes nothing; it can only hide. For the same reason it does not claim
    `accepts_public`, which admits only queues whose public proposals wait.

    Its unit is `site-comments#<project>` (workspace_projects.json `by_project`):
    a project's reviewers moderate that project's site and no other.
    """
    name = "site-comments"
    kind = "moderation"
    question = "Should this answer or comment stay on the project?"
    seed_path = "database: project_site_comment (no seed file)"
    seed_in_git = False
    record_in_database = True
    safe_by_construction = False
    accepts_public = False
    verbs = (ACCEPT, REJECT, DISMISS)
    verb_labels = {ACCEPT: "Keep \u2014 it stays up",
                   REJECT: "Hide \u2014 off-topic or wrong",
                   DISMISS: "Hide \u2014 spam or abuse"}

    @staticmethod
    def _sc():
        try:
            import sitecomments
        except ImportError:                             # pragma: no cover
            from modules import sitecomments
        return sitecomments

    @staticmethod
    def _ps():
        try:
            import projectsites
        except ImportError:                             # pragma: no cover
            from modules import projectsites
        return projectsites

    async def fetch(self, conn, limit=50):
        sc = self._sc()
        await sc.ensure_schema(conn)
        rows = await conn.fetch("""
            SELECT c.id, c.project, c.target_kind, c.target_id, c.person_id, c.body,
                   c.status, c.private, c.created_at, c.moderated_at
              FROM project_site_comment c
             WHERE c.moderated_at IS NULL OR c.moderated_at > now() - interval '14 days'
             ORDER BY (c.moderated_at IS NULL) DESC, c.created_at, c.id
             LIMIT $1""", limit)
        # Each project's LIVE manifest names its questions and documents. A project
        # with no live version (or before project-sites ever ran) shows bare ids.
        manifests = {}
        projects = sorted({r["project"] for r in rows})
        if projects and await conn.fetchval("SELECT to_regclass('public.project_site_live') IS NOT NULL"):
            import json as _json
            for m in await conn.fetch(
                    """SELECT l.project, v.manifest FROM project_site_live l
                         JOIN project_site_version v ON v.id = l.version_id
                        WHERE l.project = ANY($1::text[])""", projects):
                manifests[m["project"]] = (_json.loads(m["manifest"]) if isinstance(m["manifest"], str)
                                           else m["manifest"])
        names = await _person_names(conn, [r["person_id"] for r in rows])
        out = []
        for r in rows:
            manifest = manifests.get(r["project"]) or {}
            where = sc.label(manifest, r["target_kind"], r["target_id"])
            site = (manifest.get("project") or {}).get("name") or r["project"]
            href = self._ps().site_root(r["project"]) + sc.anchor(manifest, r["target_kind"], r["target_id"])
            who = names.get(r["person_id"]) or f"person {r['person_id']}"
            what = "An answer to" if r["target_kind"] == "question" else "A comment on"
            state = {"hidden": "Hidden", "team": "Sent privately: only the project team reads it"}.get(
                r["status"], "Published") + ("" if r["moderated_at"] else ", not yet looked at")
            out.append(Item(
                queue=self.name, item_id=str(r["id"]), unit=f"{self.name}#{r['project']}",
                subject=f"{site} \u00b7 {where}",
                proposal=(r["body"][:140] + ("\u2026" if len(r["body"]) > 140 else "")),
                # ⚠ PHASE 5: members' text (a private site's, or a members-only question's or
                # document's) is shown only to the project's members (routers/review.py
                # _members_may_see); a scope-less reviewer is not one.
                # A private answer (sitecomments.TEAM) is members-only here too: never a scope-less reviewer's.
                proposal_value={"status": r["status"], "project": r["project"],
                                "members_only": bool(r["private"])
                                or self._ps().members_only_target(manifest, r["target_kind"], r["target_id"])},
                confidence="none",
                why=f"{what.lower()} {where}, by {who}",
                evidence=(
                    Evidence("Where", f"{what} {where}", "link", href),
                    Evidence("Their words", r["body"]),
                    Evidence("On the site", state),
                    Evidence("Contributor", f"{who} (person {r['person_id']})", "link",
                             f"/review/site-comments/people?project={r['project']}&person={r['person_id']}"),
                    Evidence("Sent", _sent(r["created_at"])),
                ),
                proposed_by=PUBLIC,
                source_url=href))
        return out

    async def unit_of_id(self, conn, item_id):
        try:
            cid = int(item_id)
        except (TypeError, ValueError):
            return self.name
        await self._sc().ensure_schema(conn)
        project = await conn.fetchval("SELECT project FROM project_site_comment WHERE id = $1", cid)
        # ⚠ An unknown id is the bare queue: item-scoped, so no project grant matches.
        return f"{self.name}#{project}" if project else self.name

    async def submitted_by(self, conn, item_id):
        try:
            cid = int(item_id)
        except (TypeError, ValueError):
            return None
        await self._sc().ensure_schema(conn)
        return await conn.fetchval("SELECT person_id FROM project_site_comment WHERE id = $1", cid)

    async def members_only_of_id(self, conn, item_id):
        """(project, members_only) for one answer or comment, as the listing marks it;
        (None, True) for an id that cannot be read: fail closed."""
        try:
            cid = int(item_id)
        except (TypeError, ValueError):
            return None, True
        await self._sc().ensure_schema(conn)
        r = await conn.fetchrow("SELECT project, target_kind, target_id, private FROM project_site_comment WHERE id = $1", cid)
        if r is None:
            return None, True
        if r["private"]:
            return r["project"], True                   # a private answer (R2): the project's members alone
        m = await conn.fetchval("""SELECT v.manifest FROM project_site_live l JOIN project_site_version v
                                   ON v.id = l.version_id WHERE l.project = $1""", r["project"])
        import json as _json
        manifest = (_json.loads(m) if isinstance(m, str) else m) or {}
        return r["project"], self._ps().members_only_target(manifest, r["target_kind"], r["target_id"])

    async def on_decision(self, conn, decision):
        status = {ACCEPT: "published", REJECT: "hidden", DISMISS: "hidden"}.get(decision.verb)
        if status is None:
            raise ValueError(f"{decision.verb!r} does not apply to an answer or comment")
        try:
            cid = int(decision.item_id)
        except ValueError:
            raise ValueError(f"not an answer or comment id: {decision.item_id!r}")
        return await self._sc().set_status(conn, cid, status, decision.actor)

    def seed_rows(self, item, decision):
        raise NotImplementedError("site-comments has no seed: answers live in project_site_comment")


# ---------------------------------------------------------------------------
# REPORTS OF A PROBLEM WITH A PAGE (owner, 2026-10-30; docs/REPORT-A-PROBLEM-PLAN.md)
# ---------------------------------------------------------------------------

# What a picked target links to, for the reviewer, when its id names one page outright.
_REPORT_TARGET_HREF = {
    "title": "/t/{}",
    "org": "/o/{}",
    "contract": "/procurement/contract/{}",
    "solicitation": "/procurement/solicitation/{}",
}


class PageReportsQueue(Queue):
    """Reports of a problem with a page, for the reviewers of the project the page
    belongs to (modules/pagereports, routers/page_reports.py): "Report a problem" on
    every public page, and the contract pages' "Share more information" box.

    One item per report (item_id = its id): every one nobody has decided yet, oldest
    first, then what was decided in the last two weeks so a reviewer can change their
    mind. Fixed, Not a problem, and Spam close it; a report that is real but not fixed
    yet is left waiting. A decision changes nothing on the site: the fix is made the
    usual way, and the note says where (the reporter sees it on /my/contributions#reports and, when
    Fixed, is emailed it by the app).

    ⚠ PRIVATE: an item never carries a contract sender's email. It links to
    /admin/reports/{id}/reply-to, which only an admin passes.

    Its unit is `page-reports#<project>` (workspace_projects.json `by_project`): a
    project's reviewers triage that project's pages and no other; Ops (admins) the rest.
    """
    name = "page-reports"
    kind = "moderation"
    question = "Is this report about the page right, and has it been fixed?"
    records_label = "The report"
    seed_path = "database: modules/pagereports (no seed file)"
    seed_in_git = False
    record_in_database = True
    # It publishes nothing at all: a report is never on a public page.
    safe_by_construction = True
    accepts_public = False
    verbs = (ACCEPT, REJECT, DISMISS)
    verb_labels = {ACCEPT: "Fixed \u2014 tell the reporter",
                   REJECT: "Not a problem",
                   DISMISS: "Spam or abuse"}

    @staticmethod
    def _pr():
        try:
            import pagereports
        except ImportError:                             # pragma: no cover
            from modules import pagereports
        return pagereports

    @staticmethod
    def _wp():
        try:
            import workspaceprojects
        except ImportError:                             # pragma: no cover
            from modules import workspaceprojects
        return workspaceprojects

    _ready = False

    async def _ensure(self, conn):
        # Once per process: every sidebar render fetches every queue, and ensure() runs DDL.
        if not PageReportsQueue._ready:
            await self._pr().ensure(conn)
            PageReportsQueue._ready = True

    async def fetch(self, conn, limit=50):
        pr = self._pr()
        await self._ensure(conn)
        rows = await conn.fetch(pr.QUEUE_SQL, limit)
        names = await _person_names(conn, [r["person_id"] for r in rows if r["person_id"]])
        labels = self._wp().labels()
        out = []
        for r in rows:
            project = r["project"] or pr.DEFAULT_PROJECT
            path = r["page_path"] or ""
            about = pr.describe(dict(r))
            tmpl = _REPORT_TARGET_HREF.get(r["target_kind"] or "")
            about_href = tmpl.format(r["target_id"]) if tmpl and r["target_id"] else ""
            # A shared artifact's report (target_id "artifact/<id>", never its link: a key) opens its
            # admin page, where it is drawn and can be stopped (review 2026-11-22 U12).
            m = re.fullmatch(r"artifact/([A-Za-z0-9_-]{16})", r["target_id"] or "") if r["target_kind"] == "artifact" else None
            if m:
                about_href = f"/admin/shared-artifacts/{m.group(1)}"
            if r["person_id"]:
                who = names.get(r["person_id"]) or f"person {r['person_id']}"
                reporter = Evidence("Reporter", f"{who} (person {r['person_id']})")
            else:
                # ⚠ The address itself never: an admin opens it on its own page.
                reporter = Evidence("Reporter", "Sent signed out, with an email address (admins can see it)",
                                    "link", f"/admin/reports/{r['id']}/reply-to")
            evidence = [
                Evidence("Page", path, "link", path),
                Evidence("About", about, "link" if about_href else "text", about_href),
                Evidence("Kind of problem", pr.CATEGORIES.get(r["category"] or "", "Other")),
                Evidence("Their words", r["message"]),
                reporter,
                Evidence("Sent", _sent(r["submitted_at"])),
                Evidence("Status", pr.STATUS_LABELS.get(r["status"], r["status"])
                         + (f": {r['decision_note']}" if r["decision_note"] else "")),
            ]
            if r["target_locator"]:
                evidence.insert(2, Evidence("Where on the page", r["target_locator"], "code"))
            out.append(Item(
                queue=self.name, item_id=str(r["id"]), unit=f"{self.name}#{project}",
                subject=f"{labels.get(project, project)} \u00b7 {path}",
                proposal=(r["message"][:140] + ("\u2026" if len(r["message"]) > 140 else "")),
                proposal_value={"status": r["status"], "project": project,
                                "members_only": bool(r["members_only"])},
                confidence="none",
                why=f"a report about {about}",
                evidence=tuple(evidence),
                proposed_by=PUBLIC,
                # The page the report is about: its provenance is the page itself.
                source_url=path or "/"))
        return out

    def seed_key(self, item):
        return item.item_id

    async def already_decided(self, conn):
        """Reports decided before this queue existed (the contract box's admin page)."""
        await self._ensure(conn)
        return frozenset(str(r["id"]) for r in await conn.fetch(self._pr().DECIDED_SQL))

    async def _row(self, conn, item_id):
        try:
            rid = int(item_id)
        except (TypeError, ValueError):
            return None
        await self._ensure(conn)
        return await conn.fetchrow(self._pr().ROW_SQL, rid)

    async def unit_of_id(self, conn, item_id):
        r = await self._row(conn, item_id)
        # ⚠ An unknown id is the bare queue: item-scoped, so no project grant matches.
        return f"{self.name}#{r['project'] or self._pr().DEFAULT_PROJECT}" if r else self.name

    async def submitted_by(self, conn, item_id):
        r = await self._row(conn, item_id)
        return r["person_id"] if r else None

    async def members_only_of_id(self, conn, item_id):
        """(project, members_only); (None, True) for an id that cannot be read: fail closed."""
        r = await self._row(conn, item_id)
        if r is None:
            return None, True
        return r["project"], bool(r["members_only"])

    async def on_decision(self, conn, decision):
        status = {ACCEPT: "fixed", REJECT: "not-a-problem", DISMISS: "spam"}.get(decision.verb)
        if status is None:
            raise ValueError(f"{decision.verb!r} does not apply to a report")
        try:
            rid = int(decision.item_id)
        except ValueError:
            raise ValueError(f"not a report id: {decision.item_id!r}")
        await self._ensure(conn)
        note = " ".join((decision.note or "").split())[:2000]
        r = await conn.fetchrow(self._pr().DECIDE_SQL, rid, status, decision.actor, note)
        if r is None:
            raise ValueError(f"no such report: {rid}")
        # What the app needs to tell a signed-in reporter their report was fixed. Never an
        # email address: the app reads the person's own from the accounts database.
        return {"status": status, "report_id": r["id"],
                "notify": status == "fixed" and r["person_id"] is not None,
                "person_id": r["person_id"], "page_path": r["page_path"],
                "about": self._pr().describe(dict(r)), "note": note}

    def seed_rows(self, item, decision):
        raise NotImplementedError("page-reports has no seed: reports live in the pagereports table")


# ---------------------------------------------------------------------------
# ORG NAMES (owner, 2026-10-09): the register is the definitive list of
# organizations and their names; a person matches the names the City's data
# uses to it, here, and the answer becomes one of the org's names.
# ---------------------------------------------------------------------------

_NAMES_CACHE = {"at": 0.0, "report": None, "refreshing": None}
_NAMES_TTL = 300          # every sidebar render fetches every queue: never per request
# Past _NAMES_TTL a request still gets the cached report at once while ONE background
# fetch renews it (2026-11-18: the 2.5 s fetch held the Workspace menu and /my every 5
# minutes). Past this age, or with nothing cached, the request waits for a fresh one.
_NAMES_STALE_MAX = 3600
_STATUS_ASK = {
    "register_disagrees": "The register names it, but a dataset matched it to another org",
    "conflict": "Datasets matched it to different orgs",
    "unmatched": "Not in the register, and nothing matched it",
    "guess": "Only a machine matched it (fuzzy matcher or LLM); nobody has checked",
    "curated": "A person matched it, and a check says that match is probably wrong",
}


def _n_datasets(n: int) -> str:
    return f"{n} dataset" if n == 1 else f"{n} datasets"


def _names_invalidate():
    _NAMES_CACHE.update(at=0.0, report=None, asked_for=None, asked=None)


class OrgNamesQueue(Queue):
    """Names the City's data uses for organizations, matched to the register.

    The normalizer lists every name a person must still match (GET /names/orgs,
    normalizer app/names.py): names the register gives one org that a dataset
    matched to another, names datasets disagree about, names nothing matched,
    and names only a machine matched. An answer:

      - makes the name one of the org's names in the REGISTER
        (modules/orgaliases: rules, history), so every dataset reads it from
        the register, now and at every refresh; and
      - re-matches it in every normalizer dataset that holds it
        (POST /names/orgs/resolve), which marks each for the daily re-process.

    Both happen inside the decision's transaction, the normalizer call LAST: if
    it is refused, or never sent, the alias and the decision roll back with it and
    the reviewer sees why. If it was sent and no answer came (a timeout), they
    commit and the result says the re-match is unconfirmed (review 2026-11-14 L22). "Not an organization" re-matches the name to nothing everywhere and
    adds no alias.

    ⚠ An answer that contradicts the register is refused: the register names
    "Mayor's Office of Criminal Justice" as org 170011021, so matching it to
    another org is an edit to the register at /admin/orgs, not an answer here.

    Reviewers of the Databook Maintenance project decide it (owner, 2026-10-09);
    it is not open to volunteers.
    """
    name = "org-names"
    question = "Which organization in the register is this name?"
    kind = "data"
    open_to_volunteers = False
    records_label = "Datasets that use this name"
    seed_path = "database: org_core_aliases + the normalizer's matches (no seed file)"
    seed_in_git = False
    record_in_database = True
    # An unanswered name is matched by nothing a person approved: the register
    # answers its own names, and a machine's guess is listed here, not trusted.
    safe_by_construction = True
    verbs = (ACCEPT, AMEND, REJECT)
    verb_labels = {ACCEPT: "Yes \u2014 the suggested org",
                   AMEND: "No \u2014 the org chosen above",
                   REJECT: "Not an organization"}
    amend_label = "Organization"

    @staticmethod
    def _base():
        return os.environ.get("NORMALIZER_BASE_URL", "https://normalize.databook.nyc").rstrip("/")

    async def _report(self, fresh=False):
        import time
        age = time.monotonic() - _NAMES_CACHE["at"]
        if not fresh and _NAMES_CACHE["report"] is not None and age < _NAMES_STALE_MAX:
            if age >= _NAMES_TTL:
                self._renew_in_background()
            return _NAMES_CACHE["report"]
        return await self._fetch_report()

    def _renew_in_background(self):
        """One renewal at a time; a failure keeps the cached report and is retried by the
        next request past the TTL (until _NAMES_STALE_MAX, when a request fetches itself)."""
        task = _NAMES_CACHE.get("refreshing")
        if task is not None and not task.done():
            return

        async def renew():
            try:
                await self._fetch_report()
            except Exception as exc:                    # noqa: BLE001
                logger.warning("[org-names] background renewal failed, serving the cached report: %s",
                               errfmt.exc_str(exc))
        _NAMES_CACHE["refreshing"] = asyncio.get_running_loop().create_task(renew())

    async def _fetch_report(self):
        import time
        now = time.monotonic()
        import httpx
        async with httpx.AsyncClient(timeout=60) as client:
            # curated: the names people matched by hand that the register does not
            # give the org yet (import_curated_org_names.py adds the clear ones).
            # suggest for every name: a hand match's closest register names are what
            # flag it as probably wrong (curatednames.likely_wrong).
            r = await client.get(f"{self._base()}/names/orgs", params={"suggest": 5000, "curated": "true"})
        r.raise_for_status()
        _NAMES_CACHE.update(at=now, report=r.json())
        return _NAMES_CACHE["report"]

    @staticmethod
    def item_id_for(source_text: str) -> str:
        # A hash, not the name: City names contain "/", which no item route takes.
        import hashlib
        return hashlib.sha1(source_text.encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def _proposal(x):
        """(org id, why, confidence) the item proposes."""
        if x.get("register"):
            reg = x["register"]
            return reg["org_id"], f"the register names {reg['core_text']!r} as this org", "high"
        choices = sorted(x.get("choices") or (), key=lambda c: (-len(c["datasets"]), c["core_text"]))
        if x["status"] == "curated" and x.get("flagged"):
            # A check says the hand match is probably wrong: never propose it back.
            # The closest OTHER register org, if there is one; the hand match stays
            # among the options.
            p = x.get("person") or {}
            if x.get("spelled_out") and str(x["spelled_out"][1]) != str(p.get("org_id")):
                return x["spelled_out"][1], (f"people matched it to {p.get('core_text')!r}; the name spells out "
                                             f"{x['spelled_out'][0]!r}"), "high"
            alt = next((sg for sg in x.get("suggestions") or ()
                        if sg.get("org_id") and str(sg["org_id"]) != str(p.get("org_id"))
                        and float(sg.get("score") or 0) >= 0.6), None)
            if alt:
                return alt["org_id"], (f"people matched it to {p.get('core_text')!r}, which a check says is "
                                       f"probably wrong; the closest other register name is {alt['core_text']!r}"), (
                    "medium" if float(alt["score"]) >= 0.85 else "low")
            return None, (f"people matched it to {p.get('core_text')!r}, which a check says is probably "
                          "wrong; no other register name is close"), "none"
        if x["status"] == "curated" and (x.get("person") or {}).get("org_id"):
            # The PEOPLE's org (normalizer: `person`, from human rows only), never
            # choices[0], which can be a machine's guess in an earlier dataset.
            p, sim = x["person"], float(x.get("similarity") or 0.0)
            n = sum(len(c["datasets"]) for c in choices if c["org_id"] == p["org_id"]
                    and set(c["matched_by"]) & {"manual", "migrated"})
            return p["org_id"], (f"people matched it to {p['core_text']!r} in "
                                 f"{_n_datasets(n)}; it is {sim:.0%} similar to the "
                                 "org's names in the register"), ("medium" if sim >= 0.9 else "low")
        if x["status"] in ("conflict", "guess") and choices and choices[0]["org_id"]:
            c = choices[0]
            tied = [t for t in choices if len(t["datasets"]) == len(c["datasets"]) and t["org_id"]]
            split = x["status"] == "conflict" and len({t["org_id"] for t in tied}) > 1
            if split:
                # Datasets split evenly: the answer whose org is the closest register
                # name to the source wins the tie (never the alphabet: that proposed
                # "Mayor's Office" for "Criminal Justice, Mayor's Office of (MOCJ)").
                # An org's FIRST (best) suggestion counts: it often appears twice,
                # once per name the register gives it.
                rank = {}
                for n, sg in enumerate(x.get("suggestions") or ()):
                    rank.setdefault(sg.get("org_id"), n)
                c = min(tied, key=lambda t: (rank.get(t["org_id"], len(rank)), t["core_text"]))
            by = "people" if set(c["matched_by"]) & {"manual", "migrated"} else " and ".join(
                {"auto": "the fuzzy matcher", "llm": "the LLM"}.get(m, m) for m in c["matched_by"])
            conf = ("low" if split or "llm" in c["matched_by"] else "medium")
            why = f"{by} matched it to {c['core_text']!r} in {_n_datasets(len(c['datasets']))}"
            return c["org_id"], (why + "; the datasets split evenly, and this is the closer name"
                                 if split else why), conf
        sug = (x.get("suggestions") or [None])[0]
        if sug and sug.get("org_id"):
            s = sug["score"]
            return sug["org_id"], f"the closest register name is {sug['core_text']!r} ({s:.0%})", (
                "high" if s >= 0.9 else "medium" if s >= 0.75 else "low")
        return None, "no register name is close", "none"

    async def _asked(self, conn):
        """The names this queue asks about. Everything the normalizer lists, except
        hand matches (status curated): those are live and stay as people matched
        them (owner, 2026-10-09) unless a check says they are probably wrong. Clear
        variants go to the register by import_curated_org_names.py, and names for
        several orgs (BXCB, "Libraries") wait for a group entry in the register."""
        try:
            import curatednames, orgaliases
        except ImportError:                             # pragma: no cover
            from modules import curatednames, orgaliases
        rep = await self._report()
        if _NAMES_CACHE.get("asked_for") is rep:
            return _NAMES_CACHE["asked"]
        register = await orgaliases.dictionary(conn, create=False)
        by_initials = curatednames.initials_index(register)
        asked, flagged = [], []
        for x in rep.get("names") or ():
            if x.get("status") != "curated":
                asked.append(x)
                continue
            n, person = x["source_text"], x.get("person") or {}
            if curatednames.group_name(n) or (person.get("org_id") and curatednames.clear_variant(
                    n, x.get("register_names"), x.get("similarity"))[0]):
                continue
            why = curatednames.likely_wrong(n, person, x.get("register_names"), x.get("similarity"),
                                            x.get("suggestions"), by_initials)
            if why:
                # A community board the name spells out is the answer, whatever
                # the fuzzy scores say (they put "NO.2-BROOK" nearest Bronx # 2).
                cb = curatednames.community_board(n, register)
                if cb and str(cb[1]) == str(person.get("org_id")):
                    continue        # matched to exactly the board its name spells out: right
                flagged.append(dict(x, flagged=why, spelled_out=cb))
        # The owner's order: the hand matches touching the most datasets first.
        flagged.sort(key=lambda x: (-len({d["id"] for d in x.get("datasets") or ()}), x["source_text"]))
        _NAMES_CACHE.update(asked_for=rep, asked=asked + flagged)
        return _NAMES_CACHE["asked"]

    async def fetch(self, conn, limit=50):
        names = list(await self._asked(conn))[:limit]
        ids = {int(i) for x in names for i in
               [(x.get("register") or {}).get("org_id")]
               + [c.get("org_id") for c in x.get("choices") or ()]
               + [s.get("org_id") for s in x.get("suggestions") or ()]
               if i and str(i).isdigit()}
        orgs = {r["id"]: r["name"] for r in await conn.fetch(
            "SELECT id, name FROM wegov_orgs WHERE id = ANY($1::int[])", sorted(ids))} if ids else {}

        def org(i):
            return f"{orgs.get(int(i), '(not in the register)')} \u00b7 {i}" if i and str(i).isdigit() else "\u2014"

        out = []
        for x in names:
            pid, why, conf = self._proposal(x)
            # Short labels: the evidence column is narrow, and the value carries the detail.
            ev = [Evidence("Asking", _STATUS_ASK.get(x["status"], x["status"]))]
            if x.get("register"):
                ev.append(Evidence("Register says", org(x["register"]["org_id"]), "link",
                                   f"/admin/orgs/{x['register']['org_id']}"))
            for reason in x.get("flagged") or ():
                ev.append(Evidence("Why it is here", reason))
            if x.get("register_names"):
                ev.append(Evidence("That org's names", "; ".join(x["register_names"])))
            for c in sorted(x.get("choices") or (), key=lambda c: (-len(c["datasets"]), c["core_text"])):
                who = ", ".join(sorted({"manual": "person", "migrated": "person",
                                        "auto": "fuzzy", "llm": "LLM"}.get(m, m)
                                       for m in c["matched_by"]))
                ev.append(Evidence(f"Matched ({who})",
                                   f"{c['core_text']} \u2192 {org(c['org_id'])}, in {_n_datasets(len(c['datasets']))}",
                                   "link" if c["org_id"] else "text",
                                   f"/admin/orgs/{c['org_id']}" if c["org_id"] else ""))
            for sg in (x.get("suggestions") or ())[:3]:
                ev.append(Evidence(f"Close name ({sg['score']:.0%})",
                                   f"{sg['core_text']} \u2192 {org(sg['org_id'])}", "link",
                                   f"/admin/orgs/{sg['org_id']}"))
            options, seen = [], set()
            for i in ([pid] + [(x.get("register") or {}).get("org_id")]
                      + [c["org_id"] for c in x.get("choices") or ()]
                      + [s["org_id"] for s in x.get("suggestions") or ()]):
                if i and str(i).isdigit() and i not in seen:
                    seen.add(i)
                    options.append((str(i), org(i)))
            out.append(Item(
                queue=self.name, item_id=self.item_id_for(x["source_text"]),
                subject=x["source_text"],
                proposal=org(pid) if pid else "No suggestion: choose an org",
                proposal_value=pid, confidence=conf, why=why, evidence=tuple(ev),
                records=tuple({"dataset": d["name"], "current": d["core_text"] or "\u2014",
                               "by": d["matched_by"] or "\u2014", "rows": d["rows"]}
                              for d in x.get("datasets") or ()),
                record_columns=(("dataset", "Dataset", "left"), ("current", "Matched to now", "left"),
                                ("by", "By", "left"), ("rows", "Rows", "right")),
                records_note="Each dataset re-processes with the answer on the normalizer's next daily run.",
                amend_options=tuple(options)))
        return out

    async def amend_lookup(self, conn):
        """Every org a name may be matched to, for the reviewer's search box:
        live, and of a type the matching dictionary uses (orgaliases rule 1)."""
        try:
            import orgcore
        except ImportError:                             # pragma: no cover
            from modules import orgcore
        rows = await conn.fetch(
            """SELECT id, name FROM wegov_orgs
                WHERE retired_at IS NULL AND NOT (coalesce(type, '') = ANY($1::text[]))
                ORDER BY name""", list(orgcore.EXCLUDED_TYPES))
        return [(str(r["id"]), f"{r['name']} \u00b7 {r['id']}") for r in rows]

    @staticmethod
    def org_id_of(value) -> str:
        """The org id in an amend value: "170011021", or "Name \u00b7 170011021"
        as the search box sends it."""
        import re
        m = re.search(r"(\d{3,})\s*\)?\s*$", str(value or "").strip())
        if not m:
            raise ValueError(f"{value!r} names no org id: choose an org from the list")
        return m.group(1)

    async def _find(self, item_id):
        for fresh in (False, True):
            for x in (await self._report(fresh=fresh)).get("names") or ():
                if self.item_id_for(x["source_text"]) == item_id:
                    return x
        return None

    async def apply_live(self, conn, decision):
        try:
            import orgaliases
        except ImportError:                             # pragma: no cover
            from modules import orgaliases
        key = os.environ.get("NORMALIZER_API_KEY", "")
        if not key:
            raise ValueError("NORMALIZER_API_KEY is not set on the api: the answer cannot reach the normalizer")
        x = await self._find(decision.item_id)
        if x is None:
            raise ValueError("this name is no longer waiting: another answer or a re-process settled it")
        name = x["source_text"]
        alias = None
        if decision.verb == REJECT:
            body = {"source_text": name, "skip": True}
        else:
            if decision.verb == ACCEPT:
                org_id = self._proposal(x)[0]
                if not org_id:
                    raise ValueError("there is no suggestion to accept: choose an org and use the other button")
            else:
                org_id = self.org_id_of(decision.value)
            try:
                alias = await orgaliases.add(conn, name, int(org_id), decision.actor,
                                             f"org-names queue: {decision.note}".strip(": "))
            except orgaliases.Refused as exc:
                raise ValueError(str(exc))
            body = {"source_text": name, "org_id": str(org_id)}
        import httpx
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                r = await client.post(f"{self._base()}/names/orgs/resolve", json=body,
                                      headers={"X-API-Key": key})
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            # Never connected, so the request was never sent: rolling back is true.
            raise ValueError(f"the normalizer could not be reached ({type(exc).__name__}); nothing was changed")
        except httpx.HTTPError as exc:
            # ⚠ SENT, AND NO ANSWER (review 2026-11-14 L22): a timeout after the
            # normalizer applied the answer used to roll the decision and the alias back
            # and say "nothing was changed" while the datasets had changed. The request
            # may have been applied, so the decision and the register alias COMMIT (the
            # register is what every dataset re-reads at its refresh), and the result
            # says it is unconfirmed rather than claiming either outcome.
            _names_invalidate()
            logger.warning("[review] org-names %s: the normalizer did not answer (%s); "
                           "the decision is recorded and the re-match is unconfirmed",
                           decision.item_id, type(exc).__name__)
            return {"applied": False, "unconfirmed": True, "source_text": name,
                    "alias_added": bool(alias and alias.get("added")),
                    "warning": (f"The answer is recorded, but the normalizer did not confirm the "
                                f"re-match ({type(exc).__name__}): it may already have applied it. "
                                f"Reload: if the name is still waiting, answer it again.")}
        if r.status_code != 200:
            try:
                detail = r.json().get("detail")
            except Exception:                           # noqa: BLE001
                detail = r.text[:300]
            raise ValueError(f"the normalizer refused it ({r.status_code}): {detail}")
        _names_invalidate()
        out = r.json()
        return {"applied": True, "source_text": name, "org_id": out.get("org_id"),
                "datasets": out.get("datasets", []),
                "alias_added": bool(alias and alias.get("added"))}

    def seed_rows(self, item, decision):
        raise NotImplementedError("org-names has no seed: the register and the normalizer hold its answers")


# ---------------------------------------------------------------------------
# GROUP H (owner, 2026-10-20): the cases the classifier's rules cannot decide.
# docs/GROUP-H-CLASSIFIER-CURATION-PLAN.md §3. The classifier runs write each case
# into `classification_review_candidate` (modules/classificationcases owns it);
# a Digital Services reviewer decides it here; the decision writes ONE curated
# row live and one seed row, which the daily seed PR carries into git.
# ---------------------------------------------------------------------------

def _money(v) -> str:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return "—"
    return f"${x / 1e6:,.1f}M" if abs(x) >= 1e5 else f"${x:,.0f}"


# The candidate table's optional `source` (the technology builder writes it).
_SOURCES = {"passport": "PASSPort contract", "checkbook": "Checkbook-only master agreement"}


def _rule_label(rule) -> str:
    """techrules' rule id as words (`card_acceptance_payment_processing` -> "card
    acceptance payment processing"), or a dash when the builder named none."""
    return str(rule).replace("_", " ") if rule else "\u2014"


class _ClassificationCasesQueue(Queue):
    """One kind of classification case (cc.KINDS). Shared protocol:

      - items are the kind's rows in the candidate table, LARGEST VALUE FIRST;
      - a case the SEED settles (a row from before, or a decision that has
        landed) leaves the queue, unless a decision was recorded on it in the
        Workspace: those stay listed, as decided, so a reviewer can revisit one
        and the export can build its seed row (every queue's convention);
      - `apply_live` refuses an id that is not a case of this kind: the router
        records a decision for any id it is sent, and a curated row for a
        contract nobody asked about would bypass the queue;
      - `empty_note` says WHICH empty it is: no classifier run has written a
        case yet, or every case is decided. Never "nothing to review" for both.
    """
    case_kind = ""
    fills_from = cc.TABLE
    seed_in_git = True
    # ✅ Nothing public reads the candidate table: a case changes no page until a
    # reviewer's decision writes the curated row (the one writer per kind).
    safe_by_construction = True
    open_to_volunteers = False
    records_label = "Records"

    async def _rows(self, conn, limit):
        # ⚠ Every case, filtered, THEN limited (review 2026-11-14 M10): limited in SQL
        # first, the largest `limit` cases could all be settled in the seed, and the
        # page said "every case is settled" while smaller ones waited.
        rows = await cc.cases(conn, self.case_kind, limit=None)
        if not rows:
            return []
        seeded = await self.already_decided(conn)
        decided = {k.strip().lower() for k in await decisions_for(conn, self.name)}
        return [r for r in rows
                if self._key(r["item_key"]) not in seeded
                or r["item_key"].strip().lower() in decided
                or cc.is_conflict(r["reason"])][:limit]

    def _key(self, item_key) -> str:
        return (item_key or "").strip().lower()

    def seed_key(self, item):
        return self._key(item.item_id)

    async def empty_note(self, conn) -> str:
        n = (await cc.received(conn)).get(self.case_kind)
        if not n:
            return ("No cases yet: the classifier runs fill this queue, and none has "
                    "written a case to it so far.")
        return (f"Every case is settled: the classifier runs have written {n:,} "
                f"to this queue, and each one is decided.")

    async def _require_case(self, conn, item_id):
        if not await cc.table_exists(conn) or not await conn.fetchval(
                f"SELECT 1 FROM {cc.TABLE} WHERE kind = $1 AND item_key = $2",
                self.case_kind, item_id):
            raise ValueError(f"{item_id!r} is not a {self.case_kind} case in this queue")


class TechScopeCasesQueue(_ClassificationCasesQueue):
    name = "tech-scope-cases"
    case_kind = cc.TECHNOLOGY
    question = "Is this contract technology, under the owner's rulings?"
    verbs = (ACCEPT, AMEND)
    verb_labels = {ACCEPT: "Technology",
                   AMEND: "Not technology, under the ruling chosen above"}
    amend_label = "Ruling"
    amend_values = cc.TECH_RULINGS
    seed_path = cc.TECH_SEED

    async def already_decided(self, conn):
        """Contract ids contract_enrichment_curated.csv already rules on (the
        top-30 and segment reviews, and every decision that has landed)."""
        return frozenset(r[0].strip().lower() for r in _seed_rows_of(self.seed_path)
                         if r and r[0].strip() and r[0].strip().lower() != "contract_id")

    def in_seed(self, item_id, verb, rows, want=None):
        # The id AND the kind of answer: tech_relevant 1 for "technology", 0 for
        # "not technology". A row saying the opposite is a different decision. With
        # `want`, the note too: it names the owner's ruling a "not technology" rests on.
        key = (item_id or "").strip().lower()
        flag = "1" if verb == ACCEPT else "0"
        for row in rows:
            if row and row[0].strip().lower() == key and len(row) > 1:
                if want:
                    return self._answer_is(row, want, (1, 3))
                return row[1].strip() == flag
        return False

    async def _evidence(self, conn, keys):
        """{id: facts} in two queries (PASSPort, then Checkbook-only masters)."""
        out = {}
        if not keys:
            return out
        if await conn.fetchval("SELECT to_regclass('public.digital_contract_enrichment') IS NOT NULL"):
            have_contracts = await conn.fetchval("SELECT to_regclass('public.contracts') IS NOT NULL")
            # ⚠ contracts holds one row per AMENDMENT: one field each through a
            # LATERAL … LIMIT 1, never a JOIN (CLAUDE.md data rules).
            lateral = ("""LEFT JOIN LATERAL (
                              SELECT c.contract_title, c.vendor_name, c.agency
                                FROM contracts c WHERE c.contract_id = e.contract_id
                               ORDER BY c.current_amount DESC NULLS LAST LIMIT 1) c ON true"""
                       if have_contracts else
                       "LEFT JOIN LATERAL (SELECT NULL::text AS contract_title, NULL::text AS vendor_name, "
                       "NULL::text AS agency) c ON true")
            for r in await conn.fetch(f"""
                    SELECT e.contract_id, e.tech_relevant, e.function_category, e.rationale,
                           e.curated, c.contract_title, c.vendor_name, c.agency
                      FROM digital_contract_enrichment e {lateral}
                     WHERE e.contract_id = ANY($1::text[])""", list(keys)):
                out[r["contract_id"]] = dict(r, source="PASSPort contract")
        rest = [k for k in keys if k not in out]
        if rest and await conn.fetchval(
                "SELECT to_regclass('public.checkbook_masters') IS NOT NULL "
                "AND to_regclass('public.checkbook_master_enrichment') IS NOT NULL"):
            for r in await conn.fetch("""
                    SELECT m.contract_id, ce.tech_relevant, ce.function_category, ce.rationale,
                           NULL::boolean AS curated, m.purpose AS contract_title,
                           m.vendor AS vendor_name, m.agency
                      FROM checkbook_masters m
                      LEFT JOIN checkbook_master_enrichment ce ON ce.contract_id = m.contract_id
                     WHERE m.contract_id = ANY($1::text[])""", rest):
                out[r["contract_id"]] = dict(r, source="Checkbook-only master agreement")
        return out

    async def fetch(self, conn, limit=50):
        rows = await self._rows(conn, limit)
        facts = await self._evidence(conn, [r["item_key"] for r in rows])
        out = []
        for r in rows:
            f = facts.get(r["item_key"], {})
            tr = f.get("tech_relevant")
            verdict = ("No classifier verdict" if tr is None
                       else "Technology" if tr else "Not technology")
            if tr and f.get("function_category"):
                verdict += f" · {f['function_category']}"
            out.append(Item(
                queue=self.name, item_id=r["item_key"],
                subject=r["title"] or f.get("contract_title") or r["item_key"],
                proposal=f"Classifier: {verdict}",
                proposal_value=None if tr is None else ("technology" if tr else "not technology"),
                # ⚠ Every case is one the rules could NOT place: no confidence to claim.
                confidence="none",
                why=r["reason"] or "",
                evidence=(
                    Evidence("Contract id", r["item_key"], "code"),
                    Evidence("Source", f.get("source") or _SOURCES.get(r["source"] or "")
                             or "not found in either enrichment table"),
                    Evidence("Vendor", f.get("vendor_name") or "—"),
                    Evidence("Agency", f.get("agency") or "—"),
                    Evidence("value", _money(r["value"]), "money"),
                    Evidence("Classifier's verdict", verdict),
                    Evidence("Classifier's reason", f.get("rationale") or "—"),
                    Evidence("Why the rules could not decide", r["reason"] or "—"),
                    Evidence("Rule that matched", _rule_label(r["rule"])),
                    Evidence("Already curated", "yes" if f.get("curated") else "no"),
                )))
        return out

    async def live_holds(self, conn, decisions) -> dict:
        """{id: the enrichment row holds this verdict, curated}. One query per table."""
        ids = list(decisions)
        out = {}
        if ids and await conn.fetchval("SELECT to_regclass('public.digital_contract_enrichment') IS NOT NULL"):
            for r in await conn.fetch(
                    "SELECT contract_id, tech_relevant, curated FROM digital_contract_enrichment "
                    "WHERE contract_id = ANY($1::text[])", ids):
                out[r["contract_id"]] = bool(r["curated"]) and r["tech_relevant"] == (
                    decisions[r["contract_id"]]["verb"] == ACCEPT)
        rest = [i for i in ids if i not in out]
        if rest and await conn.fetchval("SELECT to_regclass('public.checkbook_master_enrichment') IS NOT NULL") \
                and cc.MASTER_CURATED_COLUMN in await cc._columns(conn, "checkbook_master_enrichment"):
            for r in await conn.fetch(
                    f"SELECT contract_id, tech_relevant, {cc.MASTER_CURATED_COLUMN} AS curated "
                    f"FROM checkbook_master_enrichment WHERE contract_id = ANY($1::text[])", rest):
                out[r["contract_id"]] = bool(r["curated"]) and r["tech_relevant"] == (
                    decisions[r["contract_id"]]["verb"] == ACCEPT)
        return out

    def _decision_args(self, decision):
        if decision.verb == ACCEPT:
            return True, None
        cc.check_ruling(decision.value, decision.note)
        return False, decision.value

    def seed_rows(self, item, decision):
        tech, ruling = self._decision_args(decision)
        # ⚠ EXACTLY ONE ROW: one contract, one verdict (test_classification_cases.py).
        return [cc.tech_seed_row(item.item_id, tech, ruling, decision.note)]

    async def apply_live(self, conn, decision):
        tech, ruling = self._decision_args(decision)
        await self._require_case(conn, decision.item_id)
        return await cc.write_technology(conn, decision.item_id, tech, ruling, decision.note)


class PublisherCasesQueue(_ClassificationCasesQueue):
    """The product lines the publisher build (build_license_families.py, modules/publishers)
    could not place: it writes them here as kind='publisher', source='publisher-build', and
    deletes only its own kind on each run. Item id = the product line's name."""
    name = cc.PUBLISHER_QUEUE
    case_kind = cc.PUBLISHER
    question = "Who publishes this product line?"
    # ⚠ A product line belongs to EXACTLY ONE publisher (owner ruling, 2026-10-20). A line
    # that bundles two makers' products is given to one of them (amend), or kept as its own
    # line (accept): never split, because splitting it would mean splitting its contracts.
    verbs = (AMEND, ACCEPT, REJECT)
    verb_labels = {AMEND: "Publisher is the one chosen or typed above",
                   ACCEPT: "Two publishers: keep it as its own product line",
                   REJECT: "Not a product (a generic name)"}
    amend_label = "Publisher"
    # A typed value beside the list (served to the view; App\Http\Controllers\Review
    # sends it in place of the picked one when it is filled in).
    amend_text = {
        "label": "Or type the publisher",
        "placeholder": "e.g. Esri",
        "hint": ("The company that makes the product, never the reseller that sells it. A "
                 "line belongs to one publisher: when it bundles two makers' products, "
                 "choose the main one, or keep it as its own product line."),
    }
    seed_path = cc.PUBLISHER_SEED
    records_label = "Products and vendors in this product line"

    @staticmethod
    def placeholder_row(row) -> bool:
        """A `review` row in the publisher seed is the build's "undecided" placeholder: a
        decision REPLACES it (export_review_decisions.placed_text), so a line keeps one row."""
        return len(row) > 2 and row[2].strip() == cc.PLACEHOLDER

    @staticmethod
    def _last_rows(rows) -> dict:
        """{folded line: its LAST seed row} (publishers.load_seed: a later row wins)."""
        out = {}
        for r in rows:
            if r and r[0].strip() and r[0].strip().lower() != "line":
                out[cc.family_norm(r[0])] = r
        return out

    async def already_decided(self, conn):
        """Lines the publisher seed DECIDES: any basis but the `review` placeholder."""
        return frozenset(k for k, r in self._last_rows(_seed_rows_of(self.seed_path)).items()
                         if not self.placeholder_row(r))

    def _key(self, item_key) -> str:
        return cc.family_norm(item_key)

    def in_seed(self, item_id, verb, rows, want=None):
        """Does the line's seed row give THIS kind of answer? Not a product: basis generic.
        Two publishers: its own name, reviewed. A publisher: another name, any deciding
        basis. With `want` (the row the decision would write), the publisher and basis
        themselves; without it (an item gone from the queue), the kind of answer only.
        The placeholder, or a row saying another kind, is not it."""
        key = cc.family_norm(item_id)
        r = self._last_rows(rows).get(key)
        if r is None or self.placeholder_row(r):
            return False
        if want:
            return any(cc.family_norm(r[1] if len(r) > 1 else "") == cc.family_norm(w[1] if len(w) > 1 else "")
                       and (r[2].strip() if len(r) > 2 else "") == str(w[2] if len(w) > 2 else "").strip()
                       for w in want)
        pub = r[1].strip() if len(r) > 1 else ""
        basis = r[2].strip() if len(r) > 2 else ""
        if verb == REJECT:
            return basis == cc.GENERIC
        if verb == ACCEPT:
            return basis == cc.REVIEWED and cc.family_norm(pub) == key
        return bool(pub) and basis not in (cc.GENERIC, cc.PLACEHOLDER) and cc.family_norm(pub) != key

    async def _evidence(self, conn, keys):
        """{line: {products, vendors, slug, publisher, near}} in three queries."""
        out = {k: {"products": [], "vendors": [], "slug": "", "publisher": "", "near": []} for k in keys}
        if not keys or not await conn.fetchval(
                "SELECT to_regclass('public.license_family') IS NOT NULL") \
                or "product_line" not in await cc._columns(conn, "license_family"):
            return out
        for r in await conn.fetch("""
                SELECT product_line, product_raw, contracts, slug, family FROM license_family
                 WHERE product_line = ANY($1::text[]) ORDER BY product_line, contracts DESC, product_raw""",
                list(keys)):
            o = out[r["product_line"]]
            o["products"].append({"what": "Product", "name": r["product_raw"], "contracts": r["contracts"]})
            o["slug"] = o["slug"] or (r["slug"] or "")
            o["publisher"] = o["publisher"] or (r["family"] or "")
        if await conn.fetchval("SELECT to_regclass('public.digital_contract_enrichment') IS NOT NULL "
                               "AND to_regclass('public.contracts') IS NOT NULL"):
            # One vendor per contract, through a LATERAL … LIMIT 1 (one row per amendment).
            for r in await conn.fetch("""
                    SELECT lf.product_line, c.vendor_name, count(DISTINCT e.contract_id) AS n
                      FROM license_family lf
                      JOIN digital_contract_enrichment e ON e.license_product = lf.product_raw AND e.is_license
                      LEFT JOIN LATERAL (
                           SELECT vendor_name FROM contracts c WHERE c.contract_id = e.contract_id
                            ORDER BY c.current_amount DESC NULLS LAST LIMIT 1) c ON true
                     WHERE lf.product_line = ANY($1::text[]) AND coalesce(c.vendor_name, '') <> ''
                     GROUP BY lf.product_line, c.vendor_name
                     ORDER BY lf.product_line, n DESC, c.vendor_name""", list(keys)):
                out[r["product_line"]]["vendors"].append({"what": "Vendor", "name": r["vendor_name"],
                                                          "contracts": r["n"]})
        # Publishers whose name shares the line's first word: the candidates a reviewer most
        # often picks ("IBM SPSS" -> "IBM"). Offered, never chosen for them.
        firsts = {k: k.split(" ")[0].upper() for k in keys if k.strip()}
        if firsts:
            for r in await conn.fetch("""
                    SELECT DISTINCT family FROM license_family
                     WHERE NOT is_generic AND split_part(upper(family), ' ', 1) = ANY($1::text[])
                     ORDER BY family""", sorted(set(firsts.values()))):
                for k, first in firsts.items():
                    if r["family"] != k and r["family"].split(" ")[0].upper() == first:
                        out[k]["near"].append(r["family"])
        return out

    async def fetch(self, conn, limit=50):
        rows = await self._rows(conn, limit)
        facts = await self._evidence(conn, [r["item_key"] for r in rows])
        out = []
        for r in rows:
            key = r["item_key"]
            f = facts.get(key) or {"products": [], "vendors": [], "slug": "", "publisher": "", "near": []}
            href = f"/sites/digital-services/products/{f['slug']}" if f["slug"] else ""
            ev = [Evidence("Product line", key),
                  Evidence("Publisher now", f["publisher"] or "\u2014"),
                  Evidence("value", _money(r["value"]), "money"),
                  Evidence("Products", str(len(f["products"])), "number"),
                  Evidence("Vendors", str(len(f["vendors"])), "number"),
                  Evidence("Why the rules could not decide", r["reason"] or "\u2014"),
                  Evidence("Found by", r["source"] or "\u2014")]
            if href:
                ev.append(Evidence("Publisher page", href, "link", href))
            out.append(Item(
                queue=self.name, item_id=key,
                subject=r["title"] or key,
                proposal="Publisher not known", proposal_value=None,
                confidence="none", why=r["reason"] or "",
                evidence=tuple(ev),
                records=tuple(f["products"] + f["vendors"][:15]),
                record_columns=(("what", "", "left"), ("name", "Name", "left"),
                                ("contracts", "Contracts", "right")),
                records_note=("Every product spelling in this product line, then the vendors that "
                              "sold it (up to 15). A vendor is often a reseller, not the publisher."),
                amend_options=tuple((n, n) for n in f["near"] if not cc.is_reseller(n))))
        return out

    async def amend_lookup(self, conn):
        """Every publisher a reviewer may choose: the publishers the build has DECIDED
        (never a line still waiting here, never a reseller)."""
        if not await conn.fetchval("SELECT to_regclass('public.license_family') IS NOT NULL"):
            return []
        decided = ("AND publisher_basis NOT IN ('review', 'unresolved')"
                   if "publisher_basis" in await cc._columns(conn, "license_family") else "")
        names = {r["family"] for r in await conn.fetch(
            f"SELECT DISTINCT family FROM license_family WHERE NOT is_generic {decided}")}
        return [(n, n) for n in sorted(names, key=str.lower) if not cc.is_reseller(n)]

    async def live_holds(self, conn, decisions) -> dict:
        """{line: license_family holds this decision}, one query."""
        if not decisions or not await conn.fetchval(
                "SELECT to_regclass('public.license_family') IS NOT NULL") \
                or "product_line" not in await cc._columns(conn, "license_family"):
            return {}
        rows = await conn.fetch(
            "SELECT product_line, array_agg(DISTINCT family) AS fams, bool_and(is_generic) AS generic, "
            "bool_and(publisher_basis = 'reviewed') AS reviewed FROM license_family "
            "WHERE product_line = ANY($1::text[]) GROUP BY product_line", list(decisions))
        have = {r["product_line"]: r for r in rows}
        out = {}
        for line, d in decisions.items():
            r = have.get(line)
            if r is None:
                out[line] = False
            elif d["verb"] == REJECT:
                out[line] = bool(r["generic"])
            else:
                try:
                    want = line if d["verb"] == ACCEPT else cc.parse_publisher(d.get("value"))
                except ValueError:
                    out[line] = False
                    continue
                out[line] = bool(r["reviewed"]) and list(r["fams"]) == [want]
        return out

    def seed_rows(self, item, decision):
        # ⚠ EXACTLY ONE ROW per line (test_classification_cases.py); it replaces the line's
        # `review` placeholder in the seed PR (test_publishers.py: one row per line).
        return [cc.publisher_seed_row(item.item_id, decision.verb, decision.value, decision.note)]

    @staticmethod
    def publisher_of(value) -> str:
        """The check an amend's value passes where it is applied (a value no list holds may
        be typed, so the list is no check): one publisher, never a reseller or a bundle."""
        return cc.parse_publisher(value)

    async def apply_live(self, conn, decision):
        if decision.verb == AMEND:
            self.publisher_of(decision.value)           # refuse before touching anything
        await self._require_case(conn, decision.item_id)
        return await cc.write_publisher(conn, decision.item_id, decision.verb,
                                        decision.value, decision.note)


def _hidden(q):
    q.hidden = True
    return q


class ExamNoListQueue(Queue):
    """Closed exam application windows that never reached an established list
    (owner, 2026-10-20: a Civil Service Reform task).

    Read from `exam_time_to_list` (build_time_to_list, weekly): one item per window
    (padded exam number, open, close) whose applications closed at least a YEAR ago
    and that no active or terminated list on its number followed: a list is usually
    established within that time (the site's median is 350 days), so a younger window
    is more likely pending than lost. Measured on prod 2026-10-20: 613 closed windows
    have no list, 156 of them closed within the last year, so 457 are listed. The published data cannot say why (the site's Time to hire, "Why half of
    exams cannot be followed"), so a reviewer records the reason they find. The
    answer is the record (review_decision): it changes no published figure.
    """
    name = "exam-no-list"
    question = "Why did this exam's application window never reach an established list?"
    kind = "data"
    open_to_volunteers = False
    seed_path = "database: review_decision (the answer is the record; no seed file)"
    seed_in_git = False
    record_in_database = True
    safe_by_construction = True
    verbs = (AMEND, DISMISS)
    verb_labels = {AMEND: "Record the reason chosen above", DISMISS: "Not a real window (a data error)"}
    amend_label = "Reason"
    amend_values = ("cancelled", "list-under-another-number", "no-eligible-candidates",
                    "not-yet-established", "unknown")
    MIN_DAYS_CLOSED = 365

    @staticmethod
    def item_id_for(exam_key, opened, closed) -> str:
        return f"{exam_key}-{opened:%Y%m%d}-{closed:%Y%m%d}"

    async def fetch(self, conn, limit=50):
        if not await conn.fetchval("SELECT to_regclass('public.exam_time_to_list') IS NOT NULL"):
            return []
        rows = await conn.fetch(f"""
            SELECT DISTINCT ON (exam_key, opened, closed) exam_key, exam_title, kind, opened, closed,
                   title_code, (current_date - closed) AS days_closed
              FROM exam_time_to_list
             WHERE established IS NULL AND closed <= current_date - {int(self.MIN_DAYS_CLOSED)}
             ORDER BY exam_key, opened, closed, title_code NULLS LAST""")
        rows = sorted(rows, key=lambda r: (r["closed"], r["exam_key"]), reverse=True)[:limit]
        try:
            from modules import examschedule
        except ImportError:                                 # pragma: no cover
            import examschedule
        out = []
        for r in rows:
            ny = examschedule.notice_year(r["opened"])
            notice = examschedule.NOE.format(year=ny, key=r["exam_key"]) if ny and r["exam_key"].isdigit() else ""
            ev = [Evidence("Exam", f"{r['exam_key']} · {r['exam_title'] or '—'}"),
                  Evidence("Applications", f"{r['opened']:%Y-%m-%d} to {r['closed']:%Y-%m-%d}"),
                  Evidence("Type or status", r["kind"] or "—"),
                  Evidence("Days since applications closed", str(r["days_closed"]), "number")]
            if r["title_code"]:
                ev.append(Evidence("Title", r["title_code"], "link", f"/t/{r['title_code']}/exams"))
            if notice:
                ev.append(Evidence("Notice of Examination", "DCAS's PDF", "link", notice))
            ev.append(Evidence("Exam schedule", "Databook's copy", "link", "/jobs-exams"))
            out.append(Item(queue=self.name, item_id=self.item_id_for(r["exam_key"], r["opened"], r["closed"]),
                            subject=f"Exam {r['exam_key']}: {r['exam_title'] or 'untitled'}",
                            proposal="no list found", proposal_value=None, confidence="none",
                            why="No active or terminated list on this exam number was established after "
                                "its applications closed.", evidence=ev))
        return out

    def seed_rows(self, item, decision):
        return []


class TitleNoSpecQueue(Queue):
    """Titles in use with no released DCAS specification (owner, 2026-10-20: a Civil
    Service Reform task).

    Read from `dashboard_data.json` `analysis.missing_specs` (api/generate_dashboard.py,
    rebuilt after each titles or positions ingest): 1,142 titles on 2026-10-20, each
    with its budgeted positions and people on the Civil List, largest first. The 941
    specification PDFs Databook holds came from one FOIL release, so a missing one may
    exist and be unreleased. A reviewer records what they find; the answer is the
    record and changes no published figure.
    """
    name = "title-no-spec"
    question = "Does a specification exist for this title, and where?"
    kind = "data"
    open_to_volunteers = False
    seed_path = "database: review_decision (the answer is the record; no seed file)"
    seed_in_git = False
    record_in_database = True
    safe_by_construction = True
    verbs = (AMEND, DISMISS)
    verb_labels = {AMEND: "Record what was found, chosen above", DISMISS: "Not a title in use (a data error)"}
    amend_label = "What was found"
    amend_values = ("exists-unreleased", "requested", "none-exists", "title-should-be-retired", "unknown")
    PATH = os.environ.get("DASHBOARD_OUTPUT", "/app/shared/dashboard_data.json")

    def _missing(self):
        """The titles with no released specification. ⚠ A missing or unreadable file is
        an ERROR, never an empty list (review 2026-11-14 L24): read as empty, it made
        the queue say there was nothing to review while 1,142 titles waited."""
        import json as _json
        try:
            with open(self.PATH, encoding="utf-8") as fh:
                data = _json.load(fh)
        except OSError as exc:
            raise QueueUnavailable(f"{self.name}: the titles file {self.PATH} cannot be read "
                                   f"({type(exc).__name__}); generate_dashboard.py writes it") from exc
        except ValueError as exc:
            raise QueueUnavailable(f"{self.name}: the titles file {self.PATH} is not valid JSON "
                                   f"({exc}); re-run generate_dashboard.py") from exc
        missing = (data.get("analysis") or {}).get("missing_specs") if isinstance(data, dict) else None
        if not isinstance(missing, list):
            raise QueueUnavailable(f"{self.name}: {self.PATH} has no analysis.missing_specs list; "
                                   f"re-run generate_dashboard.py")
        return missing

    async def fetch(self, conn, limit=50):
        rows = sorted(self._missing(), key=lambda r: (-(r.get("positions") or 0), -(r.get("people") or 0),
                                                      str(r.get("code"))))[:limit]
        out = []
        for r in rows:
            code = str(r.get("code") or "").strip()
            if not code:
                continue
            out.append(Item(queue=self.name, item_id=code, subject=f"{code} · {r.get('title') or '—'}",
                            proposal="no specification released", proposal_value=None, confidence="none",
                            why="The title is in use but none of the specifications DCAS released covers it.",
                            evidence=(Evidence("Title", code, "link", f"/t/{code}/description"),
                                      Evidence("Budgeted positions", f"{int(r.get('positions') or 0):,}", "number"),
                                      Evidence("People on the Civil List", f"{int(r.get('people') or 0):,}", "number"),
                                      Evidence("Title Specs analysis", "the site's page", "link",
                                               "/sites/civil-service-reform/titles/specifications"))))
        return out

    def seed_rows(self, item, decision):
        return []


class TitleLadderQueue(Queue):
    """The specifications whose Lines of Promotion the parser could not read with certainty, for a
    person to read against the spec (WORKSPACE-PLAN §4, the ladder's item 2; a Civil Service Reform
    task, 2026-12-02).

    Read from `title_spec.ladder = 'review'` (build_title_specs: the spec's From/To columns read
    apart, or its text): 13 of 923 specifications on 2026-12-02. A held spec publishes NO ladder
    step until a reviewer decides it (safe by construction: the Work tab and the title pages show
    the spec's own words meanwhile).

    A decision lands in `api/seed/title_promotion_ranks.csv` (the review-seed-pr workflow), each row
    naming the spec's title in `decided_for`: ACCEPT writes the codes the parser read, AMEND the ones
    the reviewer typed ("from 10251, 10252 to 10260"), REJECT one `no-ladder` row. The builder loads
    `reviewed` rows as ladder steps (source "reviewed") and skips `no-ladder` rows; a spec that later
    reads clearly keeps the spec's own steps (with_ranks: the specification is the authority).
    """
    name = "title-ladder"
    question = "Which titles does this specification say this title is promoted from, and to?"
    kind = "data"
    open_to_volunteers = False
    records_label = "The specification's Lines of Promotion"
    seed_path = "api/seed/title_promotion_ranks.csv"
    seed_in_git = True
    safe_by_construction = True
    verbs = (ACCEPT, AMEND, REJECT)
    verb_labels = {ACCEPT: "The codes read are right",
                   AMEND: "The lines of promotion are the ones typed above",
                   REJECT: "The specification states no line of promotion"}
    amend_label = "Lines of promotion"
    amend_text = {
        "label": "Type the lines of promotion",
        "placeholder": "from 10251, 10252 to 10260",
        "hint": ("Title codes as the specification gives them, five characters each. Leave a side "
                 "out (or write none) when the specification says None there."),
    }
    DECIDED_FOR = 5                  # the seed's `decided_for` column
    _CODE = re.compile(r"\b(\d{5}|\d{4}[A-Z])\b")

    @classmethod
    def parse_steps(cls, value, code=None):
        """("from" codes, "to" codes) from a typed reading: "from 10251, 10252 to 10260", either
        side optional or "none". Anything else on a side (a title name, a stray word) is refused,
        so a typo never becomes a half ladder."""
        v = re.sub(r"\s+", " ", str(value or "")).strip().upper()
        m = re.fullmatch(r"(?:FROM:? ?(?P<f>.*?))? ?(?:;? ?TO:? ?(?P<t>.*))?", v)
        if not v or not m or (m.group("f") is None and m.group("t") is None):
            raise ValueError("type the lines of promotion as: from 10251, 10252 to 10260")
        sides = []
        for side in (m.group("f") or "", m.group("t") or ""):
            rest = cls._CODE.sub(" ", side.replace("NONE", " "))
            if re.search(r"[A-Z0-9]", rest):
                raise ValueError(f"only title codes (or none) on each side, not {side.strip()!r}")
            codes = [c.rjust(5, "0") for c in cls._CODE.findall(side)]
            if code and code in codes:
                raise ValueError(f"{code} cannot be promoted from or to itself")
            sides.append(list(dict.fromkeys(codes)))
        return sides[0], sides[1]

    @staticmethod
    def reading(fc, tc) -> str:
        return f"from {', '.join(fc) or 'none'} to {', '.join(tc) or 'none'}"

    async def fetch(self, conn, limit=50):
        if not await conn.fetchval("SELECT to_regclass('public.title_spec') IS NOT NULL") or not await conn.fetchval(
                "SELECT count(*) FROM information_schema.columns WHERE table_name = 'title_spec' AND column_name = 'ladder'"):
            return []
        decided = await self.already_decided(conn)
        rows = await conn.fetch("""
            SELECT title_code, title, source_file, lines_of_promotion, ladder_from, ladder_to,
                   ladder_from_text, ladder_to_text
              FROM title_spec WHERE ladder = 'review' ORDER BY title_code""")
        out = []
        for r in rows:
            code = r["title_code"]
            if code in decided:
                continue
            fc, tc = (r["ladder_from"] or "").split(), (r["ladder_to"] or "").split()
            recs = []
            if r["ladder_from_text"] is not None or r["ladder_to_text"] is not None:
                recs = [{"side": "From", "text": r["ladder_from_text"] or "(blank)"},
                        {"side": "To", "text": r["ladder_to_text"] or "(blank)"}]
            elif r["lines_of_promotion"]:
                recs = [{"side": "As written", "text": r["lines_of_promotion"]}]
            out.append(Item(
                queue=self.name, item_id=code, subject=f"{code} · {r['title'] or '—'}",
                proposal=self.reading(fc, tc), proposal_value=self.reading(fc, tc), confidence="low",
                why=("The parser could not read this spec's lines of promotion with certainty: a side "
                     "says None beside a code, names a title with no code, or the two columns were not "
                     "split. Nothing is shown as this title's ladder until it is decided."),
                evidence=(Evidence("Title", code, "link", f"/t/{code}/description"),
                          Evidence("Specification file", r["source_file"] or "—")),
                records=tuple(recs), record_columns=(("side", "Side", "left"), ("text", "Text", "left")),
                records_note="Read it against the specification: a line that says None beside a code is "
                             "usually not a promotion."))
            if len(out) >= limit:
                break
        return out

    def seed_key(self, item) -> str:
        return item.item_id

    async def already_decided(self, conn):
        import csv as _csv
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "seed",
                            "title_promotion_ranks.csv")
        try:
            with open(path, encoding="utf-8", newline="") as fh:
                return frozenset((r.get("decided_for") or "").strip() for r in _csv.DictReader(fh)
                                 if (r.get("decided_for") or "").strip())
        except OSError as exc:
            raise QueueUnavailable(f"{self.name}: {path} cannot be read ({type(exc).__name__})") from exc

    async def on_decision(self, conn, decision):
        if decision.verb == AMEND:
            self.parse_steps(decision.value, decision.item_id)     # refuse a bad reading before it is recorded
        return None

    def seed_rows(self, item, decision):
        code = item.item_id
        note = (decision.note or "").strip() or f"read from the specification by {decision.actor}"
        if decision.verb == REJECT:
            return [[code, "", "no-ladder", "", note, code]]
        fc, tc = self.parse_steps(decision.value if decision.verb == AMEND else item.proposal_value, code)
        rows = [[f, code, "reviewed", "", note, code] for f in fc] + [[code, t, "reviewed", "", note, code] for t in tc]
        return rows or [[code, "", "no-ladder", "", note, code]]

    def in_seed(self, item_id, verb, rows, want=None):
        mine = [r for r in rows if len(r) > self.DECIDED_FOR and str(r[self.DECIDED_FOR]).strip() == item_id]
        if not mine:
            return False
        return not want or all(any(self._answer_is(r, [w], (0, 1, 2)) for r in mine) for w in want)


class ExamNoticeQueue(Queue):
    """Each Notice of Examination as an AI model read it, for a person to confirm against
    the notice (owner, 2026-10-29; a Civil Service Reform task).

    Read from `exam_notice` (build_exam_notices, weekly) and `exam_notice_check`
    (read_pdf_text.py: whether each value is in the notice's own text). One item per
    notice the model read and nobody has confirmed (tier 'ai'), the ones the check
    could not find first. The item id carries the notice's SHA-256, so a notice DCAS
    replaces is a new item: a confirmation never carries over to bytes nobody read.

    ACCEPT marks the notice `reviewed`: the exam pages draw the Reviewed mark.
    REJECT marks it `held`: every value the model read is hidden (examnotices.attach),
    leaving the notice's own text and the link to it, until DCAS changes the notice
    and the model reads it again. Applied live, in the decision's transaction.

    ⚠ Not safe by construction: the model's values are published, marked AI, before
    anyone looks (owner, 2026-10-27, item 8). This queue is how they stop being AI.
    """
    name = "exam-notices"
    question = "Does each value read from this Notice of Examination match the notice?"
    kind = "data"
    open_to_volunteers = False
    records_label = "Values read from the notice"
    seed_path = "database: exam_notice.tier (the decision is the record; no seed file)"
    seed_in_git = False
    record_in_database = True
    safe_by_construction = False
    verbs = (ACCEPT, REJECT)
    verb_labels = {ACCEPT: "Every value matches the notice: mark it Reviewed",
                   REJECT: "Something is wrong: hide the AI values (say what in the note)"}
    API_ORIGIN = "https://api.databook.nyc"
    FIELDS = (("fee_usd", "Fee"), ("fee_waiver", "Fee waiver"), ("test_kind", "Test"),
              ("test_date", "Test date"))

    @staticmethod
    def item_id_for(exam_key, notice_year, sha256) -> str:
        return f"{exam_key}-{int(notice_year)}-{(sha256 or '')[:12]}"

    @staticmethod
    def parse(item_id: str):
        try:
            key, year, sha = item_id.rsplit("-", 2)
            return key, int(year), sha
        except ValueError:
            raise ValueError(f"not an exam notice item: {item_id!r}")

    async def fetch(self, conn, limit=50):
        if not await conn.fetchval("SELECT to_regclass('public.exam_notice') IS NOT NULL"):
            return []
        checked = await conn.fetchval("SELECT to_regclass('public.exam_notice_check') IS NOT NULL")
        rows = await conn.fetch(f"""
            SELECT n.exam_key, n.notice_year, n.noe_url, n.sha256, n.fee_usd, n.fee_waiver, n.test_kind,
                   n.test_date, n.job_summary, n.requirements, n.model, n.extracted_at,
                   {"c.checks, c.sha256 AS checked_sha" if checked else "NULL::jsonb AS checks, NULL::text AS checked_sha"}
              FROM exam_notice n
              {"LEFT JOIN exam_notice_check c ON c.exam_key = n.exam_key AND c.notice_year = n.notice_year" if checked else ""}
             WHERE n.status = 'ok' AND n.tier = 'ai' AND n.sha256 IS NOT NULL""")
        import json as _json
        out = []
        for r in rows:
            checks = r["checks"]
            if isinstance(checks, str):
                try:
                    checks = _json.loads(checks)
                except ValueError:
                    checks = None
            if r["checked_sha"] != r["sha256"]:
                checks = None                      # a check of other bytes says nothing
            reqs = r["requirements"]
            if isinstance(reqs, str):
                try:
                    reqs = _json.loads(reqs)
                except ValueError:
                    reqs = []
            missing = [label for f, label in self.FIELDS if checks and checks.get(f) is False]
            values = []
            for f, label in self.FIELDS:
                v = r[f]
                if v is None or v == "":
                    continue
                shown = (f"${float(v):,.2f}".replace(".00", "") if f == "fee_usd"
                         else ("yes" if v else "no") if f == "fee_waiver" else str(v))
                found = None if not checks else checks.get(f)
                values.append({"field": label, "value": shown,
                               "check": {True: "in the notice's text", False: "NOT in the notice's text",
                                         None: "not checked"}[found]})
            if r["job_summary"]:
                values.append({"field": "What the job involves", "value": r["job_summary"], "check": "not checked"})
            for q in (reqs if isinstance(reqs, list) else []):
                values.append({"field": "Requirement", "value": str(q), "check": "not checked"})
            ev = [Evidence("Exam", f"{r['exam_key']} (notice year {r['notice_year']})"),
                  Evidence("Notice of Examination", "DCAS's PDF (the authority)", "link", r["noe_url"])]
            if checks is not None:
                # ⚠ The api's own host: a relative /get/... resolves on databook.nyc and 404s.
                ev.append(Evidence("The notice's own words", "machine-read text", "link",
                                   f"{self.API_ORIGIN}/get/exams/notice-text/{r['sha256']}?format=text"))
            ev.append(Evidence("Read by", f"{r['model'] or 'an AI model'}, {str(r['extracted_at'] or '')[:10]}"))
            if missing:
                ev.append(Evidence("Machine check", "Not found in the notice's text: " + ", ".join(missing)))
            out.append((len(missing), r["exam_key"], Item(
                queue=self.name, item_id=self.item_id_for(r["exam_key"], r["notice_year"], r["sha256"]),
                subject=f"Exam {r['exam_key']} notice ({r['notice_year']})",
                proposal="the AI model's reading", proposal_value=None,
                confidence="low" if missing else ("medium" if checks is None else "high"),
                why=("A value the model read is not in the notice's text: check it first."
                     if missing else "Each checked value was found in the notice's text; a person has not looked."
                     if checks is not None else "The notice's text has not been read yet."),
                evidence=ev, records=values,
                record_columns=(("field", "Field", "left"), ("value", "As the model read it", "left"),
                                ("check", "Machine check", "left")),
                records_note="Open the notice and compare each value; the requirements and summary are not machine-checked.")))
        out.sort(key=lambda x: (-x[0], x[1]))
        return [i for _, _, i in out[:limit]]

    async def apply_live(self, conn, decision):
        """ACCEPT -> tier 'reviewed', REJECT -> 'held', on exactly the bytes the item
        named. A notice whose bytes changed since refuses (ValueError rolls the
        recorded decision back): the confirmation was of a notice that is gone."""
        if decision.verb not in (ACCEPT, REJECT):
            return None
        key, year, sha = self.parse(decision.item_id)
        tier = "reviewed" if decision.verb == ACCEPT else "held"
        row = await conn.fetchrow(
            """UPDATE exam_notice SET tier = $4 WHERE exam_key = $1 AND notice_year = $2
                  AND left(sha256, 12) = $3 AND status = 'ok' RETURNING exam_key""", key, year, sha, tier)
        if row is None:
            raise ValueError("this notice has changed since it was listed: reload the queue")
        return {"applied": True, "tier": tier}

    def seed_rows(self, item, decision):
        return []


# ---------------------------------------------------------------------------
# ASK DATABOOK FEEDBACK (owner, 2026-11-23; docs/ASK-FEEDBACK-PLAN.md F3, F4): people's
# ratings of answers and artifacts, and the weekly themes drawn from them. Decided by the Managers
# of Improve Databook AI and admins (owner, 2026-11-25; admins only before): routers/review.py
# MANAGERS_ONLY. Nothing here is ever on a public page; the public summary (F5, on Improve Databook
# AI's site) reads counts and accepted theme titles only.
# ---------------------------------------------------------------------------

def _askfeedback():
    try:
        import askfeedback
    except ImportError:                                 # pragma: no cover
        from modules import askfeedback
    return askfeedback


async def _open_themes(conn, but=None) -> list:
    """The open themes a rating may join or a theme may merge into: (number, "#n title")."""
    rows = await conn.fetch("SELECT id, title FROM ask_feedback_theme WHERE status = 'open' AND id IS DISTINCT FROM $1 "
                            "ORDER BY created_at DESC LIMIT 30", but)
    return [(str(t["id"]), f"#{t['id']} {t['title']}") for t in rows]


async def _theme_of(conn, value, but=None) -> int:
    """The check an amend's theme passes where it is applied: an open theme, named by number."""
    try:
        tid = int(str(value).strip().lstrip("#").split()[0])
    except (ValueError, IndexError):
        raise ValueError("name the theme by its number")
    if tid == but or not await conn.fetchval("SELECT 1 FROM ask_feedback_theme WHERE id = $1 AND status = 'open'", tid):
        raise ValueError(f"no other open theme #{tid}")
    return tid


class AskFeedbackQueue(Queue):
    """One item per rating (item_id = its id): every one nobody has read, oldest first, then
    what was decided in the last two weeks. Read (noted), Add to a theme, or Dismiss. The rated
    turn is shown as the person saw it (owner decision 1: a rating shares it); the person is
    never named: a reviewer judges the rating, not who sent it."""
    name = "ask-feedback"
    kind = "moderation"
    question = "What does this rating tell us about Ask Databook?"
    records_label = "The rated answer"
    seed_path = "database: modules/askfeedback (no seed file)"
    seed_in_git = False
    record_in_database = True
    safe_by_construction = True
    accepts_public = False
    verbs = (ACCEPT, AMEND, DISMISS)
    verb_labels = {ACCEPT: "Read \u2014 noted", AMEND: "Add to a theme", DISMISS: "Dismiss"}
    amend_label = "Theme"
    _ready = False

    async def _ensure(self, conn):
        if not AskFeedbackQueue._ready:
            await _askfeedback().ensure(conn)
            AskFeedbackQueue._ready = True

    async def fetch(self, conn, limit=50):
        af = _askfeedback()
        await self._ensure(conn)
        rows = await conn.fetch(af.QUEUE_SQL, limit)
        themes = await _open_themes(conn)
        out = []
        for r in rows:
            snap = r["snapshot"]
            snap = json.loads(snap) if isinstance(snap, str) else (snap or {})
            thumb = "\U0001F44D" if r["rating"] == "up" else "\U0001F44E"
            reasons = ", ".join(af.REASONS[x] for x in r["reasons"] or [] if x in af.REASONS)
            if r["kind"] == "turn":
                about = str(snap.get("question") or "")
                said = str(snap.get("answer") or "")
                shown = [Evidence("Question", about), Evidence("Answer", said[:4000] + ("\u2026" if len(said) > 4000 else "")),
                         Evidence("Lookups", ", ".join(snap.get("tools") or []) or "none")]
                tables = [t.get("title") or t.get("id") for t in snap.get("tables") or [] if isinstance(t, dict)]
                if tables:
                    shown.append(Evidence("Tables shown", "; ".join(str(t) for t in tables)))
            elif r["kind"] == "helper":
                # An AI helper's run (docs/AI-HELPERS-PLAN.md §5): the request, the note and each card.
                about = str(snap.get("request") or "")
                cards = snap.get("cards") or []
                rated = snap.get("target")
                shown = [Evidence("Request", about),
                         Evidence("Details they gave", ", ".join(f"{k}: {v}" for k, v in (snap.get("inputs") or {}).items()) or "none"),
                         Evidence("Note", str(snap.get("note") or "") or "\u2014"),
                         Evidence("Suggestions", "; ".join(f"{c.get('title')} ({c.get('code')})"
                                                          + (f": {c.get('why')}" if c.get("why") else "") for c in cards) or "none"),
                         Evidence("Rated", f"the suggestion {rated}" if rated else "the whole run"),
                         Evidence("Lookups", ", ".join(snap.get("tools") or []) or "none")]
            else:
                about = f"Artifact: {snap.get('title') or ''} (version {snap.get('version')})"
                body = snap.get("body_md") or ""
                shown = [Evidence("Artifact", about),
                         Evidence("Its text" if body else "Its table",
                                  (body[:4000] if body else str((snap.get("table") or {}).get("title") or "")))]
            evidence = [Evidence("Where", af.surface(r)),
                        Evidence("Rating", f"{thumb} {'Useful' if r['rating'] == 'up' else 'Not useful'}"),
                        Evidence("What went wrong", reasons or "\u2014"),
                        Evidence("Their words", r["comment"] or "\u2014"),
                        *shown,
                        Evidence("Model", r["model"] or "\u2014"),
                        Evidence("Sent", _sent(r["created_at"])),
                        Evidence("Status", af.STATUS_LABELS.get(r["status"], r["status"])
                                 + (f": theme #{r['theme_id']} {r['theme_title']}" if r["theme_id"] else "")),
                        # An answer that should be a test question: the eval set changes only through a
                        # proposal another reviewer approves (test_eval_review.py).
                        (Evidence("Make it a test case", "A reviewer writes a case for the helper's suite "
                                  "(agent/helper_evals/<helper>.csv, a pull request), never copied from this run")
                         if r["kind"] == "helper" else
                         Evidence("Make it a test question", "Propose it on the test questions page", "link",
                                  "/review/evals/questions"))]
            out.append(Item(
                queue=self.name, item_id=str(r["id"]),
                subject=f"{thumb} {af.surface(r)} \u00b7 {about[:120]}",
                proposal=(r["comment"] or reasons or ("Useful" if r["rating"] == "up" else "Not useful"))[:140],
                proposal_value={"status": r["status"], "rating": r["rating"], "theme_id": r["theme_id"]},
                confidence="none", why="a person rated this answer",
                evidence=tuple(evidence), proposed_by=GENERATOR, amend_options=tuple(themes)))
        return out

    def seed_key(self, item):
        return item.item_id

    async def _row(self, conn, item_id):
        try:
            rid = int(item_id)
        except (TypeError, ValueError):
            return None
        await self._ensure(conn)
        return await conn.fetchrow(_askfeedback().ROW_SQL, rid)

    async def submitted_by(self, conn, item_id):
        r = await self._row(conn, item_id)
        return r["person_id"] if r else None

    async def on_decision(self, conn, decision):
        af = _askfeedback()
        r = await self._row(conn, decision.item_id)
        if r is None:
            raise ValueError(f"no such rating: {decision.item_id!r}")
        theme = await self.theme_of(conn, decision.item_id, decision.value) if decision.verb == AMEND else None
        status = {ACCEPT: "triaged", AMEND: "in_theme", DISMISS: "dismissed"}.get(decision.verb)
        if status is None:
            raise ValueError(f"{decision.verb!r} does not apply to a rating")
        await conn.fetchrow(af.TRIAGE_SQL, r["id"], status, theme)
        return {"status": status, "feedback_id": r["id"], "theme_id": theme}

    async def amend_lookup(self, conn):
        """The open themes a rating may join; `theme_of` is the check where it is applied."""
        return await _open_themes(conn)

    async def theme_of(self, conn, item_id, value) -> int:
        return await _theme_of(conn, value)

    def seed_rows(self, item, decision):
        raise NotImplementedError("ask-feedback has no seed: ratings live in the askfeedback table")


class AskFeedbackThemesQueue(Queue):
    """One item per theme the weekly job drafted (ask_feedback_insights.py). Accept files its ideas
    as Ops site tasks (decision 6) and marks the theme Reviewed; Merge folds it into another
    theme; Dismiss closes it. A model's words are marked AI until a person accepts them."""
    name = "ask-feedback-themes"
    kind = "moderation"
    question = "Is this a real theme, and should its ideas become tasks?"
    records_label = "The ratings in this theme"
    seed_path = "database: modules/askfeedback (no seed file)"
    seed_in_git = False
    record_in_database = True
    safe_by_construction = True
    accepts_public = False
    verbs = (ACCEPT, AMEND, DISMISS)
    verb_labels = {ACCEPT: "Accept \u2014 its ideas become tasks on Improve Databook AI's site", AMEND: "Merge into another theme",
                   DISMISS: "Dismiss"}
    amend_label = "Theme"
    TASK_PROJECT = "databook-ai"     # the project that governs this queue (its Managers decide it)

    async def fetch(self, conn, limit=50):
        af = _askfeedback()
        await AskFeedbackQueue()._ensure(conn)
        rows = await conn.fetch(af.THEMES_QUEUE_SQL, limit)
        out = []
        for t in rows:
            counts = t["counts"]
            counts = json.loads(counts) if isinstance(counts, str) else (counts or {})
            ideas = t["ideas"]
            ideas = json.loads(ideas) if isinstance(ideas, str) else (ideas or [])
            ratings = await conn.fetch(af.THEME_RATINGS_SQL, t["id"])
            records = []
            for r in ratings:
                snap = r["snapshot"]
                snap = json.loads(snap) if isinstance(snap, str) else (snap or {})
                records.append({"rating": "\U0001F44D" if r["rating"] == "up" else "\U0001F44E",
                                "about": str(snap.get("question") or snap.get("title") or "")[:160],
                                "comment": (r["comment"] or "")[:300]})
            mark = {"ai": "Drafted by an AI model: check it", "calculated": "Counted, no model",
                    "reviewed": "Reviewed by a person"}[t["tier"]]
            evidence = [Evidence("Summary", t["summary"]), Evidence("Where it came from", mark),
                        Evidence("Ratings", str(counts.get("ratings", len(ratings))), "number"),
                        Evidence("With a comment", str(counts.get("with_comment", 0)), "number"),
                        Evidence("Lookups involved", ", ".join(f"{k} ({v})" for k, v in (counts.get("tools") or {}).items()) or "\u2014")]
            evidence += [Evidence(f"Idea {i + 1}", idea) for i, idea in enumerate(ideas)]
            if t["tasks"]:
                evidence.append(Evidence("Became Ops tasks", ", ".join(f"#{n}" for n in t["tasks"]), "link",
                                         SiteCommentsQueue._ps().site_root(self.TASK_PROJECT) + "/tasks"))
            others = await _open_themes(conn, but=t["id"])
            out.append(Item(
                queue=self.name, item_id=str(t["id"]), subject=f"#{t['id']} {t['title']}",
                proposal="; ".join(ideas)[:140] or t["summary"][:140],
                proposal_value={"status": t["status"], "tier": t["tier"], "ideas": len(ideas)},
                confidence="none", why=f"the week of {t['week']}: {counts.get('ratings', 0)} ratings",
                evidence=tuple(evidence), records=tuple(records),
                record_columns=(("rating", "", "left"), ("about", "About", "left"), ("comment", "Their words", "left")),
                proposed_by=GENERATOR, amend_options=tuple(others)))
        return out

    def seed_key(self, item):
        return item.item_id

    async def on_decision(self, conn, decision):
        af = _askfeedback()
        try:
            tid = int(decision.item_id)
        except (TypeError, ValueError):
            raise ValueError(f"not a theme id: {decision.item_id!r}")
        t = await conn.fetchrow(af.THEME_ROW_SQL, tid)
        if t is None or t["status"] != "open":
            raise ValueError(f"no open theme #{tid}")
        note = " ".join((decision.note or "").split())[:2000] or None
        if decision.verb == DISMISS:
            await conn.execute("UPDATE ask_feedback_theme SET status = 'dismissed', decided_by = $2, decided_at = now(), "
                               "note = $3 WHERE id = $1", tid, decision.actor, note)
            return {"status": "dismissed", "theme_id": tid}
        if decision.verb == AMEND:
            into = await self.theme_of(conn, decision.item_id, decision.value)
            await conn.execute("UPDATE ask_feedback SET theme_id = $2, updated_at = now() WHERE theme_id = $1", tid, into)
            await conn.execute("UPDATE ask_feedback_theme SET status = 'merged', merged_into = $2, decided_by = $3, "
                               "decided_at = now(), note = $4 WHERE id = $1", tid, into, decision.actor, note)
            return {"status": "merged", "theme_id": tid, "into": into}
        if decision.verb != ACCEPT:
            raise ValueError(f"{decision.verb!r} does not apply to a theme")
        ideas = t["ideas"]
        ideas = json.loads(ideas) if isinstance(ideas, str) else (ideas or [])
        numbers = await self._file_tasks(conn, dict(t), ideas, decision.actor)
        await conn.execute("UPDATE ask_feedback_theme SET status = 'accepted', tier = 'reviewed', tasks = $2::int[], "
                           "decided_by = $3, decided_at = now(), note = $4 WHERE id = $1",
                           tid, numbers, decision.actor, note)
        return {"status": "accepted", "theme_id": tid, "tasks": numbers}

    async def _file_tasks(self, conn, theme: dict, ideas, actor: str) -> list:
        """Each idea as an Ops site task (decision 6), through sitetasks.create, its one write path.
        Only a Manager of the project decides here (routers/review.py MANAGERS_ONLY, admins included), so
        its tasks go on that project's OWN site, whose Managers they are."""
        if not ideas:
            return []
        try:
            import sitetasks
        except ImportError:                             # pragma: no cover
            from modules import sitetasks
        m = re.fullmatch(r"person:(\d+)", actor or "")
        if m is None:
            raise ValueError("a theme is accepted by a signed-in Manager of the project")
        access = {"member": True, "manager": True, "project_admin": True}
        numbers = []
        for idea in ideas:
            task = await sitetasks.create(conn, self.TASK_PROJECT, int(m.group(1)), access, {},
                                          _askfeedback().idea_task(theme, idea))
            numbers.append(int(task["number"]))
        return numbers

    async def amend_lookup(self, conn):
        """The open themes one may merge into; `theme_of` is the check where it is applied."""
        return await _open_themes(conn)

    async def theme_of(self, conn, item_id, value) -> int:
        try:
            own = int(item_id)
        except (TypeError, ValueError):
            own = None
        return await _theme_of(conn, value, but=own)

    async def submitted_by(self, conn, item_id):
        """A theme is the weekly job's draft, never one person's submission: nobody is barred.
        (Each rating in it is its own item in ask-feedback, where its sender is.)"""
        return None

    def seed_rows(self, item, decision):
        raise NotImplementedError("ask-feedback-themes has no seed: themes live in the askfeedback tables")


REGISTRY = {q.name: q for q in (OrgMatchingQueue(), ProgramNameQueue(),
                                LicenseReplacementQueue(),
                                ContractAnnotationQueue(), DataAnswersQueue(),
                                ContractReviewQueue(), OrgNamesQueue(),
                                SiteCommentsQueue(),
                                # reports of a problem with a page (owner, 2026-10-30)
                                PageReportsQueue(),
                                # Civil Service Reform's tasks (owner, 2026-10-20)
                                ExamNoListQueue(), TitleNoSpecQueue(), ExamNoticeQueue(),
                                # the promotion ladder's held specifications (2026-12-02)
                                TitleLadderQueue(),
                                # group H (owner, 2026-10-20): Digital Services
                                TechScopeCasesQueue(), PublisherCasesQueue(),
                                # owner ruling 5 (2026-10-21): assessments that lost their unit
                                AssessmentRehomeQueue(),
                                # owner ruling 2 (plan step 5): the AI-coding assessments
                                AiCodingQueue(),
                                # Ask Databook feedback (owner, 2026-11-23): Improve Databook AI's Managers (11-25)
                                AskFeedbackQueue(), AskFeedbackThemesQueue(),
                                # merged into org-matching (owner, 2026-10-08): listed
                                # nowhere, their decisions and pages kept
                                _hidden(NychaVendorQueue()), _hidden(OrgVendorQueue()))}


def health(received=None):
    """⚠ Report every queue whose decisions would NOT survive a rebuild.

    This exists because the failure it names is silent and expensive. A review
    tool that makes it cheap to produce decisions must make it obvious where they
    are kept, or it makes LOSING them cheap too.

    ⚠ The original example — 214 NYCHA decisions living only on the prod box — is
    FIXED (#320 rescued them into api/seed/). Every queue currently reports
    in_git, so this returns no findings today. That is the desired state, not a
    reason to delete the check: the next queue somebody adds is the one it is for.
    """
    out = []
    for q in REGISTRY.values():
        row = {"queue": q.name, "seed": q.seed_path, "in_git": q.seed_in_git,
               "record_in_database": q.record_in_database,
               "durable": q.seed_in_git or q.record_in_database,
               "safe_by_construction": q.safe_by_construction}
        # ⚠ A queue FILLED BY ANOTHER JOB (group H: the classifier runs write
        # classification_review_candidate) says so, and `measured_health` says
        # whether that job has ever written to it. An empty queue whose filler
        # never ran and one whose cases are all decided must not read alike.
        fills = getattr(q, "fills_from", "")
        if fills:
            row["fills_from"] = fills
            n = (received or {}).get(q.name, "unmeasured")
            row["received"] = n
            row["never_received"] = n in (0, None)
            if row["never_received"]:
                row["note"] = (f"{q.name} has never received an item: nothing has written a "
                               f"{getattr(q, 'case_kind', '') or 'case'} row to {fills} yet")
        out.append(row)
    return out


async def measured_health(conn):
    """health(), with what each filled queue has received counted in the database."""
    got = await cc.received(conn)
    return health({q.name: got.get(getattr(q, "case_kind", ""))
                   for q in REGISTRY.values() if getattr(q, "fills_from", "")})


# ---------------------------------------------------------------------------
# Where a decision lands BEFORE it reaches a seed.
# ---------------------------------------------------------------------------

# ⚠⚠ THE APP CANNOT COMMIT, SO THIS TABLE IS THE FIRST STOP, NOT THE LAST.
# Measured on prod 2026-08-29: `git push --dry-run` on the box is refused — the
# deploy key is read-only. Decisions therefore land here, attributably, and a
# human exports them to the version-controlled seed as a pull request. That is
# the design (docs/REVIEW-APP-SCOPE.md §6.2), not a limitation to route around:
# every curated change still passes code review, and no web-facing process holds
# a credential that can write to the repository.
SCHEMA = """
CREATE TABLE IF NOT EXISTS review_decision (
    queue       text        NOT NULL,
    item_id     text        NOT NULL,
    verb        text        NOT NULL,
    value       text,
    note        text,
    actor       text        NOT NULL,
    decided_at  timestamptz NOT NULL DEFAULT now(),
    exported_at timestamptz,
    PRIMARY KEY (queue, item_id)
);
CREATE INDEX IF NOT EXISTS idx_review_decision_queue ON review_decision (queue);
CREATE INDEX IF NOT EXISTS idx_review_decision_export ON review_decision (exported_at);
CREATE TABLE IF NOT EXISTS review_decision_event (
    id          bigserial   PRIMARY KEY,
    queue       text        NOT NULL,
    item_id     text        NOT NULL,
    verb        text        NOT NULL,
    value       text,
    note        text,
    actor       text        NOT NULL,
    decided_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_review_decision_event_item
    ON review_decision_event (queue, item_id, decided_at);
INSERT INTO review_decision_event (queue, item_id, verb, value, note, actor, decided_at)
SELECT d.queue, d.item_id, d.verb, d.value, d.note, d.actor, d.decided_at
  FROM review_decision d
 WHERE NOT EXISTS (SELECT 1 FROM review_decision_event e
                    WHERE e.queue = d.queue AND e.item_id = d.item_id);
"""

# ⚠⚠ TWO TABLES, ONE TRUTH. `review_decision_event` is the append-only history:
# nothing in this codebase UPDATEs or DELETEs it (test_review_decision_history.py
# walks the tree). `review_decision` is the CURRENT answer per item, kept because
# the export and every queue page read one row per item. Both are written in one
# transaction by `record()`, so the current row is always the newest event.
# The INSERT…SELECT above backfills an event for any decision made before the
# history existed (idempotent: it only fills items with no event at all), so no
# item's history starts empty.


# Which seed PR carries a decision (the daily seed PR, .github/workflows/
# review-seed-pr.yml, records it through POST /review/seed-sync/pr). Reset by
# `record()` when the decision changes, so a changed mind never inherits the PR
# that carried the answer it replaced.
EXPORT_PR_COLUMNS = (("export_pr", "integer"), ("export_pr_at", "timestamptz"))

# What the decider was shown (review 2026-11-14 M8): Decision.proposal_sig and the
# proposal_value as text (seen_text). NULL on a decision recorded before them.
PROPOSAL_COLUMNS = (("proposal_sig", "text"), ("proposal_seen", "text"))


async def ensure_schema(conn):
    for stmt in [s.strip() for s in SCHEMA.split(";") if s.strip()]:
        await conn.execute(stmt)
    # ⚠ Checked BEFORE altering, never `ADD COLUMN IF NOT EXISTS` on every call:
    # that takes an ACCESS EXCLUSIVE lock each time even when the column exists,
    # and this runs on every queue page. (Deploy step: the ALTER runs on prod
    # by hand before the api rebuild — CLAUDE.md "new column".)
    for table, cols in (("review_decision", EXPORT_PR_COLUMNS + PROPOSAL_COLUMNS),
                        ("review_decision_event", PROPOSAL_COLUMNS)):
        have = await conn.fetchval(
            "SELECT count(*) FROM information_schema.columns "
            "WHERE table_name = $2 AND column_name = ANY($1::text[])",
            [c for c, _ in cols], table)
        if have is not None and int(have) < len(cols):
            await conn.execute(f"ALTER TABLE {table} " + ", ".join(
                f"ADD COLUMN IF NOT EXISTS {c} {t}" for c, t in cols))


async def record(conn, queue_name: str, decision: Decision):
    """Persist ONE decision: append it to the history, and make it current.

    ⚠ A reviewer changing their mind is normal. The CURRENT table keeps one row
    per item, because the export reads it and two rows for one item would be an
    ambiguity nothing downstream could resolve; `exported_at` resets to NULL on
    a change, so a revised decision is exported again. The earlier answer is NOT
    lost: every decision is appended to `review_decision_event` first, in the
    same transaction, so the history can never disagree with the current row.

    ⚠ `actor` is NOT NULL and is never defaulted here. An unattributed decision
    is the shared-account defect this table exists to avoid; the caller supplies
    it from the authenticated session.
    """
    if not (decision.actor or "").strip():
        raise ValueError("a decision must carry an actor; refusing to record it "
                         "unattributed")
    await ensure_schema(conn)
    sig = (getattr(decision, "proposal_sig", "") or "").strip() or None
    args = (queue_name, decision.item_id, decision.verb,
            None if decision.value is None else str(decision.value),
            decision.note or "", decision.actor.strip(),
            sig, seen_text(getattr(decision, "seen", None)) if sig else None)
    async with conn.transaction():
        await conn.execute(
            """INSERT INTO review_decision_event
                    (queue, item_id, verb, value, note, actor, decided_at, proposal_sig, proposal_seen)
               VALUES ($1,$2,$3,$4,$5,$6, now(), $7, $8)""", *args)
        await conn.execute(
            """INSERT INTO review_decision
                    (queue, item_id, verb, value, note, actor, decided_at, exported_at,
                     proposal_sig, proposal_seen)
               VALUES ($1,$2,$3,$4,$5,$6, now(), NULL, $7, $8)
               ON CONFLICT (queue, item_id) DO UPDATE
                  SET verb = EXCLUDED.verb, value = EXCLUDED.value,
                      note = EXCLUDED.note, actor = EXCLUDED.actor,
                      decided_at = now(), exported_at = NULL,
                      export_pr = NULL, export_pr_at = NULL,
                      proposal_sig = EXCLUDED.proposal_sig,
                      proposal_seen = EXCLUDED.proposal_seen""", *args)
        # ⚠⚠ THE DECISION TAKES EFFECT HERE, in the same transaction that
        # records it (owner, 2026-10-08) — not after export, PR, merge, pull and
        # a rebuild that, for NYCHA, runs monthly. Here rather than in the
        # router because three paths record a decision (a reviewer, a moderator
        # accepting a volunteer's answer, a trusted volunteer) and each must
        # apply it. A queue that cannot apply live has no `apply_live`.
        q = REGISTRY.get(queue_name)
        live = getattr(q, "apply_live", None)
        return await live(conn, decision) if live else None


async def history_for(conn, queue_name: str) -> dict:
    """{item_id: [{verb, value, note, actor, decided_at}, … newest first]}."""
    await ensure_schema(conn)
    rows = await conn.fetch(
        """SELECT item_id, verb, value, note, actor, decided_at
             FROM review_decision_event WHERE queue = $1
            ORDER BY item_id, decided_at DESC, id DESC""", queue_name)
    out = {}
    for r in rows:
        out.setdefault(r["item_id"], []).append({
            "verb": r["verb"], "value": r["value"], "note": r["note"],
            "actor": r["actor"],
            "decided_at": r["decided_at"].isoformat() if r["decided_at"] else None})
    return out


async def decisions_for(conn, queue_name: str) -> dict:
    """{item_id: {verb, value, note, actor, decided_at, exported, proposal_sig, seen}}
    for a queue. `proposal_sig`/`seen` are what the decider was shown ("" / None on a
    decision recorded before 2026-11-14): the export builds its row from them
    (review 2026-11-20 M16), never from whatever the item proposes now."""
    await ensure_schema(conn)
    rows = await conn.fetch(
        """SELECT item_id, verb, value, note, actor, decided_at, exported_at,
                  proposal_sig, proposal_seen
             FROM review_decision WHERE queue = $1""", queue_name)
    return {r["item_id"]: {"verb": r["verb"], "value": r["value"],
                           "note": r["note"], "actor": r["actor"],
                           "decided_at": r["decided_at"].isoformat()
                           if r["decided_at"] else None,
                           "exported": r["exported_at"] is not None,
                           "proposal_sig": r.get("proposal_sig") or "",
                           "seen": r.get("proposal_seen")}
            for r in rows}


# ---------------------------------------------------------------------------
# Decisions that apply before they reach git, and where each one is.
# ---------------------------------------------------------------------------

def _merged_name():
    return OrgMatchingQueue.name


async def source_decisions(conn, source_name: str) -> dict:
    """{source item id: the NEWEST decision on it} for one MatchQueue source,
    recorded under the source's own name (before 2026-10-08) or under the
    merged queue as `<source>:<id>`. Each: verb, note, actor, decided_at
    (datetime), exported (bool), queue, item_id (as recorded)."""
    await ensure_schema(conn)
    prefix = f"{source_name}:"
    rows = await conn.fetch(
        """SELECT queue, item_id, verb, value, note, actor, decided_at, exported_at,
                  proposal_sig, proposal_seen
             FROM review_decision
            WHERE queue = $1 OR (queue = $2 AND left(item_id, length($3)) = $3)""",
        source_name, _merged_name(), prefix)
    out = {}
    for r in rows:
        recorded_id = r["item_id"]
        queue = r.get("queue") or source_name
        key = recorded_id if queue == source_name else recorded_id[len(prefix):]
        d = {"verb": r["verb"], "note": r["note"] or "", "actor": r["actor"],
             "decided_at": r["decided_at"], "exported": r["exported_at"] is not None,
             "queue": queue, "item_id": recorded_id,
             # what the decider was shown (M8); None/"" on a decision from before it
             "proposal_sig": r.get("proposal_sig") or "", "seen": r.get("proposal_seen")}
        prev = out.get(key)
        if prev is None or (d["decided_at"] and prev["decided_at"] and d["decided_at"] > prev["decided_at"]):
            out[key] = d
    return out


def _reflects(state, verb) -> bool:
    """Does a crosswalk row's (curated, linked) hold this decision?"""
    return bool(state) and state[0] and state[1] == (verb == ACCEPT)


async def apply_recorded(conn, source) -> dict:
    """THE BUILDERS' DATABASE TIER: re-apply recorded decisions after the seed's
    curated tier, so a rebuild can never undo a decision that has not reached
    the seed the box holds. Also run by hand (`export_review_decisions.py
    org-matching --apply-live`).

    Which one wins, and why:
      - a decision NOT YET EXPORTED wins over the seed. It is the newest human
        answer: recording resets `exported_at`, and an exported decision is one
        whose row main already holds. A changed mind is exactly this case.
      - an EXPORTED decision whose seed row now says something else yields to
        the seed: someone edited the seed by hand after the export, and the
        seed is the record.
      - a row that already holds the answer is not rewritten, so the seed's
        curated prose (`curated_note`) is never replaced by a decision's note.
      - a YES re-applies only to the supplier it was decided on (`changed` when the
        candidate moved; `unverified` when the decision predates that record).
    Returns {"applied": [...], "already": n, "seed_wins": [...], "failed": [...],
    "changed": [...], "unverified": [...]}."""
    decided = await source_decisions(conn, source.name)
    rows = _seed_rows_of(source.seed_path)
    seed_keys = {r[0].strip().lower() for r in rows if r and r[0].strip()}
    state = await source.live_state(conn, list(decided))
    out = {"applied": [], "already": 0, "seed_wins": [], "failed": [], "changed": [], "unverified": []}
    for key, d in sorted(decided.items()):
        if d["verb"] not in (ACCEPT, REJECT):
            continue
        if d["exported"] and key.strip().lower() in seed_keys \
                and not source.in_seed(key, d["verb"], rows):
            out["seed_wins"].append(key)
            continue
        st = state.get(key)
        if _reflects(st, d["verb"]) and not (
                d["verb"] == ACCEPT and d.get("proposal_sig") and len(st) > 2 and st[2] != d.get("seen")):
            out["already"] += 1
            continue
        # ⚠ A YES is re-applied only to the supplier its decider was SHOWN (review
        # 2026-11-14 M8): a rebuild that changed the candidate must not turn a recorded
        # YES into a link nobody looked at. A YES recorded before decisions carried
        # what they were shown cannot be checked, so it is NOT re-applied: the build
        # names it (`unverified`), and its item stays listed with the decision, which
        # export_status reports as not applied, until a reviewer decides it again. A NO
        # is re-applied either way: it only holds a candidate back, never links one.
        if d["verb"] == ACCEPT and not d.get("proposal_sig"):
            out["unverified"].append(key)
            continue
        try:
            eff = await source.apply_live(conn, Decision(
                item_id=key, verb=d["verb"], note=d["note"], actor=d["actor"] or "recorded",
                proposal_sig=d.get("proposal_sig") or "", seen=d.get("seen")))
        except ProposalChanged as exc:
            out["changed"].append(f"{key}: {exc}")
            continue
        except ValueError as exc:
            out["failed"].append(f"{key}: {exc}")
            continue
        (out["applied"] if eff and eff.get("applied") else out["failed"]).append(key)
    return out


# The stages a decision passes through on its way into git, in order, with
# the words the Workspace shows. ⚠ Each is MEASURED (export_status), never
# inferred from a later step having been scheduled.
STAGES = (
    ("recorded", "Recorded, not applied yet"),
    ("applied", "Applied live"),
    ("in_pr", "In seed PR, awaiting merge"),
    ("in_main", "In main, awaiting deploy"),
    ("deployed", "Deployed"),
    ("conflict", "Differs from the seed: merge by hand"),
)


def _can_tell(q) -> bool:
    """Can this queue say from an item id whether a seed holds a decision?"""
    # By name, not identity: tests (and the export) may hold this module loaded
    # under a second name, whose Queue is a different class object.
    return getattr(type(q).in_seed, "__qualname__", "") != "Queue.in_seed"


async def export_status(conn, q) -> dict:
    """Where each of this queue's decisions is, measured:

      deployed   the box's checkout seed (/app/seed, bind-mounted) holds it
      conflict   that seed has a row for the item saying something else
      in_main    marked exported (main's seed held it when the daily workflow,
                 or a hand --mark-exported, checked) and the box's seed does not
      in_pr      a daily seed PR carries it (`export_pr`, recorded by the workflow)
      applied    none of the above, and the live row holds it
      recorded   none of the above, and nothing applied it (a queue without
                 live apply, or a row that is gone)

    Plus `live` per decision (does the crosswalk row hold it right now), so an
    exported decision that is NOT live is visible too. Seeding verbs only: a
    dismissal never reaches a seed."""
    await ensure_schema(conn)
    names = [q.name]
    sources = getattr(q, "sources", None) or {}
    names += list(sources)
    rows = await conn.fetch(
        """SELECT queue, item_id, verb, value, actor, decided_at, exported_at, export_pr
             FROM review_decision WHERE queue = ANY($1::text[])""", names)
    newest = {}
    for r in rows:
        iid = r["item_id"] if r["queue"] == q.name else f"{r['queue']}:{r['item_id']}"
        if r["verb"] not in SEEDING_VERBS:
            continue
        if iid not in newest or r["decided_at"] > newest[iid]["decided_at"]:
            newest[iid] = dict(r, merged_id=iid)
    # live state, per source, one query each
    live = {}
    if sources:
        by_src = {}
        for iid in newest:
            src, _, rest = iid.partition(":")
            by_src.setdefault(src, []).append(rest)
        for src, keys in by_src.items():
            if src in sources:
                for k, st in (await sources[src].live_state(conn, keys)).items():
                    live[f"{src}:{k}"] = st
    elif isinstance(q, MatchQueue):
        live = await q.live_state(conn, list(newest))
    # A queue that applies live and is not a match queue (group H) measures its own
    # rows: {item id: does the live table hold this decision}.
    holds = None if sources else getattr(q, "live_holds", None)
    held = await holds(conn, newest) if holds is not None else {}
    live_capable = bool(sources) or isinstance(q, MatchQueue) or holds is not None
    seeds, out = {}, []
    counts = {k: 0 for k, _ in STAGES}
    # A queue whose seed holds "undecided" placeholder rows (publisher-cases' `review`
    # rows) replaces them: a placeholder is not a conflicting decision.
    placeholder = getattr(q, "placeholder_row", None) or (lambda _row: False)
    for iid, r in newest.items():
        try:
            path = q.seed_path_for(r["verb"], iid)
        except ValueError:
            path = ""
        rows_ = seeds.setdefault(path, _seed_rows_of(path) if path else ())
        is_live = ((bool(held.get(iid)) if holds is not None else _reflects(live.get(iid), r["verb"]))
                   if live_capable else None)
        key = (iid.partition(":")[2] if sources else iid).strip().lower()
        if _can_tell(q) and q.in_seed(iid, r["verb"], rows_):
            stage = "deployed"
        elif _can_tell(q) and any(x and x[0].strip().lower() == key and not placeholder(x) for x in rows_):
            stage = "conflict"
        elif r["exported_at"] is not None:
            stage = "in_main"
        elif r.get("export_pr"):
            stage = "in_pr"
        elif is_live:
            stage = "applied"
        else:
            stage = "recorded"
        counts[stage] += 1
        out.append({"item_id": iid, "verb": r["verb"], "actor": r["actor"],
                    "decided_at": r["decided_at"].isoformat() if r["decided_at"] else None,
                    "stage": stage, "pr": r.get("export_pr"), "live": is_live, "seed": path,
                    "_at": r["decided_at"]})
    out.sort(key=lambda x: x["decided_at"] or "", reverse=True)
    notes = []
    if not _can_tell(q):
        notes.append("This queue cannot tell from an item id whether the box's seed holds "
                     "a decision, so an exported decision reads as in main until checked by hand.")
    # ⚠ The NYCHA pages link through a file, not the table: say when it is
    # OLDER than a decision that should be in it (the decision-time rewrite failed).
    nycha = sources.get("nycha-vendors") if sources else (q if isinstance(q, NychaVendorQueue) else None)
    if nycha is not None:
        try:
            import build_nycha_vendor_crosswalk as bx
            path = bx.parquet_path()
            mtime = os.path.getmtime(path) if path and os.path.exists(path) else None
        except Exception:                               # noqa: BLE001 - a note only
            mtime = None
        import datetime as _dt
        stale = [x for x in out if x["live"] and (not sources or x["item_id"].startswith("nycha-vendors:"))
                 and mtime is not None and x["_at"] is not None
                 and x["_at"] > _dt.datetime.fromtimestamp(mtime, _dt.timezone.utc)]
        if stale:
            notes.append(f"The NYCHA pages' vendor-link file is older than {len(stale)} decision(s): "
                         f"its rewrite at decision time failed. It is rewritten by the monthly "
                         f"NYCHA builder, or now with export_review_decisions.py org-matching --apply-live.")
        else:
            notes.append("NYCHA pages read a vendor-link file that is rewritten when a decision is "
                         "made; they show a new link once their daily cache turns over (the 04:00 api restart).")
    for x in out:
        x.pop("_at", None)
    return {"queue": q.name, "live": live_capable,
            "stages": [{"stage": k, "label": lbl, "count": counts[k]} for k, lbl in STAGES],
            "counts": counts, "decisions": out, "notes": notes,
            "schedule": "A seed PR is opened daily at 07:15 UTC when decisions are waiting "
                        "(.github/workflows/review-seed-pr.yml)."}


# ---------------------------------------------------------------------------
# The glossary.
# ---------------------------------------------------------------------------

# ⚠⚠ DEFINED WHERE THE TERM IS OWNED, NOT COPIED HERE. The verbs come from
# VERBS above, and the KIND vocabulary comes from the classifier's own enum
# (build_program_name_candidates.KINDS) with the definitions the MODEL was
# given, verbatim. A glossary that paraphrased those would describe a different
# classifier than the one that ran — and a second copy of a vocabulary is the
# licence-capability defect this repo has already paid for twice.
#
# What lives here is only what this contract itself owns: the review protocol.
PROTOCOL_GLOSSARY = (
    ("accept", "The proposal is right. Writes a seed row."),
    ("amend", "The name is right but the detail is wrong — most often the KIND. "
              "Carries a value, and writes a seed row."),
    ("reject", "A considered no. Writes a seed row too, so the generator stops "
               "re-proposing it; a rejection recorded as silence comes back "
               "every rebuild."),
    ("dismiss", "Spam, abuse or off-topic. Database only, NEVER a seed row — a "
                "public submission is never regenerated, so there is nothing to "
                "suppress, and committing junk to a version-controlled seed "
                "would cost the seed. Offered only on queues that accept public "
                "proposals."),
    ("awaiting", "Neither decided in this tool nor already settled by the seed."),
    ("in seed", "Already curated and published before this tool existed. "
                "Deciding again here does not remove it — edit the seed."),
    ("decided", "You (or another reviewer) answered it. Pending export; "
                "re-deciding replaces the current answer, and every earlier "
                "answer stays in the item's history."),
    ("evidence", "The labelled facts the decision is made from. Ordered and "
                 "explicit: what the reviewer is shown IS the judgement, so a "
                 "queue cannot quietly drop its weakest evidence."),
    ("confidence", "The GENERATOR's own self-assessment, not a measurement. "
                   "High confidence is not a reason to skip reading the "
                   "evidence."),
    ("seed in git", "Decisions for this queue land in a version-controlled file. "
                    "If false, that is a DEFECT to fix, not a setting — 214 "
                    "NYCHA decisions once lived only on the prod box."),
    ("safe by construction",
     "An unreviewed candidate physically cannot reach the column consumers "
     "join on. Where false, only a tier filter stands between a guess and a "
     "published claim, and one missed filter publishes it."),
    ("export", "Turning recorded decisions into a seed commit. A workflow opens "
               "the seed PR daily (07:15 UTC) and the owner merges it: the box's "
               "deploy key is read-only, so every curated change still passes "
               "code review."),
    ("applied live", "An organization-matching decision takes effect when it is "
                     "recorded (the crosswalk row is written in the same "
                     "transaction); the seed PR then makes it durable."),
)


def glossary():
    """Every term the interface shows, each from the place that owns it."""
    out = [{"term": t, "definition": d, "group": "How a review works"}
           for t, d in PROTOCOL_GLOSSARY]
    try:
        from build_program_name_candidates import KINDS, PROGRAM_KINDS
    except ImportError:                                 # pragma: no cover
        return out
    for k, v in KINDS.items():
        # ⚠ The model's own wording, with its prompt indentation unwrapped.
        text = " ".join(v.split())
        if k in PROGRAM_KINDS:
            text += "  (one of the two kinds that count as a program name)"
        out.append({"term": k, "definition": text,
                    "group": "Kinds a candidate can be"})
    return out


# ---------------------------------------------------------------------------
# Related links — the research trail, and the subset that become citations.
# ---------------------------------------------------------------------------

# ⚠⚠ WHY THIS IS NOT PART OF THE DECISION. A decision is ONE answer per item;
# links are MANY, and they accumulate BEFORE the answer — often they are why a
# reviewer can answer at all. Attaching them to the decision would lose them on
# a re-decide, and would stop a reviewer parking a link without committing to a
# verdict.
#
# ⚠ NAMED `review_link`, NOT `review_citation`. The first version called it a
# citation and the section "Citations", which was wrong: most links a reviewer
# wants here are leads, context or things to come back to, and a store whose
# name asserts they are all citations misdescribes its own contents — "dead and
# wrong is worse than duplicated". Renamed while unmerged and while the only row
# was a test one; doing it after data accumulates is the #235 key-rename defect.
#
# ⭐ `is_source` IS THE REVIEWER'S CALL, and that is the point. Every curated
# program row in this repo ends "Source: https://…", and the Gartner row is the
# standing lesson that a claim about a named vendor needs provenance. But a
# research trail and a published citation are not the same thing: five leads and
# one good source is the normal shape, and a seed row reads better with the one.
# So ONLY links flagged `is_source` become Source clauses on export — the
# reviewer picks, nothing is promoted automatically.
LINK_SCHEMA = """
CREATE TABLE IF NOT EXISTS review_link (
    id        bigserial   PRIMARY KEY,
    queue     text        NOT NULL,
    item_id   text        NOT NULL,
    url       text        NOT NULL,
    note      text        NOT NULL DEFAULT '',
    is_source boolean     NOT NULL DEFAULT false,
    actor     text        NOT NULL,
    added_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_review_link_item ON review_link (queue, item_id);
"""

# ⚠⚠ SCHEME ALLOWLIST. This is the one place a reviewer's typing reaches an
# `href`, and Blade escaping does NOT make that safe: `{{ $url }}` escapes text,
# but inside href a `javascript:` URL still executes. Allowlist, never a
# blocklist, so `data:`, `vbscript:`, `file:` and every scheme nobody has
# thought of fail closed.
ALLOWED_LINK_SCHEMES = ("http://", "https://")
MAX_LINK_URL = 2048
MAX_LINK_NOTE = 2000


def clean_link_url(url: str) -> str:
    """The URL to store, or "" if it is not one we will ever render in an href.

    ⚠ THE ALLOWLIST IS THE SECURITY PROPERTY; the strip is only usability.
    An earlier version of this docstring claimed the strip was what stopped
    " javascript:…", which is wrong and worth recording: with an allowlist a
    space-prefixed URL fails closed on its own, because it does not start with
    http. The strip exists so " https://x " — a paste with stray spaces — is
    accepted rather than silently refused. Found by mutating the strip away and
    watching the guard correctly NOT fire.
    """
    u = (url or "").strip()
    if not u or len(u) > MAX_LINK_URL:
        return ""
    low = u.lower()
    if not any(low.startswith(s) for s in ALLOWED_LINK_SCHEMES):
        return ""
    # ⚠ A control character can break out of an attribute even after escaping.
    if any(ord(c) < 32 or ord(c) == 127 for c in u):
        return ""
    return u


async def ensure_link_schema(conn):
    for stmt in [s.strip() for s in LINK_SCHEMA.split(";") if s.strip()]:
        await conn.execute(stmt)


async def add_link(conn, queue_name, item_id, url, note, actor,
                   is_source=False):
    """Attach one link + note to an item. Returns the stored row id."""
    clean = clean_link_url(url)
    if not clean:
        raise ValueError(
            "a link must be an http:// or https:// URL; anything else is "
            "refused rather than stored, because it would be rendered in a link")
    if not (actor or "").strip():
        raise ValueError("a link must carry an actor")
    await ensure_link_schema(conn)
    return await conn.fetchval(
        """INSERT INTO review_link (queue, item_id, url, note, actor, is_source)
           VALUES ($1,$2,$3,$4,$5,$6) RETURNING id""",
        queue_name, item_id, clean,
        (note or "").strip()[:MAX_LINK_NOTE], actor.strip(), bool(is_source))


async def remove_link(conn, queue_name, link_id) -> bool:
    """⚠ Scoped to the queue, so an id from one queue cannot delete another's."""
    await ensure_link_schema(conn)
    row = await conn.fetchrow(
        "DELETE FROM review_link WHERE id = $1 AND queue = $2 RETURNING id",
        int(link_id), queue_name)
    return row is not None


async def set_link_source(conn, queue_name, link_id, is_source) -> bool:
    """Mark or unmark a link as one of the item's Source clauses.

    ⚠ The reviewer's decision, never inferred. Promoting every link
    automatically would put leads and half-read pages into a published seed row
    under "Source:", which is a provenance claim about a named vendor.
    """
    await ensure_link_schema(conn)
    row = await conn.fetchrow(
        """UPDATE review_link SET is_source = $3
            WHERE id = $1 AND queue = $2 RETURNING id""",
        int(link_id), queue_name, bool(is_source))
    return row is not None


async def links_for(conn, queue_name: str) -> dict:
    """{item_id: [ {id, url, note, is_source, actor, added_at}, ... ]}.

    ⚠ Sources first, then by age: the ones a reviewer chose to stand behind
    should be the ones they see first when they come back to the item.
    """
    await ensure_link_schema(conn)
    rows = await conn.fetch(
        """SELECT id, item_id, url, note, is_source, actor, added_at
             FROM review_link WHERE queue = $1
            ORDER BY is_source DESC, added_at""", queue_name)
    out = {}
    for r in rows:
        out.setdefault(r["item_id"], []).append({
            "id": r["id"], "url": r["url"], "note": r["note"],
            "is_source": r["is_source"], "actor": r["actor"],
            "added_at": r["added_at"].isoformat() if r["added_at"] else None})
    return out


def source_clauses(links) -> list:
    """The `Source:` clauses an export should write for one item.

    ⚠⚠ THE EXPORT CONTRACT, DEFINED HERE SO IT CANNOT BE GUESSED LATER. Only
    links the reviewer flagged become Source clauses. An export that took every
    link would publish leads as provenance; one that took none would drop the
    citation the seed convention exists for.
    """
    return [f"Source: {l['url']}" for l in (links or []) if l.get("is_source")]
