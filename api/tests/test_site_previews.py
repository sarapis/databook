"""Preview links for a project site's drafts (design study 2026-11-21, D4). Fictional data only."""
import asyncio
import hashlib
import importlib.util
import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = open(os.path.join(ROOT, "routers", "project_sites.py"), encoding="utf-8").read()


def _fn(name):
    i = SRC.index(f"async def {name}(")
    return SRC[i:SRC.index("\n@router.", i)]


def _model():
    return {"project": "t", "config": {"project": {"id": "t"}},
            "pages": [{"slug": "deck", "title": "Deck", "route": None, "status": "draft", "position": 0},
                      {"slug": "live-page", "title": "Live", "route": "x.y", "status": "public", "position": 1}],
            "documents": [{"slug": "plan", "status": "draft", "body_md": "Draft text."},
                          {"slug": "notes", "status": "draft", "body_md": "Other draft."},
                          {"slug": "start", "status": "published", "body_md": "About."}],
            "questions": []}


def test_a_preview_copies_the_rows_with_the_chosen_drafts_at_their_intended_status():
    from routers import project_sites as r
    m = _model()
    out = r._preview_draft_model(m, ["plan", "deck"], {"plan": "members", "deck": "public"}, None)
    st = {d["slug"]: d["status"] for d in out["documents"]}
    assert st == {"plan": "members", "notes": "draft", "start": "published"}, "only the chosen drafts"
    assert out["pages"][0]["status"] == "public"
    assert m["documents"][0]["status"] == "draft" and m["pages"][0]["status"] == "draft", "the rows are never touched"
    every = r._preview_draft_model(m, "all", {"notes": "secret"}, {"doc": "start", "body_md": "Unsaved edit."})
    assert {d["slug"]: d["status"] for d in every["documents"]}["notes"] == "published", "an unknown status is published"
    assert next(d for d in every["documents"] if d["slug"] == "start")["body_md"] == "Unsaved edit."
    with pytest.raises(Exception) as e:
        r._preview_draft_model(m, "all", {}, {"doc": "nope", "body_md": "x"})
    assert e.value.status_code == 422


def test_a_preview_never_changes_the_live_version_or_adds_a_publication():
    body = _fn("create_site_preview")
    assert "person = await _editor(request, project)" in body, "only a manager creates one"
    assert "await sitebuild.lock(conn, project)" in body, "under the site lock"
    call = re.search(r"ps\.store_version\((.*?)\)\n", body, re.S).group(1)
    assert call.rstrip().endswith("False"), "stored NOT live: no live pointer, no publication row"
    assert "sitebuild.publish" not in body and "_change(" not in body
    assert "sitebuild.build(conn, project, model=draft)" in body, "built from the copy, not the rows"
    assert ">= SITE_PREVIEWS" in body and "days not in (1, 7, 30)" in body


def test_a_public_audience_preview_is_drawn_as_the_public_and_members_need_membership():
    body = _fn("open_site_preview")
    assert 'members = (row["audience"] == "members" or ps.is_private(manifest)' in body
    assert 'or ps.is_private({"project": ((read_now or {}).get("project") or {})}))' in body, \
        "private NOW also needs a member: a link made while public never outlives a switch to private (finding 3)"
    assert "if count:" in body, "an artifact page inside a preview counts one open, not two"
    assert 'raise HTTPException(401, "signin")' in body and 'ps.project_access(viewer, row["project"])["member"]' in body
    assert "member=members, manager=False" in body, "never a manager's view: no drafts beyond the previewed ones"
    assert 'base=f"/preview/{token}"' in body, "links stay inside the preview"
    assert "await artifact_share._app_key(request)" in body, "the app's key"
    art = _fn("open_site_preview_artifact")
    assert 'await open_site_preview(request, {"token": payload.get("token")}, count=False)' in art, "the same gate first"


PG_DSN = os.environ.get("PROJECT_SITES_TEST_PG_DSN")


@pytest.mark.skipif(not PG_DSN, reason="PROJECT_SITES_TEST_PG_DSN not set (needs a throwaway Postgres)")
def test_an_expired_revoked_or_artifact_preview_is_not_a_site_preview():
    """SITE_PREVIEW_SQL against Postgres 17: only an unrevoked, unexpired link to a stored
    version of the SAME project is a site preview; an artifact's preview link never is."""
    asyncpg = pytest.importorskip("asyncpg")
    from routers import project_sites as r

    async def run():
        c = await asyncpg.connect(PG_DSN)
        try:
            await c.execute("DROP TABLE IF EXISTS preview_link, project_site_version_t CASCADE")
            await c.execute("CREATE TEMP TABLE project_site_version (id bigserial PRIMARY KEY, project text, git_commit text, "
                            "sha256 text, manifest jsonb, fragments jsonb, sources jsonb)")
            await c.execute("CREATE TEMP TABLE preview_link (id bigserial PRIMARY KEY, token_hash char(64), project text, "
                            "site_version_id bigint, artifact_id text, audience text, expires_at timestamptz, revoked_at timestamptz)")
            await c.execute("INSERT INTO project_site_version (project, git_commit, sha256, manifest, fragments, sources) "
                            "VALUES ('t', 'c', 'x', '{}', '{}', '{}'), ('other', 'c', 'y', '{}', '{}', '{}')")
            h = lambda t: hashlib.sha256(t.encode()).hexdigest()   # noqa: E731
            rows = [("live", "t", 1, None, "+ interval '7 days'", None), ("expired", "t", 1, None, "- interval '1 minute'", None),
                    ("revoked", "t", 1, None, "+ interval '7 days'", "now()"), ("wrongsite", "t", 2, None, "+ interval '7 days'", None),
                    ("artifact", None, None, "Ab3dEf6hIj9kLm2n", "+ interval '7 days'", None)]
            for tok, proj, vid, aid, exp, rev in rows:
                await c.execute(f"INSERT INTO preview_link (token_hash, project, site_version_id, artifact_id, audience, expires_at, revoked_at) "
                                f"VALUES ($1, $2, $3, $4, 'public', now() {exp}, {rev or 'NULL'})", h(tok), proj, vid, aid)
            found = {tok: await c.fetchrow(r.SITE_PREVIEW_SQL, h(tok)) is not None for tok, *_ in rows}
            assert found == {"live": True, "expired": False, "revoked": False, "wrongsite": False, "artifact": False}
        finally:
            await c.close()
    asyncio.run(run())



def test_a_sites_preview_queries_never_touch_an_artifacts_preview_link():
    """Finding 2: an artifact's preview link names its project too (C3); a site manager may not
    list, revoke or be capped by someone else's artifact links."""
    for fn, sql in (("create_site_preview", "FROM preview_link WHERE project = $1 AND site_version_id IS NOT NULL"),
                    ("list_site_previews", "WHERE project = $1 AND site_version_id IS NOT NULL"),
                    ("revoke_site_preview", "AND project = $2 AND site_version_id IS NOT NULL")):
        assert sql in _fn(fn), fn
