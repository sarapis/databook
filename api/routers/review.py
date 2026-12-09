"""The review app's API — the half a screen consumes.

Phase 1 of docs/REVIEW-APP-SCOPE.md. 225 items across five queues have been
awaiting human judgement with no interface, because the six generators that
produce them share a shape but no vocabulary. `modules/reviewqueue` is the
contract that gave them one; this serves it.

BUILT API-FIRST, DELIBERATELY — the same call as the org register's #186/#187.
The UI is a separate change and a PURE CONSUMER: every invariant below must hold
for any client (a screen, a curl, a bulk script), so it lives here rather than
in a form. `/admin/orgs` is the precedent, and its rule is the rule here: no
invariant is re-implemented in the UI.

⚠⚠ EVERY ENDPOINT AUTHENTICATES, AND THAT IS LOAD-BEARING RATHER THAN ROUTINE.
These endpoints serve `program_name_candidates` and its siblings — UNREVIEWED
model output that names City programs and assigns them money. #146's rule is
that such rows never render publicly; allowing a review tool to read them (which
it must, or no interface is possible) opens exactly one hole, and
`require_editor` is what closes it. `test_no_router_serves_the_review_queue_
without_authenticating` fails the build if a router imports the queue without
calling it.

⚠ DECISIONS LAND IN POSTGRES, NOT IN GIT. The box's deploy key is read-only
(measured: `git push --dry-run` is refused), so a human exports to the
version-controlled seed as a pull request. See the scope doc §6.2 — that is the
design, not a workaround: every curated change still passes code review and no
web-facing process holds a credential that can write to the repository.
"""
from __future__ import annotations

import asyncio
import datetime
import logging
import os
import sys

from fastapi import APIRouter, Body, HTTPException, Request

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "modules"))

# ⚠ The file's own idiom, not `from modules import ...`: conftest.py replaces the
# whole `modules` package with a MagicMock, and a mock satisfies almost any
# assertion. This form loads the real module in both environments.
try:
    import annotate
    import dbcreds
    import mydashboard as md
    import pagereports
    import sitecomments
    import reviewqueue as rq
    import taskanswers as ta
    import useridentity
    import workspaceprojects as wp
    import projectsites as ps
except ImportError:                                     # pragma: no cover
    from modules import annotate
    from modules import dbcreds
    from modules import mydashboard as md
    from modules import pagereports
    from modules import sitecomments
    from modules import reviewqueue as rq
    from modules import taskanswers as ta
    from modules import useridentity
    from modules import workspaceprojects as wp
    from modules import projectsites as ps

from routers.org_admin import actor_of, forwarded_actor, gate, require_editor

import asyncpg

from modules.pgint import Int8Id
from config import Config

router = APIRouter(prefix="/review", tags=["Review queues"])
logger = logging.getLogger(__name__)


async def _conn():
    return await asyncpg.connect(**dbcreds.settings(Config.db))


def _actor(user: dict, payload: dict) -> str:
    """Who is deciding — the forwarded reviewer, else the calling token.

    ⚠ The rule, and why the forwarded value is not forgeable, lives in ONE place:
    `org_admin.forwarded_actor`. It used to be written out here while
    `/admin/orgs` recorded only the service token's user, so every org edit was
    attributed to `devin`; one owner keeps the two surfaces from drifting again.
    `record()` still refuses the empty case, so nothing lands unattributed.
    """
    return forwarded_actor(user, payload)


def _mode(person, q):
    """How this person may use queue `q`: "decide" (a reviewer for it, or the
    legacy path with no person), "answer" (a volunteer, on a queue open to
    volunteers; docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.2), or None (not at all).
    A trusted volunteer ANSWERS too, on the data queue their grant names, even
    one not yet open to volunteers (an admin chose to trust them there); their
    answer counts directly (_trusted, §3.3). A volunteer with ACCESS to the
    queue's project (a `volunteer` grant scoped `project:<slug>`; owner,
    2026-10-08) answers a data queue closed to ordinary volunteers; their answer
    is moderated like anyone's.

    "decide" on an ITEM-SCOPED queue (contract-annotations, data-answers) may be
    limited to the items of the person's projects: _review_scope says which."""
    if person is None:
        return "decide"
    scope = _review_scope(person, q)
    if q.name in MANAGERS_ONLY:
        return "decide" if (scope is None or scope) else None   # never answered by a volunteer, trusted or not
    if scope is None or scope:
        return "decide"
    if _trusted(person, q):
        return "answer"
    if getattr(q, "open_to_volunteers", False) and person.may("volunteer"):
        return "answer"
    if _access(person, q):
        return "answer"
    return None


# The queues that moderate a project SITE (answers and comments on it): decided only by
# that project's managers (_review_scope).
SITE_MODERATION = ("site-comments",)
# Ask Databook feedback: listed and decided ONLY by the Managers (and Project admins) of the project
# that governs it, Improve Databook AI, and by admins; never answered by a volunteer, trusted or not.
# ⚠ People's ratings carry the answers they rated, so its Managers read those answers. Owner,
# 2026-11-25 (docs/WORKSPACE-REGROUP-PLAN.md Q3): "managers"; admins only from 2026-11-23 (decision 5).
MANAGERS_ONLY = ("ask-feedback", "ask-feedback-themes")


def _review_scope(person, q):
    """Which items of `q` this person decides: None = every item (the legacy
    path, admin, a scope-less reviewer, one for this queue, or one for the ONE
    project every item of this queue is in); a set of projects = only items in
    those projects (a project reviewer on an item-scoped queue: moderation
    follows the ITEM's project, owner 2026-10-08); an empty set = none."""
    if person is None:
        return None
    if q.name in MANAGERS_ONLY:
        # the Managers of the ONE project every item is in (modules/access.may "reviewer": admins too)
        return None if person.may("reviewer", q.name) else frozenset()
    if q.name in SITE_MODERATION:
        # A project site is moderated by its MANAGERS (projectsites.project_access) and, on
        # every site, by a site Moderator (docs/ACCESS-MODEL-PLAN.md D1; admins are both).
        if person.may("moderator"):
            return None
        return frozenset(p for p in wp.projects_touching(q.name) if ps.project_access(person, p)["manager"])
    if person.may("reviewer", q.name):
        return None
    if wp.is_item_scoped(q.name):
        return frozenset(person.projects_for("reviewer") & wp.projects_touching(q.name))
    return frozenset()


def _members_may_see(person, item) -> bool:
    """PHASE 5: an item holding members' text (a project site's members-only answer, or
    any on a private site: SiteCommentsQueue marks it) is listed only to the project's
    members (projectsites.project_access; admins are members). A scope-less reviewer
    decides every OTHER item, but is not a member of a private project."""
    pv = getattr(item, "proposal_value", None)
    if person is None or not isinstance(pv, dict) or not pv.get("members_only"):
        return True
    return ps.project_access(person, str(pv.get("project") or ""))["member"]


def _unit(q, item) -> str:
    fn = getattr(q, "unit_of", None)
    return fn(item) if fn else q.name


def _reviews(scope, q, item) -> bool:
    """Does this review scope (_review_scope) cover this listed item?"""
    return scope is None or wp.project_of(_unit(q, item)) in scope


async def _reviews_id(conn, scope, q, item_id) -> bool:
    """The same for an item named only by its id (a decision, a link)."""
    if scope is None:
        return True
    if not scope:
        return False
    fn = getattr(q, "unit_of_id", None)
    unit = await fn(conn, item_id) if fn else q.name
    return wp.project_of(unit) in scope


async def _require_decider(conn, person, q, item_id) -> None:
    """403 unless this person decides THIS item: on an item-scoped queue the gate
    let any person through, so the item's project is checked here."""
    if person is None:
        return
    if not await _reviews_id(conn, _review_scope(person, q), q, item_id):
        raise HTTPException(403, f"this needs the reviewer ({q.name}) role for this item's project")
    fn = getattr(q, "members_only_of_id", None)
    if fn is not None:
        project, members_only = await fn(conn, item_id)
        if members_only and not (project and ps.project_access(person, project)["member"]):
            raise HTTPException(403, "this answer is for the project's members, and you are not one")


