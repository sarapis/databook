"""Standalone pages (PROJECT-SITES-PLAN decision 49; parity item 6): a project's own
self-contained HTML (a demo, a deck), a page of the site named by the hash of its bytes,
shown in the site frame and served sandboxed by the app (ProjectSite::file)."""
import base64
import hashlib
import importlib.util
import json
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


sc = _load("sitecontent_sp", "api/modules/sitecontent.py")
ps = _load("projectsites_sp", "api/modules/projectsites.py")
sw = _load("sitewrite_sp", "api/modules/sitewrite.py")
sw.sc, sw.ps = sc, ps
ROUTER = open(os.path.join(ROOT, "api/routers/project_sites.py")).read()
HTML = "<!doctype html><html><body><h1>Demo</h1><script>document.title='x'</script></body></html>\n"
SHA = hashlib.sha256(HTML.encode()).hexdigest()
CONFIG = ("project:\n  id: t\n  name: T\n  artifacts:\n    - { slug: demo, title: Demo, file: { sha256: %s, name: demo.html, size: %d } }\n"
          "audiences:\n  public: {name: P}\n  members: {name: M}\nasked_rounds:\n  r1: { label: R, new: true, opened: 2026-10-13 }\n"
          % (SHA, len(HTML)))


def _tree(tmp_path, files):
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return str(tmp_path)


def _site(tmp_path):
    return _tree(tmp_path, {"site.config.yml": CONFIG, "README.md": "---\ntitle: About\n---\n\n# About {#about}\n",
                            "content/questions.lock": json.dumps({"version": 1, "numbers": {}, "retired": {}}, indent=2) + "\n",
                            f"files/{SHA}.html": HTML})


def test_a_file_page_round_trips_through_the_rows_and_the_export(tmp_path):
    m = json.loads(json.dumps(sc.parse_tree(_site(tmp_path / "in")), default=str))
    assert m["pages"][0]["file"] == {"sha256": SHA, "name": "demo.html", "size": len(HTML)}
    assert m["files"] == {SHA: HTML}
    out = sc.export_files(m)
    assert out[f"files/{SHA}.html"] == HTML
    assert f"file: {{sha256: {SHA}" in out["site.config.yml"] or f"sha256: {SHA}" in out["site.config.yml"]
    back = sc.parse_tree(_tree(tmp_path / "out", out))
    assert back["pages"] == m["pages"] and back["files"] == m["files"]


def test_a_file_that_is_missing_or_does_not_hash_to_its_name_is_refused(tmp_path):
    root = _site(tmp_path)
    os.remove(os.path.join(root, f"files/{SHA}.html"))
    with pytest.raises(sc.ContentError, match="not there"):
        sc.parse_tree(root)
    with open(os.path.join(root, f"files/{SHA}.html"), "w") as f:
        f.write(HTML + "tampered")
    with pytest.raises(sc.ContentError, match="does not hash"):
        sc.parse_tree(root)


def test_the_publish_gate_takes_a_route_or_a_file_never_both():
    ok = {"project": {"artifacts": [{"slug": "demo", "title": "Demo", "file": {"sha256": SHA, "name": "d.html", "size": 3}}]}}
    assert ps.artifact_errors(ok, set()) == []
    both = {"project": {"artifacts": [{"slug": "demo", "title": "Demo", "route": "x.y", "file": {"sha256": SHA, "name": "d", "size": 3}}]}}
    assert any("both a route and a file" in e for e in ps.artifact_errors(both, set()))
    bad = {"project": {"artifacts": [{"slug": "demo", "title": "Demo", "file": {"sha256": "nope", "name": "d", "size": 3}}]}}
    assert any("file must be" in e for e in ps.artifact_errors(bad, set()))


def test_check_html_takes_utf8_html_up_to_2_mb():
    assert sc.check_html(HTML.encode()) == SHA
    for bad, msg in ((b"\xff\xfe", "UTF-8"), (b"just text", "HTML document"), (b"<html>" + b"x" * (2 * 1024 * 1024), "at most 2 MB")):
        with pytest.raises(ValueError, match=msg):
            sc.check_html(bad)


def _model(tmp_path):
    return json.loads(json.dumps(sc.parse_tree(_site(tmp_path)), default=str))


