"""The rules behind /my, the signed-in person's dashboard (owner, 2026-10-08:
"dashboard by project"). ONE owner for what the app renders and never decides:

  - a person's STANDING in a project (the pill on its card);
  - DO NEXT: which three items come first (ranked by deadline);
  - RECENT ACTIVITY: what the person did, said in one line, with its status.

Pure functions over rows the router has already read, so every rule is tested
without a database (tests/test_my_dashboard.py). Labels of TASKS stay the app's
(App\\Custom\\WorkspaceNav): these return task KEYS (`opportunities`, `assessments`,
`queue:<name>`), never their names.
"""
from __future__ import annotations

import datetime

DO_NEXT_CAP = 3
ACTIVITY_CAP = 5

# The pill on a project card, strongest first: Project admin, Manager ("reviewer"), Member ("access").
STANDINGS = ("project-admin", "reviewer", "access")

# Activity statuses: the three the page renders as pills (None = no pill).
LIVE, WAITING, NOT_ACCEPTED = "live", "waiting", "not_accepted"


# ── standing ────────────────────────────────────────────────────────────────

def standing(person, project: str, wp=None) -> str | None:
    """The person's level IN `project` (modules/access, docs/ACCESS-MODEL-PLAN.md §4.2):

      project-admin  its Project admin (an admin counts);
      reviewer       a Manager of it;
      access         a Member of it;
      None       neither (a Subscriber gets updates, not a pill).

    `wp` is unused, kept for callers."""
    if person is None:
        return None
    if person.may("project-admin", project=project):
        return "project-admin"
    if person.may("manager", project=project):
        return "reviewer"
    if person.may("member", project=project):
        return "access"
    return None


# ── do next ─────────────────────────────────────────────────────────────────

def nyc_today() -> datetime.date:
    """Today in New York, where every deadline on the dashboard is set. The box runs on
    UTC, so `date.today()` turned a solicitation due today into "past" from 8 pm Eastern
    (owner, 2026-10-09: use NYC time)."""
    from zoneinfo import ZoneInfo
    return datetime.datetime.now(ZoneInfo("America/New_York")).date()


def opportunity_items(entries, today: datetime.date, skip=(), planning=None) -> list:
    """Opportunities entries (modules/opportunities, the list the Workspace's Opportunities
    task and the public page both read) whose decision date is today in New York or later.
    An entry with no decision date (a renewal pending, a planned solicitation whose date
    passed) has no deadline to work to and is left to the queue. `skip`: (kind, id) pairs
    the person already worked; `planning(entry)`: is the decision 6 to 12 months away
    (the router passes the list module's own test), which Do next puts first (plan §4.4)."""
    out = []
    for e in entries or []:
        dec = e.get("decision") or {}
        try:
            due = datetime.date.fromisoformat(dec["date"]) if dec.get("date") else None
        except (TypeError, ValueError):
            due = None
        if due is None or due < today or (e.get("kind"), e.get("id")) in skip:
            continue
        kind = "due" if dec.get("basis") == "responses due" else ("ends" if e["kind"] == "renewal" else "planned")
        title = e.get("title") or (e.get("vendor") or {}).get("name") or e["id"]
        out.append({"kind": "opportunity", "task": "opportunities", "entry_kind": e["kind"], "id": e["id"],
                    "title": title, "deadline": due.isoformat(), "deadline_kind": kind,
                    "planning": bool(planning(e)) if planning else False, "verb": "Research"})
    return out


def queue_items(queue_rows) -> list:
    """Items waiting in the person's queues (no deadline): the first of each
    queue, then the second of each, so one queue cannot take every slot."""
    rows = [q for q in queue_rows or [] if q.get("kind", "data") == "data"
            and isinstance(q.get("awaiting"), int) and q["awaiting"] > 0]
    out = []
    for rnd in range(DO_NEXT_CAP):
        for q in rows:
            nxt = q.get("next") or []
            if rnd < len(nxt):
                out.append({"kind": "queue", "task": f"queue:{q['queue']}", "queue": q["queue"],
                            "id": nxt[rnd]["item_id"], "title": nxt[rnd]["subject"] or nxt[rnd]["item_id"],
                            "deadline": None, "deadline_kind": None,
                            "verb": "Decide" if q.get("mode") == "decide" else "Answer"})
    return out


def site_task_items(mine) -> list:
    """Site tasks assigned to the person (routers/site_tasks.assigned_to: {project: [task]},
    already through each site's read rule): undated, In Progress and Review first (the work
    under way), then the rest, newest change first; one project cannot take every slot."""
    order = {"in_progress": 0, "review": 1, "open": 2, "idea": 3}
    per = {}
    for p, ts in sorted((mine or {}).items()):
        newest = sorted(ts, key=lambda t: str(t.get("updated_at") or ""), reverse=True)
        per[p] = sorted(newest, key=lambda t: order.get(t.get("status"), 9))     # stable: newest first within
    out = []
    for rnd in range(DO_NEXT_CAP):
        for project, ts in per.items():
            if rnd < len(ts):
                t = ts[rnd]
                out.append({"kind": "site_task", "task": f"site-tasks:{project}", "project": project,
                            "id": t["number"], "title": f"{t['ref']} {t['title']}", "status": t.get("status_label"),
                            "deadline": None, "deadline_kind": None, "verb": "Open"})
    return out


def do_next(dated: list, undated: list, cap: int = DO_NEXT_CAP) -> list:
    """Items with a deadline first: those in the planning window first (the Opportunities
    queue's own order, plan §4.4), each group soonest first (a tie keeps the given order);
    items without one only fill what is left."""
    ranked = sorted(dated, key=lambda i: (not i.get("planning", False), i["deadline"]))
    return (ranked + list(undated))[:cap]


