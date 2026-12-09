"""Review before publishing (design study 2026-11-21, D5; owner decision 4): a site that
publishes manually stores every save, built and checked, without making it live, until a
manager publishes. Fictional data only."""
import asyncio
import importlib.util
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


sc = _load("sitecontent_rm", "api/modules/sitecontent.py")
ps = _load("projectsites_rm", "api/modules/projectsites.py")
sw = _load("sitewrite_rm", "api/modules/sitewrite.py")
sw.sc, sw.ps = sc, ps
SRC = open(os.path.join(ROOT, "api/routers/project_sites.py"), encoding="utf-8").read()


def _fn(name):
    i = SRC.index(f"async def {name}(")
    j = SRC.find("\n@router.", i)
    return SRC[i:j if j > 0 else len(SRC)]


def _model(**proj):
    return {"config": {"project": {"id": "t", "name": "T", **proj}}, "pages": [], "documents": [], "questions": []}


def test_a_site_publishes_on_save_unless_it_chose_review():
    assert sw.publishes_on_save(_model()) is True, "the default: every site that never chose"
    assert sw.publishes_on_save(_model(publishing="manual")) is False
    assert sw.publishes_on_save(_model(publishing="anything-else")) is True
    assert sw.publishes_on_save({"config": {}}) is True and sw.publishes_on_save({}) is True


def test_the_setting_writes_manual_only_and_refuses_anything_else():
    m = _model()
    assert sw.apply_settings(m, {"publishing": "manual"}) == {"publishing": "manual"}
    assert m["config"]["project"]["publishing"] == "manual"
    assert sw.apply_settings(m, {"publishing": "on-save"}) == {"publishing": "on-save"}
    assert "publishing" not in m["config"]["project"], "the default writes nothing: a site's digest is unchanged"
    with pytest.raises(sw.Refused):
        sw.apply_settings(m, {"publishing": "weekly"})


def test_every_save_builds_and_checks_but_goes_live_only_on_save_mode():
    change = _fn("_change")
    assert change.index("before = copy.deepcopy(model)") < change.index("result = await apply(model, conn)") \
        < change.index("live = ps.publishes_on_save(model) or hides") < change.index("sitebuild.publish(conn, project, live=live)"), \
        "decided from the rows AFTER the change, and a change that hides content goes live at once"
    figures = SRC[SRC.index("await sitefigures.save(conn, project, export, person.actor)"):]
    assert "published = await sitebuild.publish(conn, project)" in figures[:600], "the figures save follows the setting (publish's default)"
    assert "sitebuild.publish(conn, project, live=True)" in _fn("rebuild"), "the admin's rebuild is an explicit publish"
    pub = _fn("publish_site")
    assert "await _editor(request, project)" in pub and "sitebuild.publish(conn, project, live=True)" in pub
    assert "await sitebuild.lock(conn, project)" in pub
    settings = _fn("put_settings")
    assert "_project_admin(request, project)" in settings, "only a Project admin changes how the site publishes"


PG_DSN = os.environ.get("PROJECT_SITES_TEST_PG_DSN")


@pytest.mark.skipif(not PG_DSN, reason="PROJECT_SITES_TEST_PG_DSN not set (needs a throwaway Postgres)")
def test_what_is_waiting_is_the_newest_build_against_the_live_one():
    asyncpg = pytest.importorskip("asyncpg")
    from routers import project_sites as r

    async def run():
        c = await asyncpg.connect(PG_DSN)
        try:
            await c.execute("CREATE TEMP TABLE project_site_version (id bigserial PRIMARY KEY, project text, git_commit text, sha256 text, "
                            "built_at timestamptz)")
            await c.execute("CREATE TEMP TABLE project_site_live (project text, version_id bigint, published_at timestamptz)")
            await c.execute("CREATE TEMP TABLE project_site_revision (id bigserial, project text, kind text, key text, "
                            "at timestamptz, by text)")
            await c.execute("INSERT INTO project_site_version (project, git_commit, sha256) VALUES "
                            "('t', 'database@1', 'aaa'), ('t', 'database@2', 'bbb'), ('t', 'database@2 preview', 'ccc')")
            await c.execute("INSERT INTO project_site_live VALUES ('t', 1, now() - interval '1 hour')")
            await c.execute("INSERT INTO project_site_revision (project, kind, key, at, by) VALUES "
                            "('t', 'document', 'plan', now() - interval '2 hours', 'Pat'), "
                            "('t', 'document', 'plan', now() - interval '10 minutes', 'Pat'), ('t', 'page', 'vendors', now(), 'Sam')")
            out = await r._unpublished(c, "t")
            assert out["pending"] is True and out["changes"] == 2, out
            # Review 2026-11-22 U11: what is waiting, one line per page, newest first, and the build to preview.
            assert [(e["kind"], e["key"], e["by"]) for e in out["edits"]] == [("page", "vendors", "Sam"), ("document", "plan", "Pat")]
            assert out["version_id"] == 2
            await c.execute("UPDATE project_site_live SET version_id = 2, published_at = now() + interval '1 second'")
            out = await r._unpublished(c, "t")
            assert out["pending"] is False and out["changes"] == 0, "a preview's build is never 'waiting'"
            # Going back to earlier content reuses the older row (live = 1) while a newer row (2)
            # exists: nothing is waiting (live check 2026-11-23).
            await c.execute("UPDATE project_site_live SET version_id = 1, published_at = now() + interval '2 seconds'")
            out = await r._unpublished(c, "t")
            assert out["pending"] is False, "a reused older version is not 'waiting changes'"
            # Re-review 2026-11-23 U3: an edit, then its undo, rebuilds the OLDER row; the preview of what
            # is waiting is that row (built last), never the newer row of the undone edit.
            await c.execute("UPDATE project_site_version SET built_at = now() - interval '5 minutes' WHERE id = 2")
            await c.execute("UPDATE project_site_version SET built_at = now() WHERE id = 1")
            await c.execute("INSERT INTO project_site_revision (project, kind, key, at, by) VALUES ('t', 'document', 'plan', now() + interval '3 seconds', 'Pat')")
            assert (await r._unpublished(c, "t"))["version_id"] == 1
        finally:
            await c.close()
    asyncio.run(run())