def _gate_role(name: str):
    """(role, scope) for a decider's gate: on an item-scoped queue any person
    passes the gate and _require_decider checks the ITEM's project; elsewhere the
    gate checks the queue (a project grant matches through its project)."""
    if wp.is_item_scoped(name):
        return "person", None
    return "reviewer", name


def _trusted(person, q) -> bool:
    """A trusted volunteer FOR THIS data queue (docs/VOLUNTEER-TRUST-TIERS-PLAN.md
    §3.1): their answer here becomes the decision at once. Never a moderation
    queue, whatever a grant's scope names. A trusted grant on the queue's
    PROJECT counts too (Person.may resolves the queue's project)."""
    return (person is not None and getattr(q, "kind", "data") == "data"
            and person.may("trusted", q.name))


def _access(person, q) -> bool:
    """Project ACCESS to this data queue: answer it (and its items closed to
    ordinary volunteers) as a volunteer. Never decides; never a moderation queue."""
    return (person is not None and getattr(q, "kind", "data") == "data"
            and person.may("access", q.name))


def _volunteer_item(person, q, item_id) -> bool:
    """May this volunteer see and answer THIS item? A trusted volunteer for the
    queue may answer any of its items, as may one with access to its project;
    otherwise the queue decides per item (Queue.volunteer_item: a merged queue
    opens some sources and not others)."""
    return (_trusted(person, q) or _access(person, q)
            or bool(getattr(q, "volunteer_item", lambda _i: True)(item_id)))


def _check_amend_value(q, verb, value):
    """An amend must carry one of THIS queue's values (Queue.amend_values). A
    queue that declares none takes any value, as before."""
    allowed = tuple(getattr(q, "amend_values", ()) or ())
    if verb == getattr(rq, "AMEND", "amend") and allowed and str(value) not in allowed:
        raise HTTPException(400, f"{value!r} is not a {getattr(q, 'amend_label', 'value').lower() or 'value'} "
                                 f"this queue takes; expected one of {list(allowed)}")


async def _person_gate(request: Request, role: str, scope: str | None = None):
    """`gate`, refusing a call with no signed-in person (review 2026-11-10 L1): with
    no X-Databook-User the app credential used to act as a reviewer of every queue
    (`_mode` said "decide"). A machine job uses a machine-only endpoint
    (/review/queue-names, /review/seed-sync/*), never these."""
    user, person = await gate(request, role, scope)
    if person is None:
        raise HTTPException(403, "a signed-in person is required (the app sent no X-Databook-User)")
    return user, person


# How many items a lookup reads: the sidebar's count, the queue page's list and the
# item a decision names all read this many, so they cannot disagree (review
# 2026-11-14 M10: the page read 500 while the sidebar counted 10,000).
LOOKUP_LIMIT = 10000


def _sig(item) -> str:
    """The proposal fingerprint a page shows with an item and posts back with a
    decision or an answer (reviewqueue.proposal_sig)."""
    return rq.proposal_sig(item)


async def _shown_item(conn, q, item_id: str, sig: str):
    """The item a decision or answer names, as it is NOW, refused unless it still
    proposes what the person was shown (review 2026-11-14 M8: an ACCEPT applied the
    proposal as it was at apply time, which a rebuild could have changed)."""
    if not sig:
        raise HTTPException(400, "the page did not say which proposal it showed you; reload it and decide again")
    try:
        # ⚠ ONE item, never the queue's list: a queue whose fetch queries per item
        # (ai-coding) cost thousands of queries per click that way.
        item = await q.item(conn, item_id)
    except rq.QueueUnavailable as exc:
        raise HTTPException(503, str(exc))
    if item is None:
        raise HTTPException(409, "this item is no longer waiting in the queue; reload the queue")
    if _sig(item) != sig:
        raise HTTPException(409, "the proposal changed since you opened it; reload the page and decide again")
    return item


def _page(items, page: int, settled) -> list:
    """One page of a queue, in the queue's order: every WAITING item up to `page` of
    them, and settled items (kept listed so a reviewer can revisit one) only while the
    page has room. A page full of settled items can no longer hide a waiting one the
    sidebar counts (review 2026-11-14 M10)."""
    out, waiting = [], 0
    for i in items:
        if settled(i):
            if len(out) < page:
                out.append(i)
        elif waiting < page:
            out.append(i)
            waiting += 1
    return out


def _refusal(exc: ValueError) -> HTTPException:
    """A queue's or the answers module's refusal: 409 for a proposal that changed
    (reviewqueue.ProposalChanged, taskanswers.Stale), 400 otherwise."""
    return HTTPException(getattr(exc, "http_status", 400), str(exc))


async def _queue_rows(conn, person, next_n: int = 0, subjects: dict | None = None) -> list:
    """Every queue this person may use, with how many items await them. Shared
    by /queues (the sidebar) and /dashboard, so the two never disagree. With
    `next_n`, each row also carries the first `next_n` items waiting for this
    person (id and subject only: the dashboard's "do next"), and a moderation
    row its waiting items per PROJECT (`by_project`: moderation follows the
    item's project, #708). `subjects`, when given, is filled with every fetched
    item's subject per queue (the dashboard's activity lines)."""
    out = []
    for q in rq.REGISTRY.values():
        # A source merged into another queue is listed nowhere (its items are the
        # merged queue's); its pages and history still work.
        if getattr(q, "hidden", False):
            continue
        # A reviewer limited to one queue sees only that queue. (The item
        # endpoints refuse the others anyway; listing them would invite a
        # click that can only 403.) No person = the legacy path: every queue.
        mode = _mode(person, q)
        if mode is None:
            continue
        try:
            items = await q.fetch(conn, limit=LOOKUP_LIMIT)
            seeded = await q.already_decided(conn)
            decided = await rq.decisions_for(conn, q.name)
            answered = (set(await ta.mine(conn, q.name, person.id))
                        if mode == "answer" else set())
            if subjects is not None:
                subjects[q.name] = {i.item_id: i.subject for i in items}
        except Exception as exc:                    # noqa: BLE001
            # ⚠ A queue whose generator table is absent is a legitimate
            # fresh-environment state, not a failure of the whole page — but
            # it must be VISIBLE, not silently a zero. "Nobody is called
            # that" and "this query is broken" being byte-identical is this
            # repo's oldest defect (#256).
            out.append({"queue": q.name, "question": q.question, "kind": getattr(q, "kind", "data"),
                        "mode": mode, "awaiting": None, "error": type(exc).__name__,
                        "seed": q.seed_path, "in_git": q.seed_in_git,
                        "safe_by_construction": q.safe_by_construction,
                        "verbs": list(q.verbs)})
            continue
        # ⚠ `q.seed_key(i)`, never `i.subject` — a queue whose seed is
        # keyed on an ID (org-vendors) would otherwise never read as
        # settled, and its reviewer would be re-asked answered questions.
        if mode == "answer":
            # ⚠ Per ITEM: a merged queue opens some sources to volunteers and not
            # others (OrgMatchingQueue.volunteer_item); a volunteer counts only theirs.
            items = [i for i in items if _volunteer_item(person, q, i.item_id)]
        else:
            # A project reviewer on an item-scoped queue counts only their projects' items.
            scope = _review_scope(person, q)
            items = [i for i in items if _reviews(scope, q, i) and _members_may_see(person, i)]
        settled = {i.item_id for i in items
                   if i.item_id in decided or q.seed_key(i) in seeded}
        waiting = [i for i in items if i.item_id not in settled
                   and (mode != "answer" or i.item_id not in answered)]
        row = {"queue": q.name, "question": q.question, "kind": getattr(q, "kind", "data"),
               "mode": mode, "total": len(items),
               "awaiting": len(waiting) if mode == "answer" else len(items) - len(settled),
               "decided": len(settled),
               "seed": q.seed_path, "in_git": q.seed_in_git,
               "safe_by_construction": q.safe_by_construction,
               "verbs": list(q.verbs)}
        # A moderation row's waiting items per PROJECT (`by_project`): moderation follows the
        # item's project (#708), and since 2026-11-24 each project has its own Moderation task
        # (docs/WORKSPACE-REGROUP-PLAN.md §2), so the menu reads this on every row, not only
        # the dashboard's.
        if row["kind"] == "moderation" and mode == "decide":
            by = {}
            for i in items:
                if i.item_id not in settled:
                    p = wp.project_of(_unit(q, i))
                    by[p] = by.get(p, 0) + 1
            row["by_project"] = by
        if next_n:
            row["next"] = [{"item_id": i.item_id, "subject": i.subject} for i in waiting[:next_n]]
        out.append(row)
    return out