# ── recent activity ─────────────────────────────────────────────────────────

def answer_status(row) -> str | None:
    """A volunteer's answer to a data task (taskanswers.answers_of)."""
    if row.get("check_result") == "failed":
        return NOT_ACCEPTED                # a spot check overturned it
    return {"accepted": LIVE, "counted": LIVE, "pending": WAITING,
            "rejected": NOT_ACCEPTED}.get(row.get("status"))


def annotation_status(row) -> str | None:
    """A correction, note or opinion (annotate.mine). An opinion is `counted`."""
    if row.get("check_result") == "failed":
        return NOT_ACCEPTED
    return {"accepted": LIVE, "counted": LIVE, "pending": WAITING, "rejected": NOT_ACCEPTED,
            "dismissed": NOT_ACCEPTED, "voided": NOT_ACCEPTED}.get(row.get("status"))


def review_status(row) -> str | None:
    """A contract review (contract_review)."""
    return {"accepted": LIVE, "pending": WAITING, "rejected": NOT_ACCEPTED,
            "dismissed": NOT_ACCEPTED, "voided": NOT_ACCEPTED}.get(row.get("status"))


def decision_status(event, current) -> str:
    """A queue decision the person recorded (review_decision_event), against the
    item's CURRENT decision (review_decision): it stands while the current one
    says the same thing; someone deciding otherwise since is an overturn."""
    if current is None:
        return LIVE
    same = (current.get("verb") == event.get("verb")
            and (current.get("value") or None) == (event.get("value") or None))
    return LIVE if same else NOT_ACCEPTED


_MATCH = {"accept": "Matched {s} to its PASSPort record", "reject": "Recorded {s} as no match"}
_PHRASES = {
    "org-matching": _MATCH, "nycha-vendors": _MATCH, "org-vendors": _MATCH,
    "program-names": {"accept": "Confirmed {s} as a program name",
                      "reject": "Recorded {s} as not a program",
                      "amend": "Classified {s} as {v}"},
    "license-replacements": {"accept": "Judged {s} a viable replacement",
                             "reject": "Judged {s} not a replacement"},
}


def decision_text(queue: str, verb: str, subject: str, value=None, verb_label: str = "") -> str:
    """One line for a decision or an answer on a data queue."""
    tpl = _PHRASES.get(queue, {}).get(verb)
    if tpl:
        return tpl.format(s=subject, v=value or "")
    label = verb_label or verb.title()
    return f"{label}: {subject}"


def annotation_text(row, names=None) -> str:
    """One line for a contribution (annotate.mine row); `names` maps a target id
    to a readable name where the router has one (a solicitation's)."""
    kind, target = row.get("target_kind"), row.get("target_id") or ""
    if kind == "solicitation":
        what = f"solicitation {(names or {}).get(target) or target}"
    elif kind == "opportunity":
        ek, _, eid = target.partition(":")
        what = f"{'solicitation' if ek == 'upcoming' else 'contract'} {(names or {}).get(eid) or eid}"
    else:
        what = f"contract {target}"
    if row.get("kind") == "opinion":
        return f"Gave an opinion on {what}"
    if row.get("kind") == "note":
        return f"Added a note on {what}"
    label = (row.get("label") or row.get("field") or "a field").strip()
    return f"Corrected the {label[:1].lower() + label[1:]} for {what}"


def task_of_annotation(row) -> str:
    """A contribution on a contract, a solicitation or an Opportunities entry is the
    Opportunities task's (plan §4.4); a note on a Procurement Integrity review, that one's."""
    return "integrity" if row.get("target_kind") == "review" else "opportunities"


# ── contribution totals (re-review 2026-12-04, N8: Board 1's "14 published · 2 waiting") ──
# ONE count of everything /my/contributions lists, all time, by where each stands: the
# Feed's rail and the Contributions page both print it, so they cannot disagree. The
# statuses are the activity list's own (annotation_status, answer_status), plus PRIVATE:
# what went only to the project team (a comment sent privately) or to the reviewers (a
# report on a page), which is never published and so is never "live" or "not accepted".
PRIVATE = "private"
TOTAL_KEYS = (LIVE, WAITING, NOT_ACCEPTED, PRIVATE)


def comment_status(row) -> str | None:
    """An answer or comment on a project site (sitecomments.STATUSES, plus `team`)."""
    return {"published": LIVE, "team": PRIVATE, "hidden": NOT_ACCEPTED}.get(row.get("status"))


TOTAL_SOURCES = {
    "annotations": annotation_status,       # notes and corrections on contracts and solicitations
    "answers": answer_status,               # answers to data tasks
    "site_comments": comment_status,        # answers and comments on project sites
    "reports": lambda row: PRIVATE,         # "How can we improve this page?"
}


def contribution_totals(groups) -> dict:
    """`groups`: (source, row, n) where row carries the `status` and `check_result` the
    n contributions share. A row whose status counts nowhere (a superseded answer:
    the newer one counts) is left out. Returns each key's count and `total`."""
    out = dict.fromkeys(TOTAL_KEYS, 0)
    for source, row, n in groups:
        key = TOTAL_SOURCES[source](row)
        if key is not None:
            out[key] += int(n or 0)
    out["total"] = sum(out[k] for k in TOTAL_KEYS)
    return out


def activity(items, cap: int = ACTIVITY_CAP) -> list:
    """Newest first, `cap` of them. Each item: {task, text, at (iso), status}."""
    return sorted((i for i in items if i.get("at")), key=lambda i: i["at"], reverse=True)[:cap]


def at(value) -> str | None:
    """A timestamp as ISO text (rows from different sources come as either)."""
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    return value or None
