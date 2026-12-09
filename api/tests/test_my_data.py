"""Download your data (owner, 2026-12-04; routers/my_data.py): ONE JSON file of the
signed-in person's own data, each part read through its store's owner, gated to the
person themselves, never carrying another person's private data. The Account page's
link is the app's tests/Feature/DownloadMyDataTest.php.
"""
import asyncio
import importlib.util
import json
import os
import re
import sys
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _src(rel):
    return open(os.path.join(API, rel), encoding="utf-8").read()


uid = _load("useridentity_for_my_data", "modules/useridentity.py")
ann = _load("annotate_for_my_data", "modules/annotate.py")
ta = _load("taskanswers_for_my_data", "modules/taskanswers.py")
sc = _load("sitecomments_for_my_data", "modules/sitecomments.py")
pr = _load("pagereports_for_my_data", "modules/pagereports.py")
sr = _load("siterecommend_for_my_data", "modules/siterecommend.py")
# Their tables exist already in these tests: no DDL against the fake connection.
ann._schema_ready = True
ta._SCHEMA_READY = True
sc._ready = True
sr._ready = True


def _router(monkeypatch):
    md = _load("my_data_under_test", "routers/my_data.py")
    for name, mod in (("annotate", ann), ("ta", ta), ("sitecomments", sc), ("pagereports", pr), ("siterecommend", sr)):
        monkeypatch.setattr(md, name, mod)
    return md


ME, OTHER = 5, 6
OTHER_SECRET = "other-persons-secret-text"
REFEREE_EMAIL = "friend@private.example"


def _person(pid=ME):
    return uid.Person(id=pid, email=f"p{pid}@example.org", name=f"Person {pid}",
                      grants=[{"role": "member", "scope": "project:ops", "expires_at": None}])


def _at(day):
    import datetime
    return datetime.datetime(2026, 12, day, 12, 0, tzinfo=datetime.timezone.utc)


# Each store's rows for BOTH people, as the table holds them: the fake answers a query only
# with the rows whose person_id is the query's first argument (as the real WHERE does).
STORES = {
    "annotation_submission": [
        dict(person_id=ME, id=1, target_kind="contract", target_id="CT1", field="note", kind="note", value=None,
             body="my note", source_url=None, status="accepted", created_at=_at(1), decided_at=None,
             trusted=False, check_result=None),
        dict(person_id=OTHER, id=2, target_kind="contract", target_id="CT2", field="note", kind="note", value=None,
             body=OTHER_SECRET, source_url=None, status="pending", created_at=_at(2), decided_at=None,
             trusted=False, check_result=None),
    ],
    "task_answer": [
        dict(person_id=ME, queue="org-names", item_id="x", verb="accept", value=None, note="my answer",
             source_url=None, status="counted", check_result=None, created_at=_at(1)),
        dict(person_id=OTHER, queue="org-names", item_id="y", verb="reject", value=None, note=OTHER_SECRET,
             source_url=None, status="pending", check_result=None, created_at=_at(2)),
    ],
    "project_site_comment": [
        dict(person_id=ME, id=7, project="ops", target_kind="question", target_id="q", body="my comment",
             status="published", created_at=_at(1), moderated_at=None, question_number=3),
        dict(person_id=OTHER, id=8, project="ops", target_kind="question", target_id="q", body=OTHER_SECRET,
             status="team", created_at=_at(2), moderated_at=None, question_number=3),
    ],
    "page_report": [
        dict(person_id=ME, id=11, page_path="/x", project="ops", category="data", target_kind=None, target_id=None,
             target_text=None, message="my report", submitted_at=_at(1), status="spam", decided_at=_at(2),
             decision_note="reviewers only: looks like spam"),
        dict(person_id=ME, id=12, page_path="/y", project="ops", category="data", target_kind=None, target_id=None,
             target_text=None, message="my other report", submitted_at=_at(3), status="done", decided_at=_at(4),
             decision_note="Fixed, thanks"),
        dict(person_id=OTHER, id=13, page_path="/z", project="ops", category="data", target_kind=None, target_id=None,
             target_text=None, message=OTHER_SECRET, submitted_at=_at(2), status="pending", decided_at=None,
             decision_note=""),
    ],
    "project_site_recommendation": [
        dict(person_id=ME, id=21, project="ops", slug="q", number=3, name="My Friend", email=REFEREE_EMAIL,
             note="she knows this", created_at=_at(1), answer_comment_id=None),
        dict(person_id=OTHER, id=22, project="ops", slug="q", number=3, name="Someone", email="x@other.example",
             note=OTHER_SECRET, created_at=_at(2), answer_comment_id=None),
    ],
}


class _Conn:
    def __init__(self, fail=()):
        self.fail, self.sql, self.closed = set(fail), [], False

    async def execute(self, *a):
        return "OK"

    async def fetchval(self, sql, *a):
        return True                                       # every table exists

    async def fetch(self, sql, *args):
        self.sql.append(sql)
        table = next(t for t in sorted(STORES, key=len, reverse=True) if re.search(rf"\bFROM {t}\b", sql))
        if table in self.fail:
            raise RuntimeError("down")
        who = int(args[0])
        return [{k: v for k, v in r.items() if k != "person_id"} for r in STORES[table] if r["person_id"] == who]

    async def close(self):
        self.closed = True