@router.get("/queues")
async def list_queues(request: Request):
    """Every queue this person may use, its question, how many await judgement,
    and its safety. A volunteer sees only the data queues open to them, each
    counting what is unsettled AND not already answered by them."""
    _, person = await _person_gate(request, "volunteer")
    conn = await _conn()
    try:
        return {"queues": await _queue_rows(conn, person)}
    finally:
        await conn.close()


@router.get("/queue-names")
async def queue_names(request: Request):
    """The registered queue names, in order, for the app's grant check (the app's
    GrantScopes: a reviewer grant may name one queue). Machine credential only, and
    names only: no counts, no items, nothing about a person, so it needs no person,
    and the console's `identity:grant` (which has no session) keeps working now that
    /queues refuses a call without one (review 2026-11-10 L1)."""
    await require_editor(request)
    return {"queues": [{"queue": q.name} for q in rq.REGISTRY.values()
                       if not getattr(q, "hidden", False)]}


@router.get("/queues/{name}/items")
async def list_items(name: str, request: Request, limit: int = 200, project: str | None = None):
    """One queue's items, each carrying its evidence and any decision made.

    A volunteer on a queue open to them gets mode "answer": only the UNSETTLED
    items, each with their own answer if they gave one, and none of the
    reviewers' trail (decisions, history, links), which names people.

    `project` keeps only the items in that project (a project's Moderation task,
    docs/WORKSPACE-REGROUP-PLAN.md §2): the same `project_of(unit)` the gate decides by,
    applied AFTER the gate, so it only ever narrows what this person may see."""
    _, person = await _person_gate(request, "volunteer")
    q = rq.REGISTRY.get(name)
    if not q:
        raise HTTPException(404, f"unknown queue {name!r}")
    if project is not None and not wp.is_project(project):
        raise HTTPException(404, f"unknown project {project!r}")
    mode = _mode(person, q)
    if mode is None:
        raise HTTPException(403, f"this needs the reviewer ({name}) role")
    conn = await _conn()
    try:
        # ⚠ Read as many as the sidebar counts, filter, THEN apply the page's limit
        # (review 2026-11-14 M10): limited first, a page of 500 settled items hid the
        # waiting ones the sidebar counted, and an empty page said "every case is settled".
        page = max(1, min(int(limit), 2000))
        try:
            items = await q.fetch(conn, limit=LOOKUP_LIMIT)
        except rq.QueueUnavailable as exc:
            raise HTTPException(503, str(exc))
        seeded = await q.already_decided(conn)
        decided = await rq.decisions_for(conn, q.name)
        if mode == "answer":
            mine = await ta.mine(conn, q.name, person.id)
            items = [i for i in items
                     if i.item_id not in decided and q.seed_key(i) not in seeded
                     and _volunteer_item(person, q, i.item_id)]
            links, history = {}, {}
        else:
            mine = {}
            scope = _review_scope(person, q)
            items = [i for i in items if _reviews(scope, q, i) and _members_may_see(person, i)]
            if project is not None:
                items = [i for i in items if wp.project_of(_unit(q, i)) == project]
            links = await rq.links_for(conn, q.name)
            history = await rq.history_for(conn, q.name)
        items = _page(items, page, lambda i: i.item_id in decided or q.seed_key(i) in seeded)
        out = []
        for i in items:
            d = decided.get(i.item_id) if mode == "decide" else None
            out.append({
                "item_id": i.item_id, "subject": i.subject,
                "proposal": i.proposal, "proposal_value": i.proposal_value,
                # posted back with a decision or an answer (M8): what this page showed
                "proposal_sig": _sig(i),
                "confidence": i.confidence, "why": i.why,
                "proposed_by": i.proposed_by, "source_url": i.source_url,
                "evidence": [{"label": e.label, "value": e.value,
                              "kind": e.kind, "href": e.href}
                             for e in i.evidence],
                # ⚠ A table the queue defines and the view renders blind: the
                # columns come from the queue, so a second queue can show its
                # own records without a view change.
                "records": [dict(r) for r in i.records],
                "record_columns": [list(c) for c in i.record_columns],
                "records_note": i.records_note,
                # This item's own amend values, as [value, label] (org-names: its
                # candidate orgs); empty for queues with one fixed amend list.
                "amend_options": [list(o) for o in getattr(i, "amend_options", ()) or ()],
                "links": links.get(i.item_id, []),
                # ⚠ Served so the UI can show the reviewer exactly what an export
                # would write, rather than leaving them to infer it.
                "source_clauses": rq.source_clauses(links.get(i.item_id, [])),
                "decision": d,
                # Every answer ever given, newest first — the current one is
                # history[0]. Served so a re-decide never erases the record of
                # who said what before.
                "history": history.get(i.item_id, []),
                # ⚠ Two DIFFERENT settled states, never collapsed into one flag.
                # `in_seed` was decided before this tool existed and is already
                # published; `decision` is pending export. A reviewer needs to
                # tell them apart — the first is not theirs to redo casually.
                "in_seed": q.seed_key(i) in seeded,
                "my_answer": mine.get(i.item_id),
            })
        # Every value an amend may name, for a search box (org-names: every org
        # a name may be matched to). Only queues that serve one.
        lookup = getattr(q, "amend_lookup", None)
        amend_lookup = [list(o) for o in await lookup(conn)] if lookup and mode == "decide" else []
        # An empty queue says WHICH empty (group H: no classifier run has written a
        # case yet, or every case is decided), from the queue that can tell.
        empty = getattr(q, "empty_note", None)
        empty_note = await empty(conn) if empty and not out else ""
        return {"queue": q.name, "question": q.question, "mode": mode,
                "trusted": mode == "answer" and _trusted(person, q),
                "kind": getattr(q, "kind", "data"),
                "records_label": getattr(q, "records_label", "Contracts it matched"),
                # ⚠ SERVED, never typed into the view. The view hardcoded the
                # reject label and put program-names' "Not a program" on every
                # queue — the same defect as the licence capability labels, which
                # lived in three Blade copies and were stale in all three.
                "verb_labels": {v: q.verb_labels.get(v, v.title()) for v in q.verbs},
                "pair_labels": list(q.pair_labels),
                "pair_question": getattr(q, "pair_question", ""),
                "amend_label": getattr(q, "amend_label", ""),
                "amend_values": list(getattr(q, "amend_values", ()) or ()),
                "amend_lookup": amend_lookup,
                # A typed value beside the list ({label, placeholder, hint}), for a queue
                # whose amend may name a value no list holds yet (publisher-cases).
                "amend_text": dict(getattr(q, "amend_text", None) or {}),
                "empty_note": empty_note,
                "verbs": list(q.verbs), "seed": q.seed_path,
                "in_git": q.seed_in_git,
                "safe_by_construction": q.safe_by_construction,
                "total": len(out), "items": out}
    finally:
        await conn.close()