def test_a_new_file_page_starts_as_a_draft_and_replacing_keeps_its_place(tmp_path):
    m = _model(tmp_path)
    p = sw.put_file_page(m, "deck", "The deck", "a" * 64, "deck.html", 10)
    assert p["status"] == "draft" and p["route"] is None and p["position"] == 1
    p = sw.put_file_page(m, "demo", "", "b" * 64, "demo2.html", 20)
    assert p["file"] == {"sha256": "b" * 64, "name": "demo2.html", "size": 20} and p["title"] == "Demo" and p["position"] == 0


def test_a_file_page_cannot_take_a_route_pages_or_a_documents_address(tmp_path):
    m = _model(tmp_path)
    m["pages"].append({"slug": "overview", "title": "Overview", "route": "x.overview", "status": "public", "position": 1})
    with pytest.raises(sw.Refused, match="Databook page"):
        sw.put_file_page(m, "overview", "X", "a" * 64, "x.html", 1)
    with pytest.raises(sw.Refused, match="already taken"):
        sw.put_file_page(m, "start", "X", "a" * 64, "x.html", 1)
    with pytest.raises(sw.Refused, match="already taken"):
        sw.put_file_page(m, "questions", "X", "a" * 64, "x.html", 1)


def test_the_file_is_served_only_when_a_page_this_viewer_may_see_names_it():
    h = re.search(r"\nasync def standalone_file\(.*?(?=\n@router)", ROUTER, re.S).group(0)
    assert "ps.for_viewer(project, manifest, {}, member=access[\"member\"], manager=access[\"manager\"])" in h
    assert "(a.get(\"file\") or {}).get(\"sha256\") == sha" in h
    assert 're.fullmatch(r"[0-9a-f]{64}", sha or "")' in h


def test_uploading_is_for_editors_and_checks_the_bytes_first():
    h = re.search(r"\nasync def put_file_page\(.*?(?=\n@router)", ROUTER, re.S).group(0)
    assert "person = await _editor(request, project)" in h
    assert h.index("sitebuild.sc.check_html(data)") < h.index("async def apply")


# ── a Databook page added to a site's menu (site_route_page.py; Opportunities, 2026-10-21) ──

def _menu():
    pages = [{"slug": s, "title": s.title(), "route": f"research.digital-reform.{s}", "status": "public",
              "position": n} for n, s in enumerate(["story", "contracts", "master-agreements", "agencies", "vendors"])]
    return {"pages": pages, "documents": [{"slug": "start"}]}


def test_a_route_page_goes_where_it_is_told_and_moves_the_rest_down():
    m = _menu()
    p = sw.put_route_page(m, "opportunities", "Opportunities", "research.digital-reform.opportunities",
                          after="master-agreements")
    assert p["position"] == 3 and p["status"] == "public" and not p.get("file")
    assert [x["slug"] for x in sorted(m["pages"], key=lambda x: x["position"])] == \
        ["story", "contracts", "master-agreements", "opportunities", "agencies", "vendors"]
    assert sorted(x["position"] for x in m["pages"]) == list(range(6))
    with pytest.raises(sw.Refused):
        sw.put_route_page(m, "opportunities", "Again", "research.digital-reform.other")
    with pytest.raises(sw.Refused):
        sw.put_route_page(m, "opps", "Opps", "research.digital-reform.opportunities")
    with pytest.raises(sw.Refused):
        sw.put_route_page(_menu(), "x", "X", "research.x", after="nowhere")


def test_the_menu_script_is_a_dry_run_unless_apply_and_writes_through_the_sites_own_writer():
    src = open(os.path.join(ROOT, "api/site_route_page.py")).read()
    head, _, tail = src.partition("if not args.apply:")
    main = head.split("async def main")[1]
    assert "write_page_row" not in main and "publish(" not in main and "execute(" not in main
    dry = tail[:tail.index("async with conn.transaction():")]
    assert "sitebuild.build(conn, args.project, model=model)" in dry and "return 0" in dry
    assert "write_page_row" not in dry and "publish(" not in dry
    wet = tail[tail.index("async with conn.transaction():"):]
    assert "sitewrite.write_page_row(" in wet and "sitewrite.write_pages(" in wet and "sitebuild.publish(" in wet
    assert "execute(" not in src, "never a raw SQL edit: only the site's own writer"


def test_a_camel_case_route_name_is_a_route_name():
    """The app names some routes in camelCase (titlesCompare, jobsExams): the writer and
    the validator take them, and still refuse a path or a URL (2026-10-22)."""
    m = _menu()
    p = sw.put_route_page(m, "compare", "Compare titles", "titlesCompare")
    assert p["route"] == "titlesCompare"
    for bad in ("/titles/compare", "https://example.com", "titles compare"):
        with pytest.raises(sw.Refused):
            sw.put_route_page(_menu(), "x", "X", bad)


