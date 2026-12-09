"""A saved chat artifact as a page on a project site (design study 2026-11-21, D2): the site
keeps its own COPY of one version, by the hash of its canonical JSON. Fictional data only."""
import hashlib
import importlib.util
import json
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


sc = _load("sitecontent_ap", "api/modules/sitecontent.py")
ps = _load("projectsites_ap", "api/modules/projectsites.py")
sw = _load("sitewrite_ap", "api/modules/sitewrite.py")
sw.sc, sw.ps = sc, ps
ROUTER = open(os.path.join(ROOT, "api/routers/project_sites.py")).read()

BODY = {"kind": "table", "title": "Sample: paid by vendor", "byline": "A Databook reader", "version": 3,
        "version_date": "2026-11-21T15:00:00+00:00", "caption": None, "filtered": False, "rows_saved": 1,
        "rows_matching": 1, "as_of": None,
        "table": {"kind": "table", "id": "sp1", "title": "Sample", "columns": [{"key": "v", "label": "Vendor", "format": "text"}],
                  "rows": [{"v": "Sample Carting"}]}}
TEXT = sc.artifact_text(BODY)
SHA = sc.artifact_sha(TEXT)
META = {"sha256": SHA, "kind": "table", "artifact_id": "Ab3dEf6hIj9kLm2n", "version": 3, "restricted": False}


def _config(meta=META, status=None, read=None):
    entry = {"slug": "sample-table", "title": "Sample table", "artifact": meta, **({"status": status} if status else {})}
    proj = {"id": "t", "name": "T", "artifacts": [entry], **({"read": read} if read else {})}
    import yaml
    return yaml.safe_dump({"project": proj, "audiences": {"public": {"name": "P"}, "members": {"name": "M"}},
                           "asked_rounds": {"r1": {"label": "R", "new": True, "opened": "2026-10-13"}}}, sort_keys=False)


def _tree(tmp_path, files):
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return str(tmp_path)


def _site(tmp_path, **kw):
    return _tree(tmp_path, {"site.config.yml": _config(**kw), "README.md": "---\ntitle: About\n---\n\n# About {#about}\n",
                            "content/questions.lock": json.dumps({"version": 1, "numbers": {}, "retired": {}}, indent=2) + "\n",
                            f"artifacts/{SHA}.json": TEXT})