def _rows(read="public", docs=(), pages=(), qs=()):
    return {"config": {"project": {"read": read}}, "documents": [dict(d) for d in docs],
            "pages": [dict(p) for p in pages], "questions": [dict(q) for q in qs]}


def test_a_change_that_hides_content_is_told_apart_from_one_that_does_not():
    """Finding 1 (review 2026-11-23): hiding must never wait for a Publish."""
    d = {"slug": "plan", "status": "published"}
    p = {"slug": "deck", "status": "public"}
    q = {"slug": "q1", "status": "open", "audience": "public"}
    base = _rows(docs=[d], pages=[p], qs=[q])
    hides = [
        _rows(read="private", docs=[d], pages=[p], qs=[q]),                                   # made private
        _rows(docs=[{**d, "status": "members"}], pages=[p], qs=[q]),                          # published -> members
        _rows(docs=[{**d, "status": "draft"}], pages=[p], qs=[q]),
        _rows(docs=[], pages=[p], qs=[q]),                                                    # removed
        _rows(docs=[d], pages=[{**p, "status": "members"}], qs=[q]),
        _rows(docs=[d], pages=[], qs=[q]),
        _rows(docs=[d], pages=[p], qs=[{**q, "audience": "members"}]),
        _rows(docs=[d], pages=[p], qs=[{**q, "status": "hidden"}]),
        _rows(docs=[d], pages=[p], qs=[{**q, "status": "retired"}]),
    ]
    for after in hides:
        assert ps.narrows(base, after), after
    keeps = [
        _rows(docs=[{**d, "status": "archived"}], pages=[p], qs=[q]),                         # archived still opens
        _rows(docs=[d, {"slug": "new", "status": "draft"}], pages=[p], qs=[q]),               # added
        _rows(docs=[d], pages=[p], qs=[{**q, "status": "resolved"}]),
        base,
    ]
    for after in keeps:
        assert not ps.narrows(base, after), after
    assert not ps.narrows(_rows(read="private"), _rows(read="public")), "opening up waits for Publish"
    assert not ps.narrows(_rows(docs=[{"slug": "x", "status": "draft"}]), _rows(docs=[{"slug": "x", "status": "published"}]))


@pytest.mark.skipif(not PG_DSN, reason="PROJECT_SITES_TEST_PG_DSN not set (needs a throwaway Postgres)")
def test_a_publish_nobody_decided_follows_the_sites_setting():
    """Finding 5: the owner's scripts and the figures save call publish() without deciding; on a
    reviewing site that stores the build, never makes it live. An explicit True still does."""
    asyncpg = pytest.importorskip("asyncpg")
    sb = _load("sitebuild_rm", "api/modules/sitebuild.py")
    sb.ps, sb.sc = ps, sc

    async def fake_build(conn, project, url=None, model=None):
        return {"manifest": {"docs": [], "n": fake_build.n}, "fragments": {}, "sources": {}, "sha256": "x"}
    fake_build.n = 0

    async def label(conn, project):
        return "database@test"
    sb.build, sb.label = fake_build, label

    async def run():
        c = await asyncpg.connect(PG_DSN)
        try:
            await c.execute("DROP TABLE IF EXISTS project_site_publication, project_site_live, project_site_version CASCADE")
            await c.execute(ps.DDL)
            await c.execute("CREATE TEMP TABLE project_site_content (project text PRIMARY KEY, config json)")
            await c.execute("""INSERT INTO project_site_content VALUES ('t', '{"project": {"publishing": "manual"}}')""")
            fake_build.n = 1
            r = await sb.publish(c, "t")
            assert r["published"] is False and await c.fetchval("SELECT count(*) FROM project_site_live") == 0
            fake_build.n = 2
            r = await sb.publish(c, "t", live=True)
            assert r["published"] is True and await c.fetchval("SELECT count(*) FROM project_site_live") == 1
            await c.execute("""UPDATE project_site_content SET config = '{"project": {}}'""")
            fake_build.n = 3
            assert (await sb.publish(c, "t"))["published"] is True, "a site that never chose: live at once"
        finally:
            await c.execute("DROP TABLE IF EXISTS project_site_publication, project_site_live, project_site_version CASCADE")
            await c.close()
    asyncio.run(run())