def _wire(monkeypatch, md, conn, follows=None, ask=None):
    async def _c():
        return conn
    monkeypatch.setattr(md, "_conn", _c)

    async def _f(person):
        if isinstance(follows, Exception):
            raise follows
        return follows
    monkeypatch.setattr(md, "_follows", _f)

    async def _a(person):
        return ask if ask is not None else []
    monkeypatch.setattr(md, "_ask", _a)


# ── the file ────────────────────────────────────────────────────────────────

def test_the_file_has_every_key_and_only_the_persons_own_rows(monkeypatch):
    md = _router(monkeypatch)
    conn = _Conn()
    _wire(monkeypatch, md, conn, follows={"follows": [{"id": 1, "kind": "title"}], "cadence": "weekly"},
          ask=[{"id": "c1", "title": "My chat", "transcript": []}])
    out = asyncio.run(md.collect(_person()))
    assert tuple(out) == md.KEYS
    assert out["account"] == {"id": ME, "name": "Person 5", "email": "p5@example.org"}
    assert out["grants"] == [{"role": "member", "scope": "project:ops", "expires_at": None}]
    c = out["contributions"]
    assert tuple(c) == md.CONTRIBUTION_KEYS
    assert [a["body"] for a in c["annotations"]] == ["my note"]
    assert [a["note"] for a in c["task_answers"]] == ["my answer"]
    assert [s["body"] for s in c["site_comments"]] == ["my comment"]
    assert sorted(r["message"] for r in c["page_reports"]) == ["my other report", "my report"]
    assert out["follows"]["cadence"] == "weekly" and out["ask_conversations"][0]["title"] == "My chat"
    assert out["unavailable"] == []
    assert conn.closed
    body = json.dumps(out, default=md._iso)
    assert OTHER_SECRET not in body and "x@other.example" not in body, "another person's rows never appear"


def test_nothing_of_another_persons_private_data_is_in_it(monkeypatch):
    """The referee's name and address are another person's; a spam verdict's note is the
    reviewers'; a report's reply to its sender (which they already read) stays."""
    md = _router(monkeypatch)
    _wire(monkeypatch, md, _Conn())
    out = asyncio.run(md.collect(_person()))
    body = json.dumps(out, default=md._iso)
    assert REFEREE_EMAIL not in body and "My Friend" not in body
    assert out["referrals"] == [{"project": "ops", "number": 3, "note": "she knows this",
                                 "created_at": _at(1), "answered_publicly": False}]
    assert "reviewers only" not in body
    assert {r["id"]: r["decision_note"] for r in out["contributions"]["page_reports"]} == {11: "", 12: "Fixed, thanks"}
    for r in out["contributions"]["page_reports"]:
        assert not {"email", "email_hash", "ip_hash", "decided_by"} & set(r)


def test_each_store_is_read_through_its_owner_with_no_page_cap(monkeypatch):
    md = _router(monkeypatch)
    src = _src("routers/my_data.py")
    for call in ("annotate.mine(conn, person.id", "ta.answers_of(conn, person.id", "sitecomments.mine(conn, person.id",
                 "pagereports.mine(conn, person.id", "siterecommend.sent_by(conn, person.id",
                 "follows.of_person(person)", "ask.conversations_of(person)"):
        assert call in src, call
    assert not re.search(r"\b(FROM|JOIN|INTO|UPDATE)\s+\w", src), "no SQL of its own: every read is an owner's"
    assert not re.search(r"\bpage_report\b|\bgrants\b\s+WHERE", src)
    assert "person.grants" in src, "grants as useridentity loaded them (GRANTS_SQL: live ones only)"
    assert md.EXPORT_LIMIT > 200, "a list's page cap is not the file's"


def test_the_page_reports_mine_sql_never_selects_the_private_columns():
    fn = _src("modules/pagereports.py")
    fn = fn[fn.index("async def mine"):fn.index("async def ensure")]
    sql = fn[fn.index("SELECT"):fn.index("FROM")]
    for col in ("email", "ip_hash", "decided_by"):
        assert col not in sql, col
    # The router's /page-reports/mine reads through it too: one reader of the person's reports.
    assert "pr.mine(conn, person.id" in _src("routers/page_reports.py")


def test_a_part_that_cannot_be_read_is_named_never_an_empty_list(monkeypatch):
    md = _router(monkeypatch)
    _wire(monkeypatch, md, _Conn(fail={"task_answer"}), follows=None)
    out = asyncio.run(md.collect(_person()))
    assert out["contributions"]["task_answers"] is None
    assert out["follows"] is None
    assert set(out["unavailable"]) == {"contributions.task_answers", "follows"}
    assert out["contributions"]["annotations"], "the other parts still come"
    _wire(monkeypatch, md, _Conn(), follows=RuntimeError("down"))
    out = asyncio.run(md.collect(_person()))
    assert out["unavailable"] == ["follows"], "named once"


