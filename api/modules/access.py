"""THE one owner of what a person's grants mean (docs/ACCESS-MODEL-PLAN.md, owner 2026-11-23).

Site levels (no scope):   admin · moderator · ai          (+ `pro`, parked: D4)
Project ladder (`project:<slug>`, each level includes the ones below):
                          member (1) · manager (2) · project-admin (3)
A Subscriber is an `email_subscription` row, never a grant: nothing here reads it.

Every gate asks `resolve(grants)` and the capability methods below; nothing else compares
role strings (test_access_matrix.py::test_no_surface_re_derives_access). The app's twin is
App\\Identity\\Access; both answer every case in api/seed/access_cases.json.

LEGACY ROWS (read until `identity:migrate-roles --apply` rewrites them, plan §6). Each maps
to what the migration writes, so a person's access does not change on migration day:
  volunteer (none)        -> ai                     (ASK_ROLE=volunteer gave them /ask)
  volunteer@p             -> member@p  + ai
  reviewer (none)         -> moderator + ai + decides every queue (no project level: exactly
                             what it opened before; the owner chooses its successor, D14)
  reviewer@<queue>        -> ai + decides that queue (the owner chooses its successor)
  reviewer@p              -> manager@p + ai
  trusted@p               -> manager@p + ai        (D8: trusted is dropped)
  vendor-review           -> manager@<the project that governs vendor-hq>
  project-admin@p         -> project-admin@p + ai  (it had /ask through may("volunteer"))
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone

SITE_ROLES = ("admin", "moderator", "ai")
PROJECT_ROLES = ("member", "manager", "project-admin")
PARKED = ("pro",)
LEGACY_ROLES = ("volunteer", "reviewer", "trusted", "vendor-review")
# What a grant row may hold while the migration is pending; after P4 LEGACY_ROLES leave.
ROLES = SITE_ROLES + PROJECT_ROLES + PARKED + LEGACY_ROLES
RANK = {"member": 1, "manager": 2, "project-admin": 3}
SCOPE_PREFIX = "project:"


def _projects():
    """modules/workspaceprojects, loaded BY PATH (conftest replaces `modules` with a mock)."""
    mod = sys.modules.get("workspaceprojects")
    if mod is None or not hasattr(mod, "whole_queue_project"):
        import importlib.util
        path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "workspaceprojects.py")
        spec = importlib.util.spec_from_file_location("workspaceprojects", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.modules["workspaceprojects"] = mod
    return mod


def live(g: dict) -> bool:
    """False for a grant past its expiry (the SQL drops those too; this holds the rule for
    a grant that reaches here some other way)."""
    exp = g.get("expires_at")
    if exp is None or exp == "":
        return True
    if isinstance(exp, str):
        try:
            exp = datetime.fromisoformat(exp.replace("Z", "+00:00"))
        except ValueError:
            return False
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    return exp > datetime.now(timezone.utc)


def scope_project(scope) -> str | None:
    if isinstance(scope, str) and scope.startswith(SCOPE_PREFIX):
        return scope[len(SCOPE_PREFIX):] or None
    return None


@dataclass(frozen=True)
class Access:
    site: frozenset = frozenset()
    levels: dict = field(default_factory=dict)   # slug -> 1..3
    pro: bool = False
    # LEGACY ONLY: queues a reviewer grant decides outside the ladder ("*" = every queue).
    legacy_queues: frozenset = frozenset()

    # ── site levels ──
    @property
    def admin(self) -> bool:
        return "admin" in self.site

    @property
    def moderator(self) -> bool:
        return self.admin or "moderator" in self.site

    @property
    def ai(self) -> bool:
        return self.admin or "ai" in self.site

    @property
    def holds_pro(self) -> bool:
        return self.admin or self.pro

    # ── the project ladder ──
    def level(self, project: str | None) -> int:
        if self.admin:
            return 3
        return self.levels.get(project or "", 0)

    def member(self, project: str | None) -> bool:
        return self.level(project) >= 1

    def manager(self, project: str | None) -> bool:
        return self.level(project) >= 2

    def project_admin(self, project: str | None) -> bool:
        return self.level(project) >= 3

    def projects_at(self, rank: int) -> set:
        """Projects this person holds `rank` or more on BY GRANT (admin's everywhere is not listed)."""
        return {p for p, r in self.levels.items() if r >= rank}

    def manages_any(self) -> bool:
        return self.admin or bool(self.projects_at(2))

    def member_any(self) -> bool:
        return self.admin or bool(self.projects_at(1))

    # ── capabilities ──
    def decides(self, queue: str | None = None, project: str | None = None) -> bool:
        """Decide a queue's items / review task work (D11): the owning project's Managers."""
        if self.admin or "*" in self.legacy_queues or (queue and queue in self.legacy_queues):
            return True
        if project is None and queue:
            wp = _projects()
            project = wp.whole_queue_project(queue)
            if project is None:
                # An item-scoped queue: only the item names its project, so the WHOLE queue
                # is decided only by someone who manages every project its items can be in.
                touching = wp.projects_touching(queue)
                return bool(touching) and all(self.manager(p) for p in touching)
        if project is None:
            return self.manages_any()
        return self.manager(project)

    def moderates(self, project: str | None = None) -> bool:
        """Moderate content (D1): a Moderator everywhere, a project's Managers on their own.
        With no project, the question is SITE-WIDE moderation: a Moderator (or admin) only."""
        if self.moderator:
            return True
        return project is not None and self.manager(project)

    def as_dict(self) -> dict:
        return {"site": sorted(self.site), "levels": dict(sorted(self.levels.items())), "pro": self.pro,
                "legacy_queues": sorted(self.legacy_queues)}


def resolve(grants) -> Access:
    """A person's live grants -> their Access. Unknown roles and malformed scopes count for nothing."""
    wp = _projects()
    site: set = set()
    levels: dict = {}
    pro = False
    queues: set = set()

    def lift(project, rank):
        # A grant's project is checked when it is WRITTEN (App\Identity\GrantScopes); here a
        # retired project's slug simply opens a site that no longer exists.
        if project:
            levels[project] = max(levels.get(project, 0), rank)

    for g in grants or []:
        if not live(g):
            continue
        role, scope = g.get("role"), (g.get("scope") or None)
        project = scope_project(scope)
        if role in SITE_ROLES:
            if scope is None:
                site.add(role)
        elif role in PROJECT_ROLES:
            if role == "project-admin":
                site.add("ai")          # legacy-equivalent: a project admin had /ask
            lift(project, RANK[role])
        elif role == "pro":
            pro = True
        # ── legacy rows, until the migration (module docstring) ──
        elif role == "volunteer":
            site.add("ai")
            lift(project, 1)
        elif role in ("reviewer", "trusted"):
            site.add("ai")
            if scope is None:
                if role == "reviewer":
                    site.add("moderator")
                    queues.add("*")
            elif project is not None:
                lift(project, 2)
            elif role == "reviewer":
                queues.add(scope)
        elif role == "vendor-review":
            lift(wp.project_of("vendor-hq"), 2)
    return Access(site=frozenset(site), levels=levels, pro=pro, legacy_queues=frozenset(queues))


def successors(role: str, scope: str | None):
    """The grant rows a LEGACY (role, scope) becomes (plan §6), or None when the owner must
    choose (a scope-less or single-queue reviewer: D14). A new role maps to itself. Used by
    identity:migrate-roles and by an invitation sent before the change (its twin is
    App\\Identity\\Access::successors)."""
    project = scope_project(scope)
    if role in SITE_ROLES + PARKED:
        return [(role, scope)]
    if role in PROJECT_ROLES:
        return [(role, scope)]
    if role == "volunteer":
        return [("ai", None)] + ([("member", scope)] if project else [])
    if role == "trusted":
        return [("ai", None), ("manager", scope)] if project else [("ai", None)]
    if role == "reviewer":
        return [("ai", None), ("manager", scope)] if project else None
    if role == "vendor-review":
        return [("manager", SCOPE_PREFIX + _projects().project_of("vendor-hq"))]
    return []


def may(access: Access, verb: str, scope: str | None = None, project: str | None = None) -> bool:
    """The api's gate verbs (org_admin.gate, Person.may) as capabilities. `scope` is a queue
    or unit, `project` the project of the item in question.
      person         any signed-in person
      volunteer      contribute (D10: anyone signed in; moderated by the owning project)
      reviewer       decide a queue / review task work (D11: the owning project's Managers)
      trusted        a contribution counts at once: the same people who decide it
      access         work a project's closed tasks: its Members
      moderator      moderate content (D1)
      vendor-review  Vendor HQ: Managers of the project that governs it
      ai             /ask (D3)
      pro            parked (D4): a pro grant or admin
      admin          site admin
      member/manager/project-admin   that level on `project`"""
    wp = _projects()
    if verb == "person" or verb == "volunteer":
        return True
    if verb == "admin":
        return access.admin
    if verb in ("reviewer", "trusted"):
        return access.decides(scope, project)
    if verb == "access":
        p = project or (wp.whole_queue_project(scope) if scope else None)
        return access.member(p) if p else access.member_any()
    if verb == "moderator":
        return access.moderates(project)
    if verb == "vendor-review":
        return access.manager(wp.project_of("vendor-hq"))
    if verb == "ai":
        return access.ai
    if verb == "pro":
        return access.holds_pro
    if verb in RANK:
        if project is None:
            return access.admin or bool(access.projects_at(RANK[verb]))
        return access.level(project) >= RANK[verb]
    return False