@router.post("/queues/{name}/decisions")
async def record_decision(name: str, request: Request, payload: dict = Body(...)):
    """Record ONE decision. It becomes current; the earlier answer stays in history."""
    user, person = await _person_gate(request, *_gate_role(name))
    q = rq.REGISTRY.get(name)
    if not q:
        raise HTTPException(404, f"unknown queue {name!r}")

    # ⚠ Read AFTER the gate above — never before. A forwarded value is only
    # trustworthy because the caller is already authenticated, and a verified
    # person always wins over it (org_admin.actor_of).
    actor = actor_of(user, person, payload)
    if not actor:
        raise HTTPException(400, "no actor on the request; refusing to record an "
                                 "unattributed decision")
    item_id = (payload.get("item_id") or "").strip()
    verb = (payload.get("verb") or "").strip()
    if not item_id:
        raise HTTPException(400, "item_id is required")
    # ⚠ The queue's OWN verb list, not the contract's full set. `dismiss` exists
    # for untrusted public submissions and must not be offered on a generator
    # queue, where "spam" is not a thing that can happen.
    if verb not in q.verbs:
        raise HTTPException(
            400, f"{verb!r} is not a verb this queue accepts; expected one of "
                 f"{list(q.verbs)}")
    _check_amend_value(q, verb, payload.get("value"))
    sig = str(payload.get("proposal_sig") or "").strip()
    try:
        decision = rq.Decision(item_id=item_id, verb=verb,
                               value=payload.get("value"),
                               note=(payload.get("note") or "").strip(),
                               actor=actor)
    except ValueError as exc:
        raise HTTPException(400, str(exc))

    conn = await _conn()
    try:
        # ⚠ The ITEM's project, on an item-scoped queue (moderation follows the
        # item: a Digital Services reviewer decides Digital Services contributions).
        await _require_decider(conn, person, q, item_id)
        # ⚠ NOBODY DECIDES THEIR OWN CONTRIBUTION. The annotation plan (§4.2)
        # said the api enforced this; until 2026-10-02 nothing did, so a reviewer
        # could accept their own contract note and publish it unchecked. The
        # queue names the submitter (Queue.submitted_by); a verified person who
        # is that submitter is refused before anything is recorded. (The legacy
        # path has no person to compare, and no volunteer submits through it.)
        if person is not None:
            submitted_by = getattr(q, "submitted_by", None)
            submitter = await submitted_by(conn, item_id) if submitted_by else None
            # One submitter (a contribution) or several (every volunteer who
            # answered a data task). And on a data queue itself: a reviewer who
            # ALSO answered the item as a volunteer does not decide it either.
            people = (submitter if isinstance(submitter, (set, frozenset, list, tuple))
                      else ({submitter} if submitter is not None else set()))
            if getattr(q, "kind", "data") == "data":
                people = set(people) | await ta.answered_by(conn, q.name, item_id)
            if person.id in people:
                raise HTTPException(
                    403, "you submitted this, so another reviewer has to decide it")
        # ⚠ The proposal this reviewer was SHOWN, or nothing (review 2026-11-14 M8). It
        # is recorded with the decision. Only a MatchQueue's live apply is bound to it in
        # SQL (its UPDATE refuses a row whose proposal moved after this check); every other
        # queue's apply re-reads its own store at write time, so a rebuild landing between
        # this check and that write is NOT refused (review 2026-11-20 L23). ExamNoticeQueue's
        # id carries the notice's hash, so its apply refuses changed bytes.
        item = await _shown_item(conn, q, item_id, sig)
        decision = rq.Decision(item_id=item_id, verb=verb, value=payload.get("value"),
                               note=(payload.get("note") or "").strip(), actor=actor,
                               proposal_sig=sig, seen=item.proposal_value)
        # ⚠ One transaction: what the decision CHANGES (a volunteer contribution
        # published to the overlay) lands with the decision, or neither does.
        async with conn.transaction():
            applied = await rq.record(conn, q.name, decision)
            effect = await q.on_decision(conn, decision)
            if getattr(q, "kind", "data") == "data":
                # A decision on a data-queue item: volunteers' answers still
                # waiting on it need no moderation now, and an open spot check of
                # a trusted answer is settled by what this reviewer decided
                # (docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.4).
                await ta.close_pending(conn, q.name, item_id)
                await ta.settle_checks(conn, q.name, item_id, verb, decision.value, actor)
        # ⚠ AFTER the commit: a derived file the links read (the NYCHA pages'
        # parquet) must never reflect a decision that rolled back. A failure here
        # leaves the decision recorded and applied to the table; the queue's
        # status says the file is behind (reviewqueue.export_status).
        if isinstance(applied, dict) and applied.get("applied") and getattr(q, "republish", None):
            try:
                await q.republish(conn, item_id)
                _clear_nycha_cache()
            except Exception as exc:                    # noqa: BLE001
                logger.warning("[review] link file not rewritten after %s %s: %s",
                               q.name, item_id, exc)
    except ValueError as exc:
        raise _refusal(exc)
    finally:
        await conn.close()
    if (effect and effect.get("accepted") and effect.get("field") == "category") or (
            isinstance(applied, dict) and applied.get("refresh_digital_reform")):
        # An accepted category (or a technology-scope decision, group H) is
        # written into digital_contract_enrichment, which the Digital Services
        # payloads cache for 24h.
        _refresh_digital_reform_soon()
        try:
            # The licence set every Products/master page reads (licenses._loaded, 10 min).
            from routers import licenses as _lic
            _lic.clear_cache(payload=False)
        except Exception as exc:                        # noqa: BLE001 - the 10 min TTL still expires it
            logger.warning("[review] licence set cache not cleared: %s", exc)
    if isinstance(applied, dict) and applied.get("refresh_licenses"):
        # An assessment applied live (license-replacements, assessment-rehome: owner
        # ruling 5) changes the Products payload, which /oce/licenses caches for 6h.
        try:
            from routers import licenses as _lic
            _lic.clear_cache()
        except Exception as exc:                        # noqa: BLE001 - the 6h TTL still expires it
            logger.warning("[review] licence payload cache not cleared: %s", exc)
    return {"ok": True, "queue": q.name, "item_id": item_id,
            "verb": verb, "actor": actor, "effect": effect, "applied": applied}


async def _require_link_decider(conn, person, q, link_id) -> None:
    """_require_decider for the item a link is on (only an item-scoped queue
    needs the lookup: elsewhere the gate already checked the queue)."""
    if person is None or not wp.is_item_scoped(q.name):
        return
    item_id = await conn.fetchval(
        "SELECT item_id FROM review_link WHERE id = $1 AND queue = $2", int(link_id), q.name)
    if item_id is None:
        raise HTTPException(404, "no such link on this queue")
    await _require_decider(conn, person, q, item_id)


def _clear_nycha_cache():
    """The NYCHA pages cache their answers 24h in process; drop them so a link a
    decision just wrote shows on the next read rather than after the 04:00
    restart. Edge caching (/oce/, 600s) still applies."""
    try:
        from routers import nycha
        nycha.clear_cache()
        # Warm the tabs' unfiltered views again, or their next reader pays the cold scan (#1516).
        nycha.rewarm_soon()
    except Exception:                                   # noqa: BLE001 - best effort
        pass


@router.get("/queues/{name}/export-status")
async def export_status(name: str, request: Request):
    """Where each decision of this queue is on its way into git: applied live,
    in a seed PR, in main awaiting deploy, deployed (measured against the box's
    seed), or in conflict with the seed. Reviewers of the queue only."""
    _, person = await _person_gate(request, "volunteer")
    q = rq.REGISTRY.get(name)
    if not q:
        raise HTTPException(404, f"unknown queue {name!r}")
    if _mode(person, q) != "decide":
        raise HTTPException(403, f"this needs the reviewer ({name}) role")
    if not getattr(q, "seed_in_git", False):
        return {"queue": q.name, "seed_backed": False}
    conn = await _conn()
    try:
        out = await rq.export_status(conn, q)
    finally:
        await conn.close()
    return {"seed_backed": True, **out}


