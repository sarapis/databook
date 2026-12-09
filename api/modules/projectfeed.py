"""A project site's news feed (docs/PROJECT-NEWS-PLAN.md; owner, 2026-12-06): the project's slice of what Databook
already knows. Nothing here is a second store or a second digest.

- **Its site's own events**: posts, decisions, questions, and new or revised pages, the `project` follow's events
  (modules/follows: project_post, project_site_events), scope `project:<slug>`.
- **Databook data on the project's subjects**: the follow_event rows the detectors already write (exams, lists,
  an agency's rules and hearings, Council bills and hearings, City Record notices), picked by the project's
  SUBJECTS. A subject is written exactly like a follow (kind, target, params, options) in the site's config,
  `project.feed.subjects` (beside `project.home_plan`, set through site_edits.py), so the follow's own target rule
  checks it and the follow's own match rule (`fl.match_keys`, `fl.wants`) decides what it hears. A project is, in
  effect, a reader following those things.
- **One item shape**: every item is `fl.feed_item`, the /my Feed's, so the app draws both with App\\Custom\\Feed.
- **The digest**: a person who follows the project gets these items in their existing email, because the daily
  detector run (build_follow_events.project_feed) TAGS each matching data event with `project:<slug>` for a public
  project; the `project` follow already hears that scope (`fl.wants`: option `project_data`).
- **Private projects** are never tagged (a private project cannot be followed, and the store is read by every
  delivery); their news page reads the same rows at request time, behind the site's own gate (members only).

Pure: rows in, items out. The api reads the rows (routers/project_sites.news); the detector run writes the tags.
"""
from __future__ import annotations

import json

try:
    import follows as fl
except ImportError:                                     # pragma: no cover - the api imports modules as a package
    from modules import follows as fl

# What a subject may be: kinds whose detector reads EVERY target (a feed has history at once), plus `org`, whose
# detector reads followed organizations AND every project's subject organizations (build_follow_events.orgs).
SUBJECT_KINDS = ("title", "org", "council_bill", "council_committee", "council_member", "council_topic", "notices",
                 "search", "job_search")
# `target: "*"`: every title (its options say which of a title's events: CSR hears each exam and each new list).
WILDCARD = "*"
WILDCARD_KINDS = {"title": "title:"}
MAX_SUBJECTS = 40
DAYS = 90                    # the news page reads this far back (by when Databook saw it)
TAG_DAYS = fl.SEND_WINDOW_DAYS   # the tagging pass re-decides this far back: no older event can be emailed anyway
PAGE = 50
READ_CAP = 3000              # rows one read scans; a wildcard over posting_new would need more, and is refused below
# The events scoped `project:<slug>` that are the project's OWN, never a subject's: its site's events, and the City
# newsroom items its links publish (modules/citynews, written for the digest). The tagging pass never untags these.
OWN_EVENTS = fl.PROJECT_EVENTS + ("city_news",)


def subjects_of(manifest: dict) -> tuple[list, list]:
    """The project's subjects from its live manifest, each checked by its kind's own target rule: (subjects, problems).
    A subject that does not check is left out and named in `problems` (the site's Manage page and the PR say which),
    never guessed at. Each subject: {kind, target, params, options, label}."""
    feed = ((manifest or {}).get("project") or {}).get("feed") or {}
    raw = feed.get("subjects") if isinstance(feed, dict) else None
    out, problems = [], []
    for i, s in enumerate(raw if isinstance(raw, list) else []):
        if i >= MAX_SUBJECTS:
            problems.append(f"only the first {MAX_SUBJECTS} subjects are read")
            break
        if not isinstance(s, dict):
            problems.append(f"subject {i + 1} is not a mapping")
            continue
        kind = str(s.get("kind") or "")
        label = str(s.get("label") or "").strip()
        if kind not in SUBJECT_KINDS:
            problems.append(f"subject {i + 1}: {kind or 'no kind'} cannot be a subject")
            continue
        opts = s.get("options") if isinstance(s.get("options"), dict) else {}
        if s.get("target") == WILDCARD and kind in WILDCARD_KINDS:
            chosen = {k: fl.opted(kind, opts, k) for k, _ in fl.OPTIONS.get(kind, ())}
            if "posting_new" in chosen and chosen["posting_new"]:
                problems.append(f"subject {i + 1}: every title's job postings is too many to read; choose titles")
                continue
            out.append({"kind": kind, "target": WILDCARD, "params": {}, "options": chosen,
                        "label": label or "Every civil service title"})
            continue
        try:
            c = fl.clean(kind, s.get("target"), s.get("params"), opts, "none")
        except fl.Invalid as e:
            problems.append(f"subject {i + 1} ({kind}): {e}")
            continue
        out.append({**{k: c[k] for k in ("kind", "target", "params", "options")}, "label": label or _label(c)})
    return out, problems


def _label(c: dict) -> str:
    if c["kind"] == "council_topic":
        return fl.topic_label(c["params"])
    if c["kind"] == "notices":
        return fl.notices_label(c["params"])
    return c["target"]


def _keys(s: dict) -> set:
    return set() if s["target"] == WILDCARD else fl.match_keys(s["kind"], s["target"], s["params"])


def wildcard_events(subjects: list) -> list:
    """The event names a wildcard subject hears (its options that are on): the read narrows by these, since a
    wildcard has no scope key to narrow by."""
    return sorted({k for s in subjects if s["target"] == WILDCARD for k, on in s["options"].items() if on})


def read_keys(project: str, subjects: list) -> list:
    """The scope keys the news read asks for: the site's own scope and every subject's (fl.match_keys)."""
    return sorted({f"project:{project}"}.union(*[_keys(s) for s in subjects]))


