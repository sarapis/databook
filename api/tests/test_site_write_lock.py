"""Every write that changes a project site's rows and publishes holds the project's site
lock from the FIRST statement of its transaction (Alix's full review 2026-11-10, M16).

Without it, two saves each loaded the rows, applied their own change and built from a
snapshot missing the other's; the last store won, both editors were told "published",
and two new questions took the same max+1 number (one 500'd on the unique constraint).
The only lock was the FOR UPDATE in projectsites.store_version, after the build.

These run each write path against a fake connection that records statements, so a
path that loads, builds or writes before the lock fails here.
"""
import asyncio
import importlib
import importlib.util
import json
import os
import sys
import types

import pytest

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCK_SQL = "SELECT pg_advisory_xact_lock($1, hashtext($2))"


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ps = _load("projectsites_lock_t", "modules/projectsites.py")


class Conn:
    """Records every statement, and BEGIN/END for each (possibly nested) transaction."""

    def __init__(self):
        self.log = []

    def transaction(self):
        conn = self

        class _T:
            async def __aenter__(self):
                conn.log.append(("BEGIN",))

            async def __aexit__(self, *exc):
                conn.log.append(("END",))
                return False
        return _T()

    async def execute(self, sql, *args):
        self.log.append((sql, *args))

    async def fetchval(self, sql, *args):
        self.log.append((sql, *args))
        return None

    async def fetchrow(self, sql, *args):
        self.log.append((sql, *args))
        return None

    async def fetch(self, sql, *args):
        self.log.append((sql, *args))
        return []

    async def close(self):
        pass


def _model():
    return {"documents": [], "questions": [], "pages": [], "config": {}}


def _sitebuild(conn_log):
    """A real sitebuild with the real projectsites, the compiler and row loader stubbed."""
    sb = _load("sitebuild_lock_t", "modules/sitebuild.py")
    sb.ps = ps

    async def load(conn, project):
        conn.log.append(("LOAD", project))
        return _model()

    async def build(conn, project, url=None, model=None):
        conn.log.append(("BUILD", project))
        return {"manifest": {}, "fragments": {}, "sources": {}, "sha256": "x"}
    sb.sc = types.SimpleNamespace(load=load)
    sb.build = build
    return sb


def _first_after_begin(log):
    i = next(k for k, e in enumerate(log) if e[0] == "BEGIN")
    j = next(k for k in range(i, len(log)) if log[k][0] not in ("BEGIN",))
    return log[j]


def _assert_locked_first(log, project):
    assert log and log[0] == ("BEGIN",), f"the write must open its transaction first: {log[:3]}"
    first = _first_after_begin(log)
    assert first == (LOCK_SQL, ps.LOCK_SITE_CONTENT, project), \
        f"the first statement inside the transaction must be the project's site lock, not {first}"


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_the_router_change_takes_the_project_lock_before_it_loads_the_rows(monkeypatch):
    rps = importlib.import_module("routers.project_sites")
    conn = Conn()
    sb = _sitebuild(conn.log)

    async def _conn():
        return conn
    monkeypatch.setattr(rps, "sitebuild", sb)
    monkeypatch.setattr(rps, "_conn", _conn)

    async def apply(model, c):
        c.log.append(("APPLY",))
        return {"slug": "q"}
    out = _run(rps._change("p", apply))
    assert out["ok"]
    _assert_locked_first(conn.log, "p")
    kinds = [e[0] for e in conn.log]
    assert kinds.index("LOAD") < kinds.index("APPLY") < kinds.index("BUILD")


def test_a_publish_on_its_own_takes_the_project_lock_before_it_builds():
    """/rebuild, put_figures and every tool call sitebuild.publish with no lock of their own."""
    conn = Conn()
    sb = _sitebuild(conn.log)
    _run(sb.publish(conn, "p"))
    _assert_locked_first(conn.log, "p")
    kinds = [e[0] for e in conn.log]
    assert kinds.index(LOCK_SQL) < kinds.index("BUILD")
    store = next(k for k, e in enumerate(conn.log) if "INSERT INTO project_site_version" in e[0])
    assert store > kinds.index("BUILD")
    # ...and holds it to the store: the publish's transaction does not end before it.
    assert "END" not in kinds[kinds.index(LOCK_SQL):store]