# ---------------------------------------------------------------------------
# THE DAILY SEED PR's api (.github/workflows/review-seed-pr.yml).
#
# ⚠⚠ MACHINE CREDENTIAL ONLY, and the box still holds NO write credential to
# the repository: the WORKFLOW reads these and commits with GitHub's own token.
# The box's deploy key stays read-only (docs/REVIEW-APP-SCOPE.md §6.2).
# Not under /oce/ (edge-cached 600s). `plan` is read-only; `mark` and `pr`
# write ONLY review_decision's export columns, each guarded by decided_at so a
# change of mind is never marked.
# ---------------------------------------------------------------------------

def _require_seed_key(request: Request) -> None:
    """X-API-Key: the api's machine key, or SEED_SYNC_KEY, a key that opens only
    these endpoints (recommended for the repository secret: the machine key
    also writes the org register and the pipeline). Header only, constant time
    (modules/apikey); never a person's token, never ?api_key=."""
    try:
        from modules import apikey
    except ImportError:                                 # pragma: no cover
        import apikey
    try:
        configured = (Config.fastapi or {}).get("key") or ""
    except Exception:                                   # pragma: no cover
        configured = ""
    sent = request.headers.get("X-API-Key")
    if apikey.ok(sent, None, configured) or apikey.ok(sent, None, os.environ.get("SEED_SYNC_KEY", "")):
        return
    raise HTTPException(401, "X-API-Key required")


def _export():
    import export_review_decisions as ex
    return ex


def _seeds_of(payload) -> dict:
    seeds = (payload or {}).get("seeds")
    if not isinstance(seeds, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in seeds.items()):
        raise HTTPException(400, 'send {"seeds": {"api/seed/x.csv": "<main\'s content>"}}')
    unknown = sorted(set(seeds) - set(_export().seed_paths()))
    if unknown:
        raise HTTPException(400, f"not a review seed: {unknown}")
    return seeds


@router.get("/seed-sync/seeds")
async def seed_sync_seeds(request: Request):
    """The seed files the daily PR must send main's content of."""
    _require_seed_key(request)
    return {"seeds": _export().seed_paths()}


@router.post("/seed-sync/plan")
async def seed_sync_plan(request: Request, payload: dict = Body(...)):
    """READ-ONLY: each seed as the PR should commit it (main's bytes + new rows,
    exactly as --emit appends them), the decisions it carries, the ones main
    already holds, and every refusal and orphan."""
    _require_seed_key(request)
    seeds = _seeds_of(payload)
    conn = await _conn()
    try:
        return await _export().sync_plan(conn, seeds)
    finally:
        await conn.close()


@router.post("/seed-sync/mark")
async def seed_sync_mark(request: Request, payload: dict = Body(...)):
    """Mark exported each decision MAIN's seed (sent) holds, checked per decision
    with the queue's own test, never on trust."""
    _require_seed_key(request)
    seeds = _seeds_of(payload)
    conn = await _conn()
    try:
        return await _export().sync_mark(conn, seeds)
    finally:
        await conn.close()


@router.post("/seed-sync/pr")
async def seed_sync_pr(request: Request, payload: dict = Body(...)):
    """Remember which seed PR carries which decisions (the Workspace status)."""
    _require_seed_key(request)
    try:
        pr = int((payload or {}).get("pr"))
    except (TypeError, ValueError):
        raise HTTPException(400, "pr must be a pull request number")
    decisions = (payload or {}).get("decisions") or []
    if not isinstance(decisions, list) or not all(
            isinstance(d, dict) and d.get("queue") and d.get("item_id") and d.get("decided_at")
            for d in decisions):
        raise HTTPException(400, "decisions: [{queue, item_id, decided_at}]")
    conn = await _conn()
    try:
        n = await _export().record_pr(conn, pr, decisions)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    finally:
        await conn.close()
    return {"ok": True, "pr": pr, "recorded": n}


@router.post("/seed-sync/evals/{step}")
async def seed_sync_evals(step: str, request: Request, payload: dict = Body(...)):
    """The test set's leg of the daily seed PR (routers/evals.py, modules/evalreview):
    `plan` (READ-ONLY: main's CSV, sent, + approved proposals), `mark` (proposals main
    already holds), `pr` (which PR carries which proposals). Same key as the rest."""
    _require_seed_key(request)
    from routers import evals
    if step in ("plan", "mark"):
        content = (payload or {}).get("content")
        if not isinstance(content, str) or not content.strip():
            raise HTTPException(400, 'send {"content": "<main\'s api/seed/eval_test_set.csv>"}')
        try:
            return await (evals.seed_plan if step == "plan" else evals.seed_mark)(content)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
    if step == "pr":
        try:
            pr = int((payload or {}).get("pr"))
            ids = [int(i) for i in (payload or {}).get("ids") or []]
        except (TypeError, ValueError):
            raise HTTPException(400, "pr: a pull request number; ids: proposal ids")
        return {"ok": True, "pr": pr, "recorded": await evals.seed_pr(pr, ids)}
    raise HTTPException(404, "plan, mark or pr")


@router.post("/queues/{name}/answers")
async def submit_answer(name: str, request: Request, payload: dict = Body(...)):
    """A volunteer's answer to one data task (docs/VOLUNTEER-TRUST-TIERS-PLAN.md
    §3.2). NOT a decision: it waits in the Data answers queue for a moderator.
    A reviewer for this queue decides it directly instead (409)."""
    _, person = await _person_gate(request, "volunteer")
    if person is None:
        raise HTTPException(403, "answering needs a signed-in volunteer")
    q = rq.REGISTRY.get(name)
    if not q:
        raise HTTPException(404, f"unknown queue {name!r}")
    mode = _mode(person, q)
    if mode == "decide":
        raise HTTPException(409, "you review this queue: decide the item directly")
    if mode != "answer":
        raise HTTPException(403, "this queue is not open to volunteers")
    item_id = (payload.get("item_id") or "").strip()
    verb = (payload.get("verb") or "").strip()
    if not item_id:
        raise HTTPException(400, "item_id is required")
    if not _volunteer_item(person, q, item_id):
        # a source of a merged queue that is not open to volunteers (NYCHA vendors)
        raise HTTPException(403, "this item is not open to volunteers")
    if verb not in q.verbs:
        raise HTTPException(400, f"{verb!r} is not an answer this queue takes; "
                                 f"expected one of {list(q.verbs)}")
    value = payload.get("value") if verb == rq.AMEND else None
    _check_amend_value(q, verb, value)
    try:
        # The SAME validation a decision gets (an amend carries a value).
        rq.Decision(item_id=item_id, verb=verb, value=value, actor=f"person:{person.id}")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    raw_source = (payload.get("source_url") or "").strip()
    source_url = rq.clean_link_url(raw_source) if raw_source else ""
    if raw_source and not source_url:
        # the same allowlist the reviewers' links use: http(s) only, never a
        # javascript: URL that an href would execute
        raise HTTPException(400, "the source must be an http(s) link")
    sig = str(payload.get("proposal_sig") or "").strip()
    if not sig:
        raise HTTPException(400, "the page did not say which proposal it showed you; reload it and answer again")
    conn = await _conn()
    try:
        try:
            item = await q.item(conn, item_id)          # one item, as for a decision
        except rq.QueueUnavailable as exc:
            raise HTTPException(503, str(exc))
        if item is None:
            raise HTTPException(404, "no such item in this queue (already settled?)")
        if _sig(item) != sig:
            # review 2026-11-14 M8: an answer is about the proposal the volunteer saw
            raise HTTPException(409, "the proposal changed since you opened it; reload the page and answer again")
        if q.seed_key(item) in await q.already_decided(conn) \
                or item_id in await rq.decisions_for(conn, q.name):
            raise HTTPException(409, "this item already has a decision")
        note = (payload.get("note") or "").strip()[:2000]
        trusted = _trusted(person, q)
        try:
            if trusted:
                # ⚠ Trusted for this queue: the answer IS the decision, credited
                # to them, in one transaction; 1 in 10 is also spot-checked (§3.3-3.4).
                out = await ta.count_directly(conn, q.name, item_id, person.id, verb, value,
                                              note, source_url, record=rq.record,
                                              make_decision=rq.Decision,
                                              proposal_sig=sig, seen=item.proposal_value)
            else:
                out = await ta.submit(conn, q.name, item_id, person.id, verb, value,
                                      note, source_url, proposal_sig=sig)
        except ta.Invalid as exc:
            raise HTTPException(429 if "an hour" in str(exc) else 400, str(exc))
    finally:
        await conn.close()
    return {"ok": True, "queue": q.name, "item_id": item_id, "counted": trusted, "answer": out}