# ── the endpoint: the person themselves only ───────────────────────────────

def _req(viewing_as=False):
    return SimpleNamespace(state=SimpleNamespace(viewing_as=viewing_as), headers={})


def _gate_as(monkeypatch, md, person, seen=None):
    async def gate(request, role, scope=None, project=None):
        if seen is not None:
            seen["role"] = role
        return {"user": "app"}, person
    monkeypatch.setattr(md, "gate", gate)


def test_no_signed_in_person_is_401(monkeypatch):
    md = _router(monkeypatch)
    _gate_as(monkeypatch, md, None)
    with pytest.raises(HTTPException) as e:
        asyncio.run(md.download(_req()))
    assert e.value.status_code == 401


def test_an_admin_viewing_as_someone_is_refused(monkeypatch):
    """The api acts as the ADMIN while they view as someone: the file would be theirs under another name."""
    md = _router(monkeypatch)
    _gate_as(monkeypatch, md, _person(1))
    _wire(monkeypatch, md, _Conn())
    with pytest.raises(HTTPException) as e:
        asyncio.run(md.download(_req(viewing_as=True)))
    assert e.value.status_code == 403


def test_the_download_is_an_attachment_never_stored_and_the_tokens_persons(monkeypatch):
    md = _router(monkeypatch)
    seen = {}
    _gate_as(monkeypatch, md, _person(), seen)
    _wire(monkeypatch, md, _Conn())
    resp = asyncio.run(md.download(_req()))
    assert seen["role"] == "person", "any signed-in person, no role"
    assert resp.status_code == 200 and resp.media_type == "application/json"
    assert resp.headers["cache-control"] == "private, no-store"
    assert re.fullmatch(r'attachment; filename="databook-my-data-\d{4}-\d{2}-\d{2}\.json"', resp.headers["content-disposition"])
    data = json.loads(resp.body)
    assert data["account"]["id"] == ME and OTHER_SECRET not in resp.body.decode()
    # No person id in the URL: the token's person is the only one it can serve.
    route = next(r for r in md.router.routes if r.path.startswith("/my-data"))
    assert route.path == "/my-data/download" and "{" not in route.path and route.methods == {"GET"}


def test_a_second_export_within_the_minute_is_429_with_retry_after_and_reads_nothing(monkeypatch):
    md = _router(monkeypatch)
    _gate_as(monkeypatch, md, _person())
    _wire(monkeypatch, md, _Conn())
    clock = {"t": 1000.0}
    monkeypatch.setattr(md.time, "monotonic", lambda: clock["t"])
    assert asyncio.run(md.download(_req())).status_code == 200
    read = {"n": 0}

    async def counted(person):
        read["n"] += 1
        return {}
    monkeypatch.setattr(md, "collect", counted)
    clock["t"] += 20
    with pytest.raises(HTTPException) as e:
        asyncio.run(md.download(_req()))
    assert e.value.status_code == 429 and e.value.headers["Retry-After"] == "40"
    assert e.value.detail == "You can download your data once a minute. Try again shortly."
    assert e.value.headers["Cache-Control"] == "private, no-store"
    assert read["n"] == 0, "a refused export reads nothing"
    # Another person is not held up by this one's minute; this one is free again after it.
    _gate_as(monkeypatch, md, _person(OTHER))
    asyncio.run(md.download(_req()))
    _gate_as(monkeypatch, md, _person())
    clock["t"] += 40
    asyncio.run(md.download(_req()))
    assert read["n"] == 2


def test_a_refused_view_as_does_not_spend_the_minute(monkeypatch):
    md = _router(monkeypatch)
    _gate_as(monkeypatch, md, _person())
    _wire(monkeypatch, md, _Conn())
    with pytest.raises(HTTPException):
        asyncio.run(md.download(_req(viewing_as=True)))
    assert asyncio.run(md.download(_req())).status_code == 200


def test_the_router_is_registered_off_the_edge_cached_prefix():
    main = _src("main.py")
    assert "from routers.my_data import router as my_data_router" in main and "app.include_router(my_data_router)" in main


def test_the_owners_export_reads_keep_their_own_rules():
    """follows: the router that owns the tables, read only (no claim, no receipt); ask: the
    chat list's project rule (a project chat they left stays closed)."""
    fol = _src("routers/follows.py")
    fn = fol[fol.index("async def of_person"):fol.index("async def _set_cadence")]
    assert "_of_reader(conn" in fn and "_claim" not in fn and "conn.close()" in fn
    ask = _src("routers/ask.py")
    fn = ask[ask.index("async def conversations_of"):ask.index('@router.get("/conversations"')]
    assert "project_chat_scope(person)" in fn and "project_chat_readable(person" in fn
    assert "person_id = $1" in ask[ask.index("EXPORT_SQL"):ask.index("async def conversations_of")]