# ── A site's own document in its menu (projectsites.DOCUMENT_ROUTE; 2026-10-23) ──
# Civil Service Reform's question is answered by its documents (Time to hire,
# Recommendations), which a menu of routes could not list.

def _menu_with_docs():
    m = _menu()
    m["documents"] = [{"slug": "start", "kind": "about"},
                      {"slug": "time-to-hire", "kind": "document"},
                      {"slug": "recommendations", "kind": "document"},
                      {"slug": "get-involved", "kind": "get-involved"},
                      {"slug": "decisions/2026-10-13-a", "kind": "decision"}]
    return m


def test_a_document_goes_in_the_menu_under_its_own_slug_and_several_may():
    m = _menu_with_docs()
    p = sw.put_route_page(m, "time-to-hire", "Time to hire", ps.DOCUMENT_ROUTE, after="story")
    assert (p["slug"], p["route"], p["position"]) == ("time-to-hire", "project-site.document", 1)
    sw.put_route_page(m, "recommendations", "Recommendations", ps.DOCUMENT_ROUTE)   # the route repeats
    with pytest.raises(sw.Refused, match="already taken"):
        sw.put_route_page(m, "time-to-hire", "Again", ps.DOCUMENT_ROUTE)          # but a slug never does
    for slug in ("no-such-doc", "get-involved", "decisions/2026-10-13-a", "start"):
        with pytest.raises(sw.Refused):
            sw.put_route_page(_menu_with_docs(), slug, "X", ps.DOCUMENT_ROUTE)    # only a real document
    # A Databook route still may not borrow a document's address, nor repeat.
    with pytest.raises(sw.Refused, match="already taken"):
        sw.put_route_page(_menu_with_docs(), "time-to-hire", "X", "civil-service.titles")
    with pytest.raises(sw.Refused, match="already in the menu"):
        sw.put_route_page(_menu(), "again", "Again", "research.digital-reform.story")


def test_the_validator_accepts_a_document_page_only_for_a_document():
    docs = {"time-to-hire", "recommendations", "start"}
    ok = {"project": {"artifacts": [
        {"slug": "time-to-hire", "title": "Time to hire", "route": "project-site.document"},
        {"slug": "recommendations", "title": "Recommendations", "route": "project-site.document"},
        {"slug": "titles", "title": "Titles", "route": "civil-service.titles"}]}}
    assert ps.artifact_errors(ok, docs) == []
    bad = {"project": {"artifacts": [{"slug": "nope", "title": "Nope", "route": "project-site.document"},
                                     {"slug": "time-to-hire", "title": "T", "route": "civil-service.titles"}]}}
    errs = ps.artifact_errors(bad, docs)
    assert any("names no document" in e for e in errs)
    assert any("same name as a document" in e for e in errs), "a route page must still not take a document's name"


def _csr_today():
    """Civil Service Reform's pages as published on 2026-10-23 (site.config.yml)."""
    rows = [("titles", "Titles", "civil-service.titles"), ("descriptions", "Title Specs", "civil-service.descriptions"),
            ("low-pay", "Low-paying titles", "civil-service.low-pay"), ("exams-offered", "Exams offered", "civil-service.exams"),
            ("explorer", "Titles explorer", "titles"), ("compare", "Compare titles", "titlesCompare"),
            ("exams", "Exams", "jobsExams"), ("jobs", "Jobs", "jobs")]
    return {"pages": [{"slug": s, "title": t, "route": r, "status": "public", "position": n} for n, (s, t, r) in enumerate(rows)],
            "documents": [{"slug": d, "kind": "document"} for d in ("time-to-hire", "recommendations", "hiring-software", "other-governments")]
            + [{"slug": "start", "kind": "about"}, {"slug": "get-involved", "kind": "get-involved"}]}