@router.get("/track-record")
async def track_record(request: Request):
    """Per person, per queue: answers given, accepted, rejected, waiting, counted
    (trusted) and spot checks passed / failed. What an admin decides trust from
    (docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.5); admin only, like /admin/people."""
    await _person_gate(request, "admin")
    conn = await _conn()
    try:
        records = await ta.track_record(conn)
    finally:
        await conn.close()
    # JSON object keys are strings; the app looks a person up by id.
    return {"people": {str(pid): queues for pid, queues in records.items()},
            "fields": list(ta.TRACK_FIELDS)}


@router.get("/dashboard")
async def dashboard(request: Request):
    """The signed-in person's dashboard (/my; owner, 2026-10-08: "by project"), in
    one call. The app groups tasks into projects (WorkspaceNav, the menu's model);
    this serves every number and list it shows, computed once here:

      queues       the queues waiting for them (the sidebar's rows) with each
                   one's first items, and each moderation queue's items per project;
      projects     per project: their standing (the card's pill) and, where they
                   moderate, how many items wait there (null where they do not);
      tasks        the Opportunities task's count: the entries of the ONE list the
                   task and the public page read (routers/opportunities.entries,
                   counted by opportunities.counts), null when unreadable;
      do_next      three items: the planning window first, then by deadline
                   (modules/mydashboard);
      activity     their five most recent actions, each with its status;
      open_checks  spot checks open (whoever moderates data answers), for /admin.

    Every part degrades on its own: an unreadable one is null or empty, never a
    500, and never a zero that reads as "nothing to do"."""
    _, person = await _person_gate(request, "volunteer")
    if person is None:
        raise HTTPException(403, "this needs a signed-in person")
    today = md.nyc_today()
    # The Opportunities list is the task's and the public page's own cached computation;
    # it starts now and runs while the queues are counted.
    opps_task = asyncio.ensure_future(_opportunities())
    subjects = {}
    conn = await _conn()
    try:
        queues = await _queue_rows(conn, person, next_n=3, subjects=subjects)
        checks = None
        da = rq.REGISTRY.get("data-answers")
        if da is not None and _mode(person, da) == "decide":
            scope = _review_scope(person, da)
            checks = len([c for c in await ta.open_checks(conn)
                          if scope is None or wp.project_of(c["queue"]) in scope])
        mine = await _my_rows(conn, person)
        contributions = await _contribution_totals_or_none(conn, person)
    finally:
        await conn.close()
    opps = await _settle(opps_task)
    # Site tasks assigned to them (docs/SITE-TASKS-PLAN.md PR 4), each site's read rule applied.
    site_tasks = await _settle(asyncio.ensure_future(_site_tasks(person)))

    projects = {}
    moderated = _moderated_projects(person, queues)
    for slug in wp.projects():
        n = None
        if slug in moderated:
            parts = [q.get("by_project", {}).get(slug, 0) if q.get("awaiting") is not None else None
                     for q in queues if q.get("kind") == "moderation" and q.get("mode") == "decide"]
            n = None if None in parts else sum(parts)
        projects[slug] = {"standing": md.standing(person, slug, wp),
                          "moderates": slug in moderated, "moderation": n}

    tasks = {"opportunities": None}
    if opps is not None:
        tasks["opportunities"] = {"count": opps["counts"]["total"], "unit": "entries",
                                  "renewal": opps["counts"]["renewal"], "upcoming": opps["counts"]["upcoming"],
                                  "planning_window": opps["counts"]["planning_window"]}

    worked = {("renewal", r["contract_id"]) for r in mine["reviews"]}
    for a in mine["annotations"]:
        k = a.get("target_kind")
        if k == "solicitation":
            worked.add(("upcoming", a["target_id"]))
        elif k == "contract":
            worked.add(("renewal", a["target_id"]))
        elif k == "opportunity":
            ek, _, eid = (a.get("target_id") or "").partition(":")
            worked.add((ek, eid))
    entries = opps["entries"] if opps else []
    dated = md.opportunity_items(entries, today, skip=worked, planning=_in_window)
    names = {e["id"]: e.get("title") for e in entries if e["kind"] == "upcoming"}
    return {"queues": queues, "projects": projects, "tasks": tasks,
            "do_next": md.do_next(dated, md.site_task_items(site_tasks) + md.queue_items(queues)),
            "site_tasks": site_tasks,
            "activity": md.activity(_activity_items(mine, subjects, names)),
            "contribution_totals": contributions,
            "open_checks": checks}


async def _contribution_totals(conn, person) -> dict:
    """What /my/contributions lists, counted all time by where each stands. Each store's
    count is its owner's (annotate, taskanswers, sitecomments, pagereports: a store has
    one reader); modules/mydashboard turns the statuses into the totals."""
    owners = {"annotations": annotate, "answers": ta, "site_comments": sitecomments, "reports": pagereports}
    groups = []
    for source, owner in owners.items():
        for r in await owner.status_counts(conn, person.id):
            groups.append((source, {"status": r["status"], "check_result": r["check_result"]}, r["n"]))
    return md.contribution_totals(groups)


async def _contribution_totals_or_none(conn, person):
    """The totals, or None when a source cannot be read: the page then says nothing,
    never a 0 that reads as "you have sent nothing"."""
    try:
        return await _contribution_totals(conn, person)
    except Exception as exc:                            # noqa: BLE001 - one part degrades
        logger.warning("[review] contribution totals unavailable: %s", type(exc).__name__)
        return None


@router.get("/contributions/totals")
async def contribution_totals(request: Request):
    """The signed-in person's contributions, all time, by where each stands: what the
    Contributions page lists, counted (the Feed's rail reads the same from /dashboard)."""
    _, person = await _person_gate(request, "volunteer")
    conn = await _conn()
    try:
        return {"totals": await _contribution_totals(conn, person)}
    finally:
        await conn.close()


async def _site_tasks(person):
    from routers import site_tasks as sts            # late: that router imports project_sites
    return await sts.assigned_to(person)


async def _settle(task):
    """A background part's result, or None: a slow part gives up after its timeout
    but keeps running (shielded), so the page's cache is warm for the next ask."""
    try:
        return await task
    except Exception as exc:                            # noqa: BLE001 - one part degrades
        logger.warning("[review] dashboard part unavailable: %s", type(exc).__name__)
        return None


DASHBOARD_PART_TIMEOUT_S = 4
_PART_TASKS: dict = {}


def _shared_part(key: str, factory):
    """ONE computation of a part in flight at a time: a cold Renewal Review payload
    is heavy, and every dashboard opened while it computes waits on the same one
    rather than starting its own. Shielded by the callers, so a timeout never
    cancels it: it finishes and fills the page's own cache."""
    task = _PART_TASKS.get(key)
    if task is None or task.done():
        task = _PART_TASKS[key] = asyncio.ensure_future(factory())
    return task