def test_ci_version_store_takes_the_same_lock(monkeypatch):
    rps = importlib.import_module("routers.project_sites")
    conn = Conn()

    async def _conn():
        return conn
    monkeypatch.setattr(rps, "_conn", _conn)
    monkeypatch.setattr(rps, "ps", ps)
    monkeypatch.setattr(rps.apikey, "ok", lambda *a: True)
    monkeypatch.setattr(ps, "validate", lambda *a: [])
    body = rps.VersionIn(git_commit="abcdef0123", manifest={"project": {"read": "public"}}, fragments={}, sources={},
                         publish=True)
    _run(rps.store_version("p", body, "k"))
    _assert_locked_first(conn.log, "p")


def test_set_site_home_locks_before_it_reads_the_config(monkeypatch):
    mod = _load("set_site_home_lock_t", "set_site_home.py")
    conn = Conn()
    monkeypatch.setattr(mod, "sitebuild", _sitebuild(conn.log))

    async def fetchrow(sql, *args):
        conn.log.append((sql, *args))
        return {"config": json.dumps({"project": {"home": "old"}})}
    conn.fetchrow = fetchrow
    _run(mod.run(conn, "p", "about", True))
    _assert_locked_first(conn.log, "p")


def test_rename_locks_both_slugs_before_it_reads(monkeypatch):
    mod = _load("rename_site_project_lock_t", "rename_site_project.py")
    conn = Conn()
    monkeypatch.setattr(mod, "sitebuild", _sitebuild(conn.log))
    with pytest.raises(SystemExit):           # the fake has no rows for the old slug
        _run(mod.rename(conn, "old", "new", None, False))
    assert conn.log[:2] == [(LOCK_SQL, ps.LOCK_SITE_CONTENT, "new"), (LOCK_SQL, ps.LOCK_SITE_CONTENT, "old")]


@pytest.mark.parametrize("script,argv,patch", [
    ("site_edits.py", ["p", "{edits}"], {"apply_edits": lambda model, spec: [], "edited_questions": lambda spec: []}),
    ("site_menu.py", ["p", "{edits}"], {"set_menu": lambda model, menu: []}),
    ("site_route_page.py", ["p", "s", "T", "r"],
     {"put_route_page": lambda model, *a, **k: {"slug": "s"}}),
])
def test_the_site_tools_lock_before_they_read_the_rows_when_applying(monkeypatch, tmp_path, script, argv, patch):
    mod = _load(script[:-3] + "_lock_t", script)
    conn = Conn()
    sb = _sitebuild(conn.log)
    monkeypatch.setattr(mod, "sitebuild", sb)
    monkeypatch.setattr(mod, "dbcreds", types.SimpleNamespace(settings=lambda cfg: {}))

    async def connect(**kw):
        return conn
    monkeypatch.setattr(mod, "asyncpg", types.SimpleNamespace(connect=connect))

    async def write(*a, **k):
        conn.log.append(("WRITE",))
    sw = types.SimpleNamespace(Refused=type("Refused", (Exception,), {}), write_document=write,
                               write_config=write, write_page_row=write, delete_page_row=write,
                               write_pages=write, **patch)
    monkeypatch.setattr(mod, "sitewrite", sw)
    edits = tmp_path / "edits.json"
    edits.write_text(json.dumps({"why": "test", "menu": []}))
    monkeypatch.setattr(sys, "argv", [script] + [a.replace("{edits}", str(edits)) for a in argv] + ["--apply"])
    assert _run(mod.main()) == 0
    _assert_locked_first(conn.log, "p")
    kinds = [e[0] for e in conn.log]
    assert kinds.index(LOCK_SQL) < kinds.index("LOAD")