def _csr_live_2026_10_26():
    """Civil Service Reform's menu on prod, 2026-10-26 (project_site_page)."""
    rows = [("time-to-hire", "Time to hire", ps.DOCUMENT_ROUTE), ("exams-offered", "Exams and lists", "civil-service.exams"),
            ("titles", "Titles", "civil-service.titles"), ("hiring-software", "Software", ps.DOCUMENT_ROUTE),
            ("recommendations", "Recommendations", ps.DOCUMENT_ROUTE), ("explorer", "Titles explorer", "titles"),
            ("compare", "Compare titles", "titlesCompare"), ("from-my-title", "From my title", "jobsFromTitle"),
            ("exams", "Exam schedule", "jobsExams"), ("jobs", "Jobs", "jobs")]
    m = _csr_today()
    m["pages"] = [{"slug": s, "title": t, "route": r, "status": "public", "position": n} for n, (s, t, r) in enumerate(rows)]
    m["config"] = {"project": {"id": "civil-service-reform", "name": "Civil Service Reform"}}
    return m


def test_the_civil_service_menu_file_sets_the_menu_whole_and_its_topics():
    """Owner, 2026-10-27: the menu as topics, Databook's pages inside the topic they serve."""
    with open(os.path.join(ROOT, "api", "seed", "site_menus", "civil-service-reform.json"), encoding="utf-8") as fh:
        spec = json.load(fh)
    m = _csr_live_2026_10_26()
    m["pages"][1]["status"] = "members"                   # a page already listed keeps its status
    removed = sw.set_menu(m, spec["menu"])
    assert removed == [], "every page the site has stays"
    pages = sorted(m["pages"], key=lambda p: p["position"])
    by = {p["slug"]: p for p in pages}
    assert {"other-governments", "specifications", "low-pay"} <= set(by), "the topic rows list these"
    assert by["exams-offered"]["title"] == "How often exams are offered" and by["exams-offered"]["status"] == "members"
    assert by["hiring-software"]["title"] == "The software a hire passes through"
    assert [p["position"] for p in pages] == list(range(len(pages)))
    arts = [{"slug": p["slug"], "title": p["title"], "route": p["route"]} for p in pages]
    assert ps.artifact_errors({"project": {"artifacts": arts}}, {d["slug"] for d in m["documents"]}) == []
    secs = sw.check_sections(spec["sections"], m)
    assert [s["title"] for s in secs] == ["Hiring time", "Exams", "Titles", "Hiring systems", "Recommendations",
                                          "For City employees"]
    placed = {x for s in secs for x in s["pages"]}
    assert placed >= {p["slug"] for p in pages}, "every menu page sits in a topic, so no 'Use the data' menu is left"
    assert "get-involved" in placed and "get-involved" in sw.SECTION_TOOLS


def test_a_topic_names_only_menu_pages_or_tools():
    m = _csr_live_2026_10_26()
    for bad in ("not a list", [{"slug": "x", "title": "X", "pages": ["nope"]}], [{"title": "No slug", "pages": ["jobs"]}],
                [{"slug": "x", "title": "X", "pages": []}],
                [{"slug": "x", "title": "X", "pages": ["jobs"]}, {"slug": "x", "title": "Y", "pages": ["titles"]}]):
        with pytest.raises(sw.Refused):
            sw.check_sections(bad, m)
    # The tools a topic may name are the app's (ProjectSite::TOOLS keys).
    php = open(os.path.join(ROOT, "app", "app", "Http", "Controllers", "ProjectSite.php"), encoding="utf-8").read()
    block = php[php.index("public const TOOLS = ["):]
    block = block[:block.index("];")]
    assert tuple(re.findall(r"'([a-z-]+)'\s*=>", block)) == sw.SECTION_TOOLS
    src = open(os.path.join(ROOT, "api", "site_menu.py"), encoding="utf-8").read()
    t = src.index("async with conn.transaction():")
    assert src.index("write_config(", t) > t, "the topics are written in the menu's own transaction"


def test_a_menu_is_refused_whole_and_changes_nothing():
    for bad in ([], [{"slug": "nope", "title": "Nope", "route": ps.DOCUMENT_ROUTE}],
                [{"slug": "a", "title": "A", "route": "titles"}, {"slug": "b", "title": "B", "route": "titles"}],
                [{"title": "No slug", "route": "titles"}], [{"slug": "orphan", "title": "Orphan"}]):
        m = _csr_today()
        was = [dict(p) for p in m["pages"]]
        with pytest.raises(sw.Refused):
            sw.set_menu(m, bad)
        assert m["pages"] == was, f"a refused menu changed the pages: {bad}"
    src = open(os.path.join(ROOT, "api", "site_menu.py"), encoding="utf-8").read()
    assert "async with conn.transaction():" in src and "if not args.apply:" in src, "one transaction, dry run by default"
    assert src.index("sitebuild.build(") < src.index("async with conn.transaction():")