async def _opportunities():
    """{entries, counts}: the Opportunities list (routers/opportunities.entries), the ONE
    computation the Workspace's Opportunities task, the public page and the MCP read, and
    its counts (opportunities.counts), so the dashboard can never count the task a second
    way (test_opportunities_workspace.py)."""
    from routers import opportunities as ropp
    try:
        import opportunities as opp
    except ImportError:                                 # pragma: no cover
        from modules import opportunities as opp
    data = await asyncio.wait_for(asyncio.shield(_shared_part("opportunities", ropp.entries)),
                                  DASHBOARD_PART_TIMEOUT_S)
    entries = data.get("entries")
    if not isinstance(entries, list):
        raise ValueError("the opportunities list has no entries")
    return {"entries": entries, "counts": opp.counts(entries)}


def _in_window(entry) -> bool:
    try:
        import opportunities as opp
    except ImportError:                                 # pragma: no cover
        from modules import opportunities as opp
    return opp.in_planning_window(entry)


def _moderated_projects(person, queues) -> set:
    """The projects this person moderates something in: a moderation queue they
    decide, limited to the projects its items can be in and their review scope."""
    out = set()
    for row in queues:
        q = rq.REGISTRY.get(row["queue"])
        if q is None or row.get("kind") != "moderation" or row.get("mode") != "decide":
            continue
        scope = _review_scope(person, q)
        touching = wp.projects_touching(q.name)
        out |= set(touching) if scope is None else (set(scope) & set(touching))
    return out


ACTIVITY_READ = 10      # per source, before the merge keeps the newest five


async def _my_rows(conn, person) -> dict:
    """The person's own rows from each source, newest first. A source that cannot
    be read is empty (the activity list is shorter), logged."""
    out = {"answers": [], "annotations": [], "reviews": [], "decisions": [], "evidence": []}

    async def part(key, fn):
        try:
            out[key] = await fn()
        except Exception as exc:                        # noqa: BLE001 - one source degrades
            logger.warning("[review] dashboard activity: %s unavailable: %s", key, type(exc).__name__)

    async def exists(table):
        return await conn.fetchval(f"SELECT to_regclass('{table}') IS NOT NULL")

    await part("answers", lambda: ta.answers_of(conn, person.id, limit=ACTIVITY_READ))

    async def annotations():
        return await annotate.mine(conn, person.id, limit=ACTIVITY_READ)
    await part("annotations", annotations)

    async def reviews():
        from routers import contract_review
        return await contract_review.reviews_of(conn, person.id, ACTIVITY_READ)
    await part("reviews", reviews)

    async def decisions():
        if not await exists("review_decision_event"):
            return []
        data = [q.name for q in rq.REGISTRY.values() if getattr(q, "kind", "data") == "data"]
        return [dict(r) for r in await conn.fetch(
            """SELECT e.queue, e.item_id, e.verb, e.value, e.decided_at,
                      d.verb AS current_verb, d.value AS current_value
                 FROM review_decision_event e
                 LEFT JOIN review_decision d ON d.queue = e.queue AND d.item_id = e.item_id
                WHERE e.actor = $1 AND e.queue = ANY($2::text[])
                ORDER BY e.decided_at DESC LIMIT $3""", person.actor, data, ACTIVITY_READ)]
    await part("decisions", decisions)

    async def evidence():
        from routers import solicitation_briefs
        return await solicitation_briefs.evidence_of(conn, person.id, ACTIVITY_READ)
    await part("evidence", evidence)
    return out


def _subject(subjects, queue, item_id) -> str:
    """An item's subject: its queue's, or (a merged queue's source, recorded under
    the source's own name) the merged queue's; else its id."""
    hit = (subjects.get(queue) or {}).get(item_id)
    if hit:
        return hit
    for merged in subjects.values():
        if f"{queue}:{item_id}" in merged:
            return merged[f"{queue}:{item_id}"]
    # A merged queue's id names its source first (`nycha-vendors:DK CONNECTIONS`):
    # the rest is the source's own id, which for a name-keyed source is the name.
    q = rq.REGISTRY.get(queue)
    src, _, rest = (item_id or "").partition(":")
    if q is not None and rest and src in (getattr(q, "sources", None) or {}):
        return rest
    return item_id


def _merged_queue(queue: str) -> str:
    """The merged queue a source queue's answers are recorded under (org-matching), else itself."""
    for q in rq.REGISTRY.values():
        if queue in (getattr(q, "sources", None) or {}):
            return q.name
    return queue


def _task_key(queue: str) -> str:
    """The Workspace task a queue's work belongs to: a merged queue's source is
    its merged queue's task (org-matching); a queue folded into a task (the
    assessments task's three) is that task's (workspaceprojects.task_of)."""
    for q in rq.REGISTRY.values():
        if queue in (getattr(q, "sources", None) or {}):
            return wp.task_of(q.name)
    return wp.task_of(queue)


def _activity_items(mine, subjects, names) -> list:
    """Every source's rows as activity lines (modules/mydashboard decides the
    words and the status)."""
    items = []
    counted = set()
    for a in mine["answers"]:
        q = rq.REGISTRY.get(a["queue"])
        label = q.verb_labels.get(a["verb"], "") if q is not None else ""
        if a.get("status") == "counted":
            counted.add((a["queue"], a["item_id"]))
        items.append({"task": _task_key(a["queue"]), "at": md.at(a["created_at"]),
                      "text": md.decision_text(a["queue"], a["verb"], _subject(subjects, a["queue"], a["item_id"]),
                                               a.get("value"), label),
                      "status": md.answer_status(a)})
    seen = set()
    for d in mine["decisions"]:
        # A trusted volunteer's counted answer IS a decision: listed once, as the answer.
        merged = _merged_queue(d["queue"])
        if (d["queue"], d["item_id"]) in counted or (merged, f"{d['queue']}:{d['item_id']}") in counted:
            continue
        # A re-decided item is one line: its newest decision (rows come newest first).
        if (d["queue"], d["item_id"]) in seen:
            continue
        seen.add((d["queue"], d["item_id"]))
        q = rq.REGISTRY.get(d["queue"])
        label = q.verb_labels.get(d["verb"], "") if q is not None else ""
        current = ({"verb": d["current_verb"], "value": d["current_value"]}
                   if d.get("current_verb") is not None else None)
        items.append({"task": _task_key(d["queue"]), "at": md.at(d["decided_at"]),
                      "text": md.decision_text(d["queue"], d["verb"], _subject(subjects, d["queue"], d["item_id"]),
                                               d.get("value"), label),
                      "status": md.decision_status(d, current)})
    for a in mine["annotations"]:
        items.append({"task": md.task_of_annotation(a), "at": md.at(a["created_at"]),
                      "text": md.annotation_text(a, names), "status": md.annotation_status(a)})
    for r in mine["reviews"]:
        items.append({"task": "opportunities", "at": md.at(r["created_at"]),
                      "text": f"Reviewed contract {r['contract_id']}", "status": md.review_status(r)})
    for e in mine["evidence"]:
        items.append({"task": "opportunities", "at": md.at(e["saved_at"]),
                      "text": f"Saved evidence for solicitation {names.get(e['epin']) or e['epin']}",
                      "status": None})
    return items


@router.get("/admin-todos")
async def admin_todos(request: Request):
    """The Admin home's to-dos (owner, 2026-10-08: off /my, onto /admin): open spot
    checks, and where each seed-backed queue's decisions are on their way into git
    (the stages the queue page shows: reviewqueue.export_status). Admins only.
    Each part is null when it cannot be read, never a zero."""
    await _person_gate(request, "admin")
    out = {"open_checks": None, "export": []}
    conn = await _conn()
    try:
        try:
            out["open_checks"] = len(await ta.open_checks(conn))
        except Exception as exc:                        # noqa: BLE001 - one to-do degrades
            logger.warning("[review] admin to-dos: spot checks unavailable: %s", type(exc).__name__)
        for q in rq.REGISTRY.values():
            if getattr(q, "hidden", False) or getattr(q, "kind", "data") != "data" \
                    or not getattr(q, "seed_in_git", False):
                continue
            try:
                st = await rq.export_status(conn, q)
                out["export"].append({"queue": q.name, "stages": st.get("stages") or []})
            except Exception as exc:                    # noqa: BLE001 - one queue degrades
                logger.warning("[review] admin to-dos: export status of %s unavailable: %s",
                               q.name, type(exc).__name__)
                out["export"].append({"queue": q.name, "stages": None})
    finally:
        await conn.close()
    return out