def test_the_body_is_one_canonical_text_hashed_as_written():
    assert TEXT == json.dumps(BODY, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert SHA == hashlib.sha256(TEXT.encode()).hexdigest()
    assert sc.artifact_text(json.loads(TEXT)) == TEXT, "reading it back and writing it again is the same text"


def test_the_nightly_export_round_trips_an_artifact_page(tmp_path):
    m = json.loads(json.dumps(sc.parse_tree(_site(tmp_path / "in")), default=str))
    assert m["pages"][0]["artifact"] == META and m["artifact_bodies"] == {SHA: TEXT}
    out = sc.export_files(m)
    assert out[f"artifacts/{SHA}.json"] == TEXT
    back = sc.parse_tree(_tree(tmp_path / "out", out))
    assert back["pages"] == m["pages"] and back["artifact_bodies"] == m["artifact_bodies"]
    assert sc.export_files(json.loads(json.dumps(back, default=str))) == out


def test_a_body_that_is_missing_or_does_not_hash_to_its_name_is_refused(tmp_path):
    root = _site(tmp_path)
    os.remove(os.path.join(root, f"artifacts/{SHA}.json"))
    with pytest.raises(sc.ContentError, match="not there"):
        sc.parse_tree(root)
    with open(os.path.join(root, f"artifacts/{SHA}.json"), "w") as f:
        f.write(TEXT.replace("Sample Carting", "Sample Salt"))
    with pytest.raises(sc.ContentError, match="does not hash"):
        sc.parse_tree(root)


def test_a_page_is_a_route_a_file_or_an_artifact_never_two():
    def errs(entry):
        return ps.artifact_errors({"project": {"artifacts": [{"slug": "p", "title": "P", **entry}]}}, set())
    assert errs({"artifact": META}) == []
    assert any("more than one" in e for e in errs({"artifact": META, "route": "x.y"}))
    assert any("more than one" in e for e in errs({"artifact": META, "file": {"sha256": SHA, "name": "d", "size": 3}}))
    for bad in ({**META, "sha256": "nope"}, {**META, "kind": "deck"}, {**META, "restricted": "no"}, "x"):
        assert any("artifact must be" in e for e in errs({"artifact": bad})), bad


def test_a_restricted_artifact_page_cannot_be_public_on_a_public_site():
    """A build error, not only a form check: no status change can slip past it."""
    def errs(status=None, read=None):
        proj = {"artifacts": [{"slug": "p", "title": "P", "artifact": {**META, "restricted": True},
                               **({"status": status} if status else {})}], **({"read": read} if read else {})}
        return ps.artifact_errors({"project": proj}, set())
    for status in (None, "public", "archived"):
        assert any("members-only material" in e for e in errs(status)), status
    for status in ("members", "draft"):
        assert errs(status) == [], status
    for status in (None, "public", "archived", "members"):
        assert errs(status, read="members") == [], f"a private site's every page is members' already: {status}"
    assert ps.artifact_errors({"project": {"artifacts": [{"slug": "p", "title": "P", "artifact": META}]}}, set()) == []


def test_a_new_artifact_page_starts_as_a_draft_and_keeps_to_its_allowed_statuses(tmp_path):
    m = sc.parse_tree(_site(tmp_path))
    m["pages"] = []
    p = sw.put_artifact_page(m, "added", "Added table", META)
    assert p["status"] == "draft" and p["artifact"] == META and p["route"] is None
    assert sw.put_artifact_page(m, "public-one", "Public", META, "public")["status"] == "public"
    r = {**META, "restricted": True}
    assert sw.put_artifact_page(m, "restricted", "R", r)["status"] == "draft"
    with pytest.raises(sw.Refused, match="members-only or a draft"):
        sw.put_artifact_page(m, "restricted", "R", r, "public")
    assert sw.put_artifact_page(m, "restricted-private", "R", r, "public", private_site=True)["status"] == "public"
    # pointing an existing page at a newer copy keeps its place (D3)
    pos = next(x for x in m["pages"] if x["slug"] == "added")["position"]
    newer = {**META, "sha256": "b" * 64, "version": 4}
    p = sw.put_artifact_page(m, "added", "", newer)
    assert p["artifact"]["version"] == 4 and p["position"] == pos and p["title"] == "Added table"


def test_an_artifact_page_cannot_take_a_route_or_file_pages_or_a_documents_address(tmp_path):
    m = sc.parse_tree(_site(tmp_path))
    m["pages"] = [{"slug": "demo", "title": "D", "route": None, "file": {"sha256": "c" * 64, "name": "d", "size": 1},
                   "status": "public", "position": 0},
                  {"slug": "hire", "title": "H", "route": "titlesCompare", "status": "public", "position": 1}]
    for slug in ("demo", "hire"):
        with pytest.raises(sw.Refused, match="not an artifact page"):
            sw.put_artifact_page(m, slug, "X", META)
    with pytest.raises(sw.Refused, match="already taken"):
        sw.put_artifact_page(m, "questions", "X", META)
    with pytest.raises(sw.Refused, match="lowercase"):
        sw.put_artifact_page(m, "Bad Slug", "X", META)


def test_only_a_manager_adds_and_only_their_own_artifact_never_another_projects():
    body = ROUTER[ROUTER.index("async def put_artifact_page("):ROUTER.index("@router.get(\"/{project}/artifacts/{sha}\"")]
    assert "person = await _editor(request, project)" in body, "managers only"
    assert "await art.readable(person, row)" in body, "their own artifact only (someone else's reads as missing)"
    assert "restricted_to is not None and restricted_to != project" in body, "another project's material is refused"
    assert "members=restricted" in body, "a members' copy may name the project's own sources"
    assert "return await _change(project, apply)" in body, "a normal site save: lock, revision, build, publish"


def test_the_artifact_body_is_served_only_when_a_page_this_viewer_may_see_names_it():
    body = ROUTER[ROUTER.index("async def artifact_page_body("):ROUTER.index("@router.get(\"/{project}/files/{sha}\"")]
    assert "access = await _access(request, project)" in body
    assert "ps.for_viewer(project, manifest, {}, member=access[\"member\"], manager=access[\"manager\"])" in body
    assert "(a.get(\"artifact\") or {}).get(\"sha256\") == sha" in body and "_live(project" in body


def test_the_export_carries_the_artifact_bodies():
    export = ROUTER[ROUTER.index("async def export_all("):]
    assert 'model["artifact_bodies"] = await sitebuild.sc.load_artifacts(conn, r["project"])' in export[:1500]


def test_a_site_with_no_artifact_page_compiles_to_the_bytes_it_always_did(tmp_path):
    """config_text adds nothing for route and file pages: existing digests are unchanged."""
    m = sc.parse_tree(_site(tmp_path))
    m["pages"] = [{"slug": "hire", "title": "H", "route": "titlesCompare", "status": "public", "position": 0}]
    assert "artifact:" not in sc.config_text(m).replace("artifacts:", "")


PG_DSN = os.environ.get("PROJECT_SITES_TEST_PG_DSN")


@pytest.mark.skipif(not PG_DSN, reason="PROJECT_SITES_TEST_PG_DSN not set (needs a throwaway Postgres)")
def test_an_artifact_page_is_saved_loaded_and_exported_by_real_sql(tmp_path):
    """The column, the table and every query that touches them, against Postgres 17."""
    import asyncio
    asyncpg = pytest.importorskip("asyncpg")
    tables = ("project_site_revision, project_site_artifact, project_site_file, project_site_question, "
              "project_site_document, project_site_page, project_site_addressee_person, project_site_content")

    async def run():
        c = await asyncpg.connect(PG_DSN)
        try:
            await c.execute(f"DROP TABLE IF EXISTS {tables} CASCADE")
            await sc.ensure_tables(c)
            await sc.ensure_tables(c)                  # every process start runs it
            m = json.loads(json.dumps(sc.parse_tree(_site(tmp_path)), default=str))
            await sc.save(c, m, "test", "import")
            back = await sc.load(c, "t")
            assert back["pages"][0]["artifact"] == META
            assert await sc.load_artifacts(c, "t") == {SHA: TEXT}
            assert await sc.artifact_body(c, "t", SHA) == TEXT
            row = await c.fetchrow("SELECT kind, restricted, artifact_id, version_n FROM project_site_artifact")
            assert dict(row) == {"kind": "table", "restricted": False, "artifact_id": META["artifact_id"], "version_n": 3}
            # a page written by the Workspace's writer keeps its artifact
            p = sw.put_artifact_page(back, "second", "Second", {**META, "version": 4})
            await sw.write_page_row(c, "t", p, "test", "artifact")
            again = await sc.load(c, "t")
            assert next(x for x in again["pages"] if x["slug"] == "second")["artifact"]["version"] == 4
            # the export reads back identical
            again["files"], again["artifact_bodies"] = {}, await sc.load_artifacts(c, "t")
            out = sc.export_files(json.loads(json.dumps(again, default=str)))
            assert out[f"artifacts/{SHA}.json"] == TEXT
        finally:
            await c.execute(f"DROP TABLE IF EXISTS {tables} CASCADE")
            await c.close()
    asyncio.run(run())


@pytest.mark.skipif(not PG_DSN, reason="PROJECT_SITES_TEST_PG_DSN not set (needs a throwaway Postgres)")
def test_the_open_mcps_role_cannot_read_any_site_table():
    """Review 2026-11-22 S9: prod's default privileges grant every new table to databook_mcp,
    and the site tables (members-only documents, versions, artifact pages) were never taken back."""
    import asyncio
    import asyncpg

    async def run():
        c = await asyncpg.connect(PG_DSN)
        tables = ", ".join(sc.PRIVATE_TABLES[:11])
        try:
            await c.execute("DO $$ BEGIN CREATE ROLE databook_mcp; EXCEPTION WHEN duplicate_object THEN NULL; END $$")
            await c.execute(ps.DDL)
            await sc.ensure_tables(c)
            await c.execute("GRANT SELECT ON project_site_document, project_site_version, project_site_artifact "
                            "TO databook_mcp")                       # as the default privileges would
            await sc.ensure_tables(c)
            present = [t for t in sc.PRIVATE_TABLES if await c.fetchval("SELECT to_regclass($1)", t) is not None]
            assert len(present) >= 11, present          # this module's own and the versions; others come with theirs
            for t in present:
                assert not await c.fetchval("SELECT has_table_privilege('databook_mcp', $1, 'SELECT')", t), t
        finally:
            await c.execute(f"DROP TABLE IF EXISTS {tables} CASCADE")    # the role stays: other tests' tables use it
            await c.close()
    asyncio.run(run())


def test_deleting_the_creators_artifact_leaves_the_site_page():
    """The site keeps its own copy: no foreign key ties it to the creator's artifact, so a
    deleted artifact, a member who left or a closed account never breaks a project's page."""
    ddl = sc.DDL[sc.DDL.index("CREATE TABLE IF NOT EXISTS project_site_artifact"):]
    ddl = ddl[:ddl.index(");")]
    assert "REFERENCES project_site_content" in ddl and "ask_artifact" not in ddl
    src = open(os.path.join(ROOT, "api/routers/ask_artifacts.py")).read()
    assert "project_site_artifact" not in src and "project_site_page" not in src, "deleting an artifact touches no site"



def test_readers_never_learn_whose_artifact_a_page_copies():
    """Finding 8: only the site's managers see the artifact id (Update page, Make a copy)."""
    m = {"project": {"id": "t", "artifacts": [{"slug": "p", "title": "P", "artifact": META}]}, "docs": [], "questions": []}
    for member in (False, True):
        a = ps.for_viewer("t", m, {}, member=member, manager=False)["manifest"]["project"]["artifacts"][0]["artifact"]
        assert "artifact_id" not in a and a["sha256"] == SHA
    assert ps.for_viewer("t", m, {}, member=True, manager=True)["manifest"]["project"]["artifacts"][0]["artifact"]["artifact_id"] \
        == META["artifact_id"]
    assert m["project"]["artifacts"][0]["artifact"]["artifact_id"] == META["artifact_id"], "the stored manifest is never changed"
    bare = {"project": {"id": "t"}, "docs": [], "questions": []}
    assert "artifacts" not in ps.for_viewer("t", bare, {}, member=False)["manifest"]["project"]


# ── E1: an artifact inside a document ─────────────────────────────────────────

def _site_with_inline(status=None):
    entry = {"slug": "vendors", "title": "Vendors", "artifact": META, **({"status": status} if status else {})}
    m = {"project": {"id": "t", "artifacts": [entry]}, "docs": [{"slug": "plan", "title": "Plan"}], "questions": []}
    return m, {"plan": "<p>Before.</p>\n<p>{{artifact:vendors}}</p>\n<p>After.</p>\n"}


def test_an_inline_artifact_survives_the_sanitizer_and_shows_where_its_page_would():
    m, frags = _site_with_inline()
    out = ps.for_viewer("t", m, frags, member=False)["fragments"]["plan"]
    assert "<p>{{artifact:vendors}}</p>" in out, "the compiler's paragraph comes through as written"
    m, frags = _site_with_inline("members")
    assert "{{artifact:" not in ps.for_viewer("t", m, frags, member=False)["fragments"]["plan"], "members-only: not for the public"
    assert "{{artifact:vendors}}" in ps.for_viewer("t", m, frags, member=True)["fragments"]["plan"]
    m, frags = _site_with_inline("draft")
    assert "{{artifact:" not in ps.for_viewer("t", m, frags, member=True)["fragments"]["plan"], "a draft: managers only"
    assert "{{artifact:vendors}}" in ps.for_viewer("t", m, frags, member=True, manager=True)["fragments"]["plan"]
    assert "Before." in ps.for_viewer("t", m, frags, member=False)["fragments"]["plan"], "the rest of the document stays"


def test_a_document_may_place_only_an_artifact_page():
    m, frags = _site_with_inline()
    assert ps.inline_artifact_errors(m, frags) == []
    for bad in ("typo", "hire"):
        m2 = {**m, "project": {**m["project"], "artifacts": m["project"]["artifacts"] + [
            {"slug": "hire", "title": "H", "route": "titlesCompare"}]}}
        errs = ps.inline_artifact_errors(m2, {"plan": f"<p>{{{{artifact:{bad}}}}}</p>"})
        assert errs and "not one of the site's artifact pages" in errs[0], bad
    src = open(os.path.join(ROOT, "api/modules/projectsites.py")).read()
    assert "errors += inline_artifact_errors(manifest, fragments" in src, "checked at every build"


def test_the_inline_artifact_pattern_is_the_same_in_the_api_and_the_app():
    """Re-review 2026-11-23 Q3: `{{artifact:slug}}` is matched twice, by the api (which hides what a
    viewer may not open, and checks at build) and by the app (which draws it). A change on one side
    alone leaves raw braces on the other."""
    import re as _re
    php = open(os.path.join(ROOT, "app/app/Http/Controllers/ProjectSite.php"), encoding="utf-8").read()
    m = _re.search(r"const ARTIFACT_INLINE = '#(.*)#';", php)
    assert m, "ProjectSite::ARTIFACT_INLINE not found"
    assert m.group(1) == ps.ARTIFACT_INLINE.pattern, (m.group(1), ps.ARTIFACT_INLINE.pattern)


def test_every_site_table_is_taken_from_the_mcp():
    """Re-review 2026-11-23 S2: the list of private site tables is checked against every
    `CREATE TABLE` of the site family in api/, so a new table cannot be left readable by the open
    MCP's role (prod's default privileges grant it every new table)."""
    import re as _re
    found = set()
    for base in ("api/modules", "api/routers", "api"):
        d = os.path.join(ROOT, base)
        for f in os.listdir(d):
            if f.endswith(".py"):
                text = open(os.path.join(d, f), encoding="utf-8").read()
                found |= set(_re.findall(r"CREATE TABLE IF NOT EXISTS ((?:project_site|site_connector)_[a-z_]+)", text))
    assert len(found) >= 27, found
    missing = sorted(found - set(sc.PRIVATE_TABLES))
    assert not missing, f"site tables the open MCP's role could still read: {missing}"
