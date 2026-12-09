"""An artifact as others see it (design study 2026-11-21, phase C; routers/artifact_share.py).
Fictional data only."""
import datetime
import importlib.util
import json
import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _real(name):
    spec = importlib.util.spec_from_file_location(f"{name}_share_real", os.path.join(ROOT, "modules", f"{name}.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def share():
    """The router with its real artifact modules (conftest replaces `modules` with a mock)."""
    from routers import artifact_share, ask_artifacts
    swaps = [(ask_artifacts, "aa", _real("askartifacts")), (ask_artifacts, "arttable", _real("arttable")),
             (ask_artifacts, "artview", _real("artview"))]
    orig = [getattr(m, n) for m, n, _ in swaps]
    for m, n, f in swaps:
        setattr(m, n, f)
    yield artifact_share
    for (m, n, _), f in zip(swaps, orig):
        setattr(m, n, f)


WHEN = datetime.datetime(2026, 11, 21, 15, 0, tzinfo=datetime.timezone.utc)
TABLE = {"kind": "table", "tool": "get_spending", "id": "sp1", "title": "Sample: paid by vendor",
         "columns": [{"key": "vendor", "label": "Vendor", "format": "text"}, {"key": "agency", "label": "Agency", "format": "text"},
                     {"key": "paid", "label": "Paid", "format": "money"}],
         "rows": [{"vendor": "Sample Carting", "agency": "Dept A", "paid": 100, "paid__text": "$100"},
                  {"vendor": "Sample Salt", "agency": "Dept B", "paid": 300, "paid__text": "$300"}],
         "tiles": [], "total_rows": 2, "source_url": "https://databook.nyc/sample", "note": ""}


def _row(kind="table", **over):
    return {"id": "Ab3dEf6hIj9kLm2n", "kind": kind, "title": "Sample <b>title</b>", "owner_person_id": 7,
            "head_version": 3, "restricted_to": None, "origin_conversation": "secret-chat", "thread_id": "secret-thread", **over}


def _version(content, n=3):
    return {"n": n, "content": json.dumps(content), "created_at": WHEN, "evidence": json.dumps(["secret evidence"])}


def test_a_table_page_carries_its_view_and_nothing_of_the_owners(share):
    content = {"data": TABLE, "view": {"filters": [{"key": "agency", "op": "eq", "value": "Dept B"}], "caption": "Sample only"},
               "call": {"tool": "get_spending", "args": {"agency": "secret-arg"}}, "as_of": "2026-11-20T12:00:00+00:00"}
    page = share.public_page(_row(), _version(content), "A Databook reader")
    assert set(page) == {"kind", "title", "byline", "version", "version_date", "table", "caption", "rows_saved",
                         "rows_matching", "filtered", "as_of", "words_edited"}
    assert page["filtered"] and page["rows_saved"] == 2 and page["rows_matching"] == 1
    assert [r["vendor"] for r in page["table"]["rows"]] == ["Sample Salt"] and page["caption"] == "Sample only"
    assert page["words_edited"] is True, "C1: a caption is marked as words written in Ask Databook"
    text = json.dumps(page)
    for secret in ("secret-arg", "secret-chat", "secret-thread", "secret evidence", "owner_person_id"):
        assert secret not in text, secret


def test_a_document_page_never_carries_its_removed_sentences_evidence_or_project_sources(share):
    content = {"body_md": "Paid $100.[^1] From the project.[^2] Invented.[^7]", "human_edited": True,
               "removed": [{"sentence": "Paid $999 to someone.", "figures": ["$999"]}],
               "sources": [{"n": 1, "kind": "city", "title": "Sample page", "link": "https://databook.nyc/x"},
                           {"n": 2, "kind": "document", "title": "Members-only note", "link": "https://databook.nyc/sites/p/doc"},
                           {"n": 3, "kind": "web", "title": "A page", "link": "http://insecure.example"}],
               "tables": [{"data": TABLE, "view": {}, "as_of": "2026-11-20T12:00:00+00:00"}]}
    page = share.public_page(_row("doc"), _version(content), "Sample Person")
    assert set(page) == {"kind", "title", "byline", "version", "version_date", "body_md", "tables", "sources", "human_edited"}
    assert page["body_md"] == "Paid $100.[^1] From the project. Invented."
    assert page["sources"] == [{"n": 1, "title": "Sample page", "link": "https://databook.nyc/x"},
                               {"n": 3, "title": "A page", "link": None}]
    assert page["human_edited"] is True and len(page["tables"]) == 1
    text = json.dumps(page)
    for secret in ("$999", "Members-only", "secret evidence", "removed"):
        assert secret not in text, secret


def test_a_version_that_cannot_be_drawn_is_none(share):
    assert share.public_page(_row(), _version({"data": "nope"}), "x") is None
    assert share.public_page(_row("doc"), _version({"tables": []}), "x") is None


def test_public_page_reads_only_the_row_and_the_version_it_is_given():
    """The shared page (C2) and preview links (C3) call public_page on ONE pinned version:
    it may not query anything itself."""
    src = open(os.path.join(ROOT, "routers", "artifact_share.py"), encoding="utf-8").read()
    body = src[src.index("def public_page("):src.index("\n@router.", src.index("def public_page("))]
    assert "conn." not in body and "fetch" not in body and "await" not in body


def test_every_route_answers_through_the_private_no_store_helpers():
    src = open(os.path.join(ROOT, "routers", "artifact_share.py"), encoding="utf-8").read()
    for chunk in src.split("@router.")[1:]:
        name = re.search(r"async def (\w+)", chunk).group(1)
        assert "art._ok(" in chunk, f"{name}: answers through _ok (no-store)"
    assert "raise HTTPException" not in src, "errors go through art._fail (no-store)"


# ── share (C2) ────────────────────────────────────────────────────────────────

def test_a_restricted_artifact_cannot_be_shared_by_link_or_publicly():
    aa = _real("askartifacts")
    table = {"data": {**TABLE, "tool": "get_spending"}}
    assert aa.share_refusal(_row(), table) is None
    assert aa.share_refusal(_row(restricted_to="*"), table) == "restricted"
    assert aa.share_refusal(_row(restricted_to="csr"), table) == "restricted"
    assert aa.share_refusal(_row(), {"data": {**TABLE, "tool": "read_site_document"}}) == "restricted"
    assert aa.share_refusal(_row(), {"data": {**TABLE, "tool": None}}) == "restricted", "fail closed"
    doc = {"body_md": "x", "tables": [table], "sources": [{"n": 1, "kind": "city"}]}
    assert aa.share_refusal(_row("doc"), doc) is None
    for kind in aa.PROJECT_SOURCE_KINDS:
        assert aa.share_refusal(_row("doc"), {**doc, "sources": [{"n": 1, "kind": kind}]}) == "restricted", kind
    assert aa.share_refusal(_row("doc"), {**doc, "sources": ["junk"]}) == "restricted"
    assert aa.share_refusal(_row("doc"), {**doc, "tables": [{"data": {"tool": "read_site_document"}}]}) == "restricted"
    assert aa.share_refusal(_row("doc"), {"tables": []}) == "invalid"
    assert aa.share_refusal(None, doc) == "restricted"


def test_a_token_is_256_random_bits_and_stored_only_hashed():
    aa = _real("askartifacts")
    tokens = {aa.new_token() for _ in range(100)}
    assert len(tokens) == 100 and all(re.fullmatch(aa.TOKEN_PATTERN, t) for t in tokens)
    t = next(iter(tokens))
    assert aa.token_hash(t) == __import__("hashlib").sha256(t.encode()).hexdigest() and t not in aa.token_hash(t)
    src = open(os.path.join(ROOT, "routers", "artifact_share.py"), encoding="utf-8").read()
    assert "share_token_hash = $3" in src and "token_hash(token)" in src
    # The read looks a link up by its hash, never by the token itself.
    assert "SHARED_SQL, art.aa.token_hash(body.token)" in src


def test_the_shared_read_is_one_query_by_hash_live_and_never_restricted():
    src = open(os.path.join(ROOT, "routers", "artifact_share.py"), encoding="utf-8").read()
    from routers import artifact_share
    sql = artifact_share.SHARED_SQL
    for must in ("share_token_hash = $1", "share IN ('link', 'public')", "taken_down_at IS NULL",
                 "restricted_to IS NULL", "shared_version IS NOT NULL"):
        assert must in sql, must
    body = src[src.index("async def read_shared("):src.index("@shared_router.post(\"/artifact/copy\"")]
    assert body.count("conn.fetchrow(") == 2, "the artifact by hash, then its ONE shown version"
    assert "_shown_version(row)" in body and "share_refusal" in body
    # Review 2026-11-22 S4: the byline is resolved when the page is READ, as the site and preview
    # paths do, so turning public credit off takes the owner's name off every live link and embed.
    assert 'public_page(row, v, await byline(row["owner_person_id"]))' in body
    assert 'row["shared_as"]' not in src, "no read uses the name frozen at share time"
    shown = src[src.index("def _shown_version("):src.index("\n\n\n", src.index("def _shown_version("))]
    assert 'row["head_version"] if row.get("share_latest") else row["shared_version"]' in shown


def test_only_a_change_of_always_newest_moves_the_pinned_version():
    # Review 2026-11-22 U1: the panel sends the checkbox on every save, so narrowing the level
    # with "always newest" off re-pinned head_version and published the owner's private drafts.
    src = open(os.path.join(ROOT, "routers", "artifact_share.py"), encoding="utf-8").read()
    share = src[src.index("async def share("):src.index("async def share_update(")]
    assert 'body.latest is not None and bool(row["share_latest"]) != body.latest' in share
    level = share[share.index("else:                          # already shared"):share.index("if body.latest is not None")]
    assert "shared_version" not in level, "a level change never moves what viewers see"


def test_the_limit_words_say_the_limit():
    from routers import artifact_share
    assert str(_real("askartifacts").SHARES_PER_DAY) in artifact_share.SHARE_REFUSALS["limit"]


def test_every_owner_route_is_the_persons_and_every_admin_route_an_admins():
    src = open(os.path.join(ROOT, "routers", "artifact_share.py"), encoding="utf-8").read()
    for chunk in src.split("@router.")[1:]:
        name = re.search(r"async def (\w+)", chunk).group(1)
        assert "await ask._person(request)" in chunk.split("\n@")[0], name
    for chunk in src.split("@shared_router.")[1:]:
        name = re.search(r"async def (\w+)", chunk).group(1)
        head = chunk.split("\n@")[0]
        if name in ("read_shared", "read_preview", "copy_shared"):
            assert "await _app_key(request)" in head
        else:
            assert "await _admin(request)" in head, f"{name}: admins only"
    assert 'person_gate(request, "admin")' in src


# ── preview links (C3) ─────────────────────────────────────────────────────────

def test_a_preview_links_audience_follows_the_restriction_and_none_for_no_project():
    aa = _real("askartifacts")
    assert aa.preview_audience(_row()) == "public"
    assert aa.preview_audience(_row(restricted_to="csr")) == "members"
    assert aa.preview_audience(_row(restricted_to=aa.NO_PROJECT)) is None


def test_the_preview_words_say_the_limits():
    from routers import artifact_share
    aa = _real("askartifacts")
    assert str(aa.PREVIEWS_PER_ARTIFACT) in artifact_share.PREVIEW_REFUSALS["many"]
    assert aa.PREVIEW_DAYS == (1, 7, 30) and "1, 7 or 30" in artifact_share.PREVIEW_REFUSALS["days"]
    src = open(os.path.join(ROOT, "routers", "artifact_share.py"), encoding="utf-8").read()
    assert ">= 20:" in src and "body.days not in (1, 7, 30)" in src


def test_the_preview_read_is_by_hash_live_unexpired_and_checks_membership_for_a_restricted_one():
    from routers import artifact_share
    sql = artifact_share.PREVIEW_SQL
    for must in ("p.token_hash = $1", "p.revoked_at IS NULL", "p.expires_at > now()", "a.taken_down_at IS NULL"):
        assert must in sql, must
    src = open(os.path.join(ROOT, "routers", "artifact_share.py"), encoding="utf-8").read()
    body = src[src.index("async def read_preview("):]
    assert "_member(viewer, row[\"restricted_to\"])" in body and 'raise art._fail(401, "signin")' in body
    assert 'elif row["restricted_to"] is not None:' in body, "restricted after the link was made: never public"


def test_a_members_page_may_name_the_projects_own_sources(share):
    content = {"body_md": "From the site.[^1]", "sources": [{"n": 1, "kind": "document", "title": "Site page",
                                                              "link": "https://databook.nyc/sites/p/doc"}], "tables": []}
    assert share.public_page(_row("doc", restricted_to="p"), _version(content), "x")["sources"] == []
    assert share.public_page(_row("doc", restricted_to="p"), _version(content), "x", members=True)["sources"][0]["title"] == "Site page"


# ── security review 2026-11-23 ────────────────────────────────────────────────

def test_sentry_never_receives_a_links_key_from_the_share_reads():
    """M1: the SDK sends frame locals; a key-route event keeps its type, loses its variables."""
    scrub = _real("sentryscrub")
    key = "K" * 43
    event = {"request": {"url": "http://api:8000/ask/shared/preview", "data": {"token": key},
                         "headers": {"X-Databook-User": "t"}, "query_string": ""},
             "exception": {"values": [{"type": "OSError", "stacktrace": {"frames": [
                 {"function": "read_preview", "vars": {"body": f"TokenIn(token='{key}')"}}]}}]},
             "breadcrumbs": {"values": [{"message": key}]}}
    out = scrub.before_send(event, None)
    assert key not in json.dumps(out) and out["exception"]["values"][0]["type"] == "OSError"
    assert "function" in out["exception"]["values"][0]["stacktrace"]["frames"][0]
    for url in ("http://api:8000/project-sites/_preview", "http://api:8000/project-sites/_preview/artifact"):
        site = scrub.before_send({"request": {"url": url, "data": {"token": key}}, "exception": {"values": [
            {"stacktrace": {"frames": [{"vars": {"token": key}}]}}]}}, None)
        assert key not in json.dumps(site), url
    other = {"request": {"url": "http://api:8000/oce/x", "data": {"q": 1}},
             "exception": {"values": [{"stacktrace": {"frames": [{"vars": {"a": 1}}]}}]}}
    assert scrub.before_send(json.loads(json.dumps(other)), None) == other, "other routes untouched"
    main = open(os.path.join(ROOT, "main.py"), encoding="utf-8").read()
    assert "before_send=_sentry_before_send" in main and "from modules.sentryscrub import before_send" in main
    src = open(os.path.join(ROOT, "routers", "artifact_share.py"), encoding="utf-8").read()
    assert all(f'@shared_router.post("/{r}"' in src for r in ("artifact", "preview")), "the key routes are under /ask/shared/"


def test_every_owner_write_rechecks_the_locked_row():
    """L5: a takedown between _own and FOR UPDATE leaves nothing to write."""
    src = open(os.path.join(ROOT, "routers", "artifact_share.py"), encoding="utf-8").read()
    for name in ("share", "share_update", "create_preview"):
        body = src[src.index(f"async def {name}("):]
        body = body[:body.index("\n@")] if "\n@" in body else body
        lock = body.index("FOR UPDATE")
        assert "await art.readable(person, row)" in body[lock:lock + 300], name


# ── D3: a site page back into an artifact ─────────────────────────────────────

def test_a_site_page_becomes_an_artifacts_content_again(share):
    content = {"data": TABLE, "view": {"caption": "Sample only", "filters": [{"key": "agency", "op": "eq", "value": "Dept B"}]},
               "as_of": "2026-11-20T12:00:00+00:00"}
    page = share.public_page(_row(), _version(content), "x")
    back = share.content_from_page(page)
    assert back["view"] == {} and back["call"] is None and back["as_of"] == "2026-11-20T12:00:00+00:00"
    assert [r["vendor"] for r in back["data"]["rows"]] == ["Sample Salt"], "the table the page showed"
    assert back["data"]["tool"] == "get_spending", "the copy keeps the tool its restriction rule reads"
    doc = {"body_md": "Paid $100.[^1]", "human_edited": True, "sources": [{"n": 1, "kind": "city", "title": "S"}],
           "tables": [{"data": TABLE, "view": {}, "as_of": None}]}
    back = share.content_from_page(share.public_page(_row("doc"), _version(doc), "x"))
    assert back["body_md"] == "Paid $100.[^1]" and back["human_edited"] is True and back["removed"] == []
    assert len(back["tables"]) == 1 and back["sources"][0]["title"] == "S"
    assert share.content_from_page({"kind": "deck"}) is None and share.content_from_page(None) is None


def test_only_a_manager_copies_a_site_page_and_the_copy_keeps_the_projects_restriction():
    src = open(os.path.join(ROOT, "routers", "project_sites.py"), encoding="utf-8").read()
    body = src[src.index("async def copy_artifact_page("):src.index("\n@router.", src.index("async def copy_artifact_page("))]
    assert "person = await _editor(request, project)" in body
    assert 'project if meta.get("restricted") else None' in body, "members-only material stays the project's"
    assert "await art._room(aconn, person.id, \"copy\")" in body, "the person's artifact limit holds"
    read = src[src.index("async def artifact_page_body("):src.index("async def copy_artifact_page(")]
    assert '"artifact_id": aid if mine else None' in read, "who made it is never told, only whether the viewer did"


def test_a_viewers_copy_is_made_from_the_page_never_the_stored_version():
    """E4: the copy carries only what the link shows: no evidence, no removed sentences, no lookup."""
    src = open(os.path.join(ROOT, "routers", "artifact_share.py"), encoding="utf-8").read()
    body = src[src.index("async def copy_shared("):src.index("\nasync def _admin(")]
    assert "content_from_page(public_page(row, v, ANONYMOUS))" in body
    assert "SHARED_SQL" in body and "share_refusal" in body, "the same gate as the read"
    assert 'raise art._fail(401, "signin")' in body and "await art._room(conn, viewer.id, \"copy\")" in body
    assert 'json.dumps(content), None, "copy"' in body, "no evidence copied"


# ── E2: embedding ─────────────────────────────────────────────────────────────

def test_only_https_sites_without_paths_may_embed():
    aa = _real("askartifacts")
    assert aa.clean_origins(["https://Example.org/", "https://example.org", " https://a.b.example.org:8443 ", ""]) == \
        ["https://example.org", "https://a.b.example.org:8443"]
    assert aa.clean_origins(None) == [] and aa.clean_origins([]) == []
    for bad in (["http://example.org"], ["https://example.org/page"], ["https://*.example.org"], ["example.org"],
                ["https://example.org 'unsafe-inline'"], ["https://localhost"], ["https://x.org"] * 11):
        with pytest.raises(ValueError):
            aa.clean_origins(bad)


def test_preview_link_keys_have_one_owner():
    # Review 2026-11-22 Q2: the site router minted, hashed and matched preview keys itself.
    src = open(os.path.join(ROOT, "routers", "project_sites.py"), encoding="utf-8").read()
    for own in ("secrets.token_urlsafe", "hashlib.sha256(token", "[A-Za-z0-9_-]{43}"):
        assert own not in src, f"project_sites.py does {own!r} itself: use askartifacts' new_token/token_hash/TOKEN_PATTERN"
    assert "art.aa.new_token()" in src and src.count("art.aa.token_hash(token)") >= 2
