"""Which project a queue, or one item of a queue, is in: the Workspace's PROJECTS
as a permission scope (owner, 2026-10-08).

The definitions live in ONE data file, `api/seed/workspace_projects.json`, read
here (grants: modules/useridentity.Person.may) and by the app (the menu and the
grant form: App\\Custom\\WorkspaceProjects, reading a byte-identical copy that
test_workspace_projects.py pins).

Vocabulary:
- a UNIT is what a grant can cover: a queue name (`license-replacements`), or
  `queue#target` for a queue whose items belong to different tasks
  (`contract-annotations#contract`, `contract-annotations#solicitation`), or a
  name that is not a review queue at all (`vendor-hq`, `opinions`);
- a grant's scope `project:<slug>` covers every unit its project's tasks govern;
- a unit NO project names belongs to the `unassigned` project, for permissions as
  for the menu: a new queue is never outside every project grant;
- a `by_project` queue (site-comments) has one unit per project, `queue#<slug>`,
  in that project: a project site's answers are moderated by its own reviewers.

⚠ A queue is ITEM-SCOPED when its items can sit in different projects: one named
with a `#target`, or listed in `item_scoped` (data-answers, whose items follow
their own data queue). For such a queue a project grant NEVER matches the whole
queue; the caller must resolve the item's unit (reviewqueue's `unit_of`).
"""
from __future__ import annotations

import json
import os

SCOPE_PREFIX = "project:"
PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))),
                    "seed", "workspace_projects.json")

_cache: dict = {}


def _data() -> dict:
    if "data" not in _cache:
        with open(PATH, encoding="utf-8") as f:
            raw = json.load(f)
        units: dict = {}
        order = []
        for p in raw["projects"]:
            order.append(p["slug"])
            for t in p["tasks"]:
                named = list(t.get("governs") or [])
                if t["key"].startswith("queue:"):
                    named.insert(0, t["key"][len("queue:"):])
                for u in named:
                    # ⚠ One unit, one project: a unit two projects both claimed would
                    # make "which reviewer moderates this" depend on file order.
                    if u in units and units[u] != p["slug"]:
                        raise ValueError(f"{u!r} is governed by both {units[u]!r} and {p['slug']!r}")
                    units[u] = p["slug"]
        if raw["unassigned"] not in order:
            raise ValueError(f"unassigned project {raw['unassigned']!r} is not a project")
        item_scoped = set(raw.get("item_scoped") or ()) | {u.split("#", 1)[0] for u in units if "#" in u}
        _cache["data"] = {"raw": raw, "units": units, "order": order,
                          "unassigned": raw["unassigned"], "item_scoped": item_scoped,
                          "by_project": set(raw.get("by_project") or ())}
    return _cache["data"]


def projects() -> list:
    """Every project slug, in the file's order."""
    return list(_data()["order"])


def is_project(slug: str) -> bool:
    return slug in _data()["order"]


def unassigned() -> str:
    return _data()["unassigned"]


def labels() -> dict:
    return {p["slug"]: p["label"] for p in _data()["raw"]["projects"]}


def scope_project(scope) -> str | None:
    """The project a grant's scope names (`project:<slug>`), or None for a
    scope-less or single-queue grant."""
    if isinstance(scope, str) and scope.startswith(SCOPE_PREFIX):
        return scope[len(SCOPE_PREFIX):] or None
    return None


def project_scope(slug: str) -> str:
    return SCOPE_PREFIX + slug


def is_item_scoped(queue: str) -> bool:
    return queue in _data()["item_scoped"]


def project_of(unit: str) -> str | None:
    """The project a unit is in. `queue#target` falls back to its queue when the
    target is not named; anything nobody names is the unassigned project.
    ⚠ The bare name of an ITEM-SCOPED queue is in no one project: None, so a
    project grant never matches an item whose unit could not be resolved."""
    units = _data()["units"]
    if unit in units:
        return units[unit]
    queue, _, target = (unit or "").partition("#")
    if target and queue in _data()["by_project"]:
        # One unit per project (site-comments#digital-services): the project it
        # names, and no project at all for a slug that is not one.
        return target if is_project(target) else None
    if "#" in (unit or "") and queue in units:
        return units[queue]
    if "#" not in (unit or "") and is_item_scoped(unit or ""):
        return None
    return _data()["unassigned"]


def whole_queue_project(queue: str) -> str | None:
    """The ONE project every item of `queue` is in, or None when its items can
    sit in different projects (item-scoped): then only the item says."""
    if not queue or is_item_scoped(queue):
        return None
    return project_of(queue)


def projects_touching(queue: str) -> set:
    """Every project that may hold an item of `queue`: the projects naming one of
    its units, or (for data-answers, which follows every data queue) all of them.
    ⚠ An item of an unnamed target would land in the unassigned project
    (project_of) without this listing it: test_workspace_projects.py pins that
    every target kind annotate accepts is named, so none is unnamed."""
    d = _data()
    if queue in set(d["raw"].get("item_scoped") or ()):
        return set(d["order"])
    if not is_item_scoped(queue):
        return {project_of(queue)}
    return {p for u, p in d["units"].items() if u.split("#", 1)[0] == queue}


def task_of(queue: str) -> str:
    """The Workspace TASK a queue's work is listed under: a task that names the queue in its
    `governs` (the Open-source and AI-coding assessments task holds three queues; plan
    docs/OPPORTUNITIES-PLAN.md §4.4), else the queue's own `queue:<name>` task. The app's
    WorkspaceProjects::taskOf mirrors it, so the menu, /my and its activity agree."""
    for p in _data()["raw"]["projects"]:
        for t in p["tasks"]:
            if not t["key"].startswith("queue:") and queue in (t.get("governs") or []):
                return t["key"]
    return f"queue:{queue}"