async def _credits(person_ids) -> dict:
    """{person_id: public credit}: a name only for those who opted in
    (annotate.credits). With no accounts database, everyone is anonymous."""
    try:
        pool = await useridentity._accounts()
        async with pool.acquire() as acc:
            return await annotate.credits(acc, person_ids)
    except (OSError, asyncpg.PostgresError):
        return {}


def _credit_of(actor: str, credits: dict) -> str:
    """A decision's actor as the public may read it. ⚠ Only a verified
    `person:<id>` can ever be named, and only by their public credit; anything
    else (a legacy forwarded name, which may be an email address) is anonymous."""
    if isinstance(actor, str) and actor.startswith("person:") and actor[7:].isdigit():
        return credits.get(int(actor[7:]), annotate.ANONYMOUS_CREDIT)
    return annotate.ANONYMOUS_CREDIT


@router.get("/community")
async def community(request: Request):
    """The dashboard's site-wide band (owner, 2026-10-05), for any signed-in
    person: totals (no names), each data queue's progress, recently settled
    items, and the last 30 days' leaderboard. People are named ONLY by their
    public credit, and the leaderboard lists only those who opted in."""
    await _person_gate(request, "person")
    conn = await _conn()
    try:
        totals = await ta.community_totals(conn)
        progress, subjects = [], {}
        for q in rq.REGISTRY.values():
            if getattr(q, "kind", "data") != "data":
                continue
            if getattr(q, "hidden", False):
                # merged into another queue: its progress is that queue's, but its
                # names still caption decisions recorded under it
                try:
                    subjects[q.name] = {i.item_id: i.subject for i in await q.fetch(conn, limit=10000)}
                except Exception:                       # noqa: BLE001 - a caption only
                    pass
                continue
            try:
                items = await q.fetch(conn, limit=10000)
                seeded = await q.already_decided(conn)
                decided = await rq.decisions_for(conn, q.name)
            except Exception as exc:                    # noqa: BLE001
                # Visible, never a zero (#256).
                progress.append({"queue": q.name, "question": q.question,
                                 "total": None, "done": None, "error": type(exc).__name__})
                continue
            done = sum(1 for i in items if i.item_id in decided or q.seed_key(i) in seeded)
            progress.append({"queue": q.name, "question": q.question,
                             "total": len(items), "done": done})
            subjects[q.name] = {i.item_id: i.subject for i in items}
        # Settled DATA tasks only: moderation decisions are bookkeeping about
        # people's submissions, not the community's work on the data.
        data_queues = [q.name for q in rq.REGISTRY.values() if getattr(q, "kind", "data") == "data"]
        recent = await conn.fetch(
            """SELECT queue, item_id, verb, actor, decided_at FROM review_decision
                WHERE queue = ANY($1::text[]) ORDER BY decided_at DESC LIMIT 10""", data_queues)
        board = await ta.leaderboard(conn)
    finally:
        await conn.close()
    people = {int(r["actor"][7:]) for r in recent
              if isinstance(r["actor"], str) and r["actor"].startswith("person:") and r["actor"][7:].isdigit()}
    credits = await _credits(people | {pid for pid, _ in board})
    feed = []
    for r in recent:
        q = rq.REGISTRY.get(r["queue"])
        feed.append({"queue": r["queue"],
                     "subject": subjects.get(r["queue"], {}).get(r["item_id"]) or r["item_id"],
                     "verb": (q.verb_labels.get(r["verb"], r["verb"].title()) if q else r["verb"]),
                     "by": _credit_of(r["actor"], credits),
                     "at": r["decided_at"].isoformat()})
    leaders = [{"name": credits[pid], "stood": n} for pid, n in board
               if credits.get(pid, annotate.ANONYMOUS_CREDIT) != annotate.ANONYMOUS_CREDIT][:10]
    return {"totals": totals, "progress": progress, "feed": feed, "leaderboard": leaders,
            "leaderboard_days": ta.LEADERBOARD_DAYS}


@router.get("/answers/mine")
async def my_answers(request: Request):
    """The signed-in volunteer's own answers to data tasks, newest first."""
    _, person = await _person_gate(request, "volunteer")
    if person is None:
        raise HTTPException(403, "this needs a signed-in volunteer")
    conn = await _conn()
    try:
        return {"answers": await ta.answers_of(conn, person.id)}
    finally:
        await conn.close()


def _refresh_digital_reform_soon():
    """Clear and re-warm the Digital Services caches off the request path."""
    import asyncio
    from routers import oce
    asyncio.get_running_loop().create_task(oce.refresh_digital_reform_cache())


@router.post("/queues/{name}/links")
async def add_link(name: str, request: Request, payload: dict = Body(...)):
    """Attach a related link + note to an item.

    ⚠ Many per item and independent of the decision: they accumulate BEFORE an
    answer and survive a re-decide. ⭐ Only the ones the REVIEWER flags become
    `Source:` clauses on export — a research trail and a published citation are
    not the same thing.
    """
    user, person = await _person_gate(request, *_gate_role(name))
    q = rq.REGISTRY.get(name)
    if not q:
        raise HTTPException(404, f"unknown queue {name!r}")
    item_id = (payload.get("item_id") or "").strip()
    if not item_id:
        raise HTTPException(400, "item_id is required")
    conn = await _conn()
    try:
        await _require_decider(conn, person, q, item_id)
        lid = await rq.add_link(conn, q.name, item_id,
                               payload.get("url"), payload.get("note"),
                               actor_of(user, person, payload),
                               bool(payload.get("is_source")))
    except ValueError as exc:
        # ⚠ Returned verbatim: it names WHY the URL was rejected, which is the
        # difference between fixing a typo and retyping the same bad link.
        raise HTTPException(400, str(exc))
    finally:
        await conn.close()
    return {"ok": True, "id": lid}


@router.post("/queues/{name}/links/{link_id}/delete")
async def delete_link(name: str, link_id: Int8Id, request: Request):
    """Remove one link. ⚠ Scoped to the queue, so an id cannot cross queues."""
    gated = await _person_gate(request, *_gate_role(name))
    q = rq.REGISTRY.get(name)
    if not q:
        raise HTTPException(404, f"unknown queue {name!r}")
    person = gated[1]
    conn = await _conn()
    try:
        await _require_link_decider(conn, person, q, link_id)
        gone = await rq.remove_link(conn, q.name, link_id)
    finally:
        await conn.close()
    if not gone:
        raise HTTPException(404, "no such link on this queue")
    return {"ok": True}


@router.post("/queues/{name}/links/{link_id}/source")
async def flag_link_source(name: str, link_id: Int8Id, request: Request,
                           payload: dict = Body(default={})):
    """Mark or unmark a link as one of this item's Source clauses.

    ⚠ THE REVIEWER PICKS. Promoting every link automatically would publish leads
    and half-read pages as provenance under "Source:", on a seed row making a
    claim about a named City program or vendor.
    """
    gated = await _person_gate(request, *_gate_role(name))
    q = rq.REGISTRY.get(name)
    if not q:
        raise HTTPException(404, f"unknown queue {name!r}")
    person = gated[1]
    want = bool((payload or {}).get("is_source", True))
    conn = await _conn()
    try:
        await _require_link_decider(conn, person, q, link_id)
        ok = await rq.set_link_source(conn, q.name, link_id, want)
    finally:
        await conn.close()
    if not ok:
        raise HTTPException(404, "no such link on this queue")
    return {"ok": True, "is_source": want}