def hears(subject: dict, event: dict) -> bool:
    """Whether a subject hears an event: the follow's own rules (a scope key in common, then fl.wants with the
    subject's options), or for a wildcard, any scope of its kind."""
    scope = set(event.get("scope") or ())
    if subject["target"] == WILDCARD:
        prefix = WILDCARD_KINDS[subject["kind"]]
        if not any(k.startswith(prefix) for k in scope):
            return False
    elif not _keys(subject) & scope:
        return False
    return fl.wants(subject, {**event, "facts": _facts(event)})


def which(subjects: list, event: dict):
    """The first subject that hears this event (its label is the item's), or None."""
    for s in subjects:
        if hears(s, event):
            return s
    return None


def _facts(e: dict) -> dict:
    f = e.get("facts")
    if isinstance(f, str):
        try:
            return json.loads(f or "{}")
        except ValueError:
            return {}
    return f if isinstance(f, dict) else {}


def items(project: str, name: str, subjects: list, events: list) -> list:
    """The news, newest first by when Databook saw it: the site's own events (scope `project:<slug>`, minus a data
    event a subject no longer hears: a tag left from an older subject list) and every data event a subject hears.
    Each is fl.feed_item, labelled with the project's name or the subject's label. Pure."""
    tag, out, seen = f"project:{project}", [], set()
    for e in events:
        if e["id"] in seen or e["event"] == "city_news":
            continue                # City newsroom items: the page reads them from feed_item (modules/citynews)
        if e["event"] in fl.PROJECT_EVENTS:
            if tag not in (e.get("scope") or ()):
                continue
            seen.add(e["id"])
            out.append(fl.feed_item(e, "project", name))
            continue
        s = which(subjects, e)
        if s is None:
            continue
        seen.add(e["id"])
        out.append(fl.feed_item(e, s["kind"], s["label"]))
    out.sort(key=lambda u: (u["created_at"], u["id"]), reverse=True)
    return out


def tag_changes(project: str, subjects: list, events: list, tagged: set, since=None) -> tuple[list, list]:
    """For the digest: (ids to tag, ids to untag) with `project:<slug>`, from the data events of the last TAG_DAYS
    (`events`) and the ids that carry the tag now (`tagged`). The site's own events are never untagged. Pure.

    `since` is the project's tagging BASELINE (review of #1646, 2026-12-07): only an event Databook saw after it is
    tagged, so a project's first pass emails nobody its history (the news page still shows it: it reads untagged).
    None tags nothing: the caller records the baseline first (baseline_of)."""
    own = {e["id"] for e in events if e["event"] in OWN_EVENTS}
    want = {e["id"] for e in events if e["id"] not in own and since is not None and e["created_at"] > since
            and which(subjects, e) is not None}
    return sorted(want - tagged), sorted(set(tagged) - want - own)


# The tagging baseline lives in follow_state (kind STATE_KIND, target the project), the detectors' own "last look".
STATE_KIND = "project_feed"


def baseline_of(state, now):
    """(since, new_state): a project's tagging baseline from its follow_state, or `now` on its first pass, when the
    caller stores new_state. A project that went private has its baseline cleared, so going public again starts over."""
    since = (state or {}).get("baseline")
    if since:
        return since, None
    return now, {"baseline": now}


def merge(*feeds) -> list:
    """Several item lists as one, newest first by when Databook saw each (ids differ in kind: str for newsroom items)."""
    out, seen = [], set()
    for u in (u for f in feeds for u in f):
        if u["event"] in ("city_news", "org_news") and u.get("source_url"):
            if u["source_url"] in seen:
                continue                # one release, heard by a newsroom link and by an org subject: one item
            seen.add(u["source_url"])
        out.append(u)
    out.sort(key=lambda u: (u["created_at"], u.get("occurred_on") or "", str(u["id"])), reverse=True)
    return out


def counts(items_: list) -> dict:
    """How many items of each provenance, for the page's line and the PR's measure."""
    out = {"project": 0, "city": 0, "derived": 0}
    for u in items_:
        out[u.get("provenance", "city")] = out.get(u.get("provenance", "city"), 0) + 1
    return out


# The SQL lives with the follow tables' one owner (modules/follows: test_the_router_and_the_detector_are_the_only_readers).
NEWS_SQL = fl.PROJECT_NEWS_SQL.replace("{READ_CAP}", str(READ_CAP))
TAGGED_SQL, TAG_SQL, UNTAG_SQL = fl.PROJECT_TAGGED_SQL, fl.PROJECT_TAG_SQL, fl.PROJECT_UNTAG_SQL
# Every live site's project block (its name, read setting and feed), for the detectors and the tagging pass.
LIVE_PROJECTS_SQL = ("SELECT l.project, v.manifest -> 'project' AS block FROM project_site_live l "
                     "JOIN project_site_version v ON v.id = l.version_id ORDER BY l.project")


def live_subjects(rows) -> dict:
    """{project: (subjects, public)} from LIVE_PROJECTS_SQL rows: only projects that name subjects."""
    out = {}
    for r in rows:
        block = r["block"] if "block" in r.keys() else None
        block = json.loads(block) if isinstance(block, str) else (block if isinstance(block, dict) else {})
        subs, _ = subjects_of({"project": block})
        if subs:
            out[r["project"]] = (subs, block.get("read", "public") == "public")
    return out


def detector_targets(by_project: dict, kind: str) -> list:
    """The targets of one kind that the projects' subjects name (orgs: build_follow_events.orgs reads these too)."""
    return sorted({s["target"] for subs, _ in by_project.values() for s in subs if s["kind"] == kind and s["target"] != WILDCARD})
