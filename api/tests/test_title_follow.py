"""Follow a civil-service title by email (owner, 2026-10-27; item 10): api routers/title_follow.py,
modules/titlefollow.py; app TitleFollow, TitlesNotifyFollowers.

Pinned, each a class of mistake:
  - a follower's EMAIL is private: one reader of the table, no MCP tool, the MCP role REVOKEd,
    no log line naming it; the confirm token stored hashed; the unsubscribe link an HMAC;
  - nothing is accepted without a verified Turnstile token, nothing at all with no secret,
    and the rate limits hold before and under the lock;
  - a confirmation is a baseline, never news; an email says only what the rollup changed.
"""
import asyncio
import datetime as dt
import importlib.util
import json
import os
import re

import pytest

import routers.title_follow as r

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")
_spec = importlib.util.spec_from_file_location("_titlefollow", os.path.join(API, "modules", "titlefollow.py"))
tf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tf)

EMAIL = "Reader@Example.org"
IP = "203.0.113.9"
SECRET = "0x" + "s" * 30


def _read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


# ── the module ─────────────────────────────────────────────────────────────────

def test_an_address_is_checked_and_lower_cased():
    assert tf.clean_email("  Reader@Example.org ") == "reader@example.org"
    for bad in ("", "no-at-sign", "a@b", "x" * 250 + "@example.org"):
        with pytest.raises(tf.Invalid):
            tf.clean_email(bad)


def test_a_confirmation_is_a_baseline_never_news():
    cur = tf.state_of({"next_exam_open": dt.date(2026, 12, 2), "lists": 1, "open_postings": 3})
    assert tf.changes(None, cur) == []
    assert tf.changes(cur, cur) == []


def test_each_change_is_one_sentence_from_the_rollup():
    prev = tf.state_of({"lists": 1, "list_newest_established": dt.date(2024, 2, 28), "open_postings": 0})
    cur = tf.state_of({"next_exam_open": dt.date(2026, 12, 2), "next_exam_close": dt.date(2027, 1, 6), "lists": 2,
                       "list_newest_established": dt.date(2026, 10, 1), "open_postings": 2,
                       "last_certified": dt.date(2026, 10, 20)})
    assert tf.changes(prev, cur) == [
        "An application window opens December 2, 2026 and closes January 6, 2027.",
        "A new eligible list was established on October 1, 2026.",
        "Names were certified from an eligible list on October 20, 2026.",
        "2 City job postings are open in this title.",
    ]
    # postings that were already open are not news again
    assert not [c for c in tf.changes({**cur, "open_postings": 1}, cur) if "postings" in c]


def test_the_unsubscribe_link_is_an_hmac_of_the_row_and_nothing_is_stored():
    key = tf.hash_key(SECRET)
    sig = tf.unsub_sig(key, 41)
    assert tf.unsub_ok(key, 41, sig) and not tf.unsub_ok(key, 42, sig) and not tf.unsub_ok(tf.hash_key("other"), 41, sig)
    token, stored = tf.new_token()
    assert stored == tf.token_hash(token) and token not in stored


@pytest.mark.parametrize("kind,window,cap", tf.LIMITS)
def test_each_limit_bites_at_its_cap_and_not_before(kind, window, cap):
    assert tf.over_limit({f"{kind}_{window}": cap - 1}) is None
    assert tf.over_limit({f"{kind}_{window}": cap}) == kind


# ── the follow form ──────────────────────────────────────────────────────────────

class Conn:
    def __init__(self, counts=None, title=True):
        self.title = title
        self.counts = [counts or {}, counts or {}]
        self.sql = []
        self.closed = False

    async def fetchrow(self, sql, *a):
        self.sql.append((sql, a))
        if "FROM title_summary" in sql:
            return {"title_code": a[0], "title": "POLICE OFFICER"} if self.title else None
        return self.counts.pop(0) if self.counts else {}

    async def fetchval(self, sql, *a):
        self.sql.append((sql, a))
        if sql == tf.RECENT_SQL:
            return 1 if getattr(self, "recent", False) else None
        if sql.startswith(tf.REISSUE_SET_SQL):
            return a[0]
        return 41 if sql.startswith("INSERT") else None

    async def fetch(self, sql, *a):
        self.sql.append((sql, a))
        if sql == tf.REISSUE_SQL:
            return list(getattr(self, "waiting", []))
        if "FROM title_summary" in sql:
            return [{"title_code": "70210", "title": "POLICE OFFICER"}]
        return []

    async def execute(self, sql, *a):
        self.sql.append((sql, a))

    def transaction(self):
        conn = self

        class T:
            async def __aenter__(self):
                conn.sql.append(("BEGIN", ()))

            async def __aexit__(self, *exc):
                conn.sql.append(("END", ()))
        return T()

    async def close(self):
        self.closed = True

    def inserted(self):
        return [a for s, a in self.sql if s.startswith("INSERT INTO title_follow")]


@pytest.fixture
def wired(monkeypatch):
    monkeypatch.setattr(r, "tf", tf)
    monkeypatch.setenv("TURNSTILE_SECRET", SECRET)
    state = {"verdict": True, "verified": [], "conn": Conn()}

    async def editor(request):
        return {"id": None, "email": "api-key", "scope": "full"}

    async def verify(token, ip, action=None):
        state["verified"].append((token, ip, action))
        return state["verdict"]

    async def conn():
        return state["conn"]

    monkeypatch.setattr(r, "require_editor", editor)
    monkeypatch.setattr(r.cmr, "verify_turnstile", verify)
    monkeypatch.setattr(r, "_conn", conn)
    return state


def _follow(code="70210", **kw):
    body = r.FollowIn(**{"email": EMAIL, "ip": IP, "turnstile": "tok", **kw})
    resp = asyncio.run(r.follow(None, body, code))
    return resp.status_code, json.loads(resp.body)


def test_a_verified_follow_is_stored_hashed_and_only_the_token_goes_back(wired):
    status, body = _follow()
    assert status == 200 and body["ok"] and body["title"] == "POLICE OFFICER"
    [row] = wired["conn"].inserted()
    code, email, emh, iph, th = row
    assert (code, email) == ("70210", "reader@example.org")
    assert IP not in row and iph == tf.ip_hash(tf.hash_key(SECRET), IP)
    assert th == tf.token_hash(body["token"]) and body["token"] not in row, "the token is stored hashed"
    assert wired["verified"] == [("tok", IP, tf.ACTION)]


def test_no_secret_no_token_or_a_failed_token_stores_nothing(wired, monkeypatch):
    assert _follow(turnstile=None)[0] == 400
    wired["verdict"] = False
    assert _follow()[0] == 403
    monkeypatch.delenv("TURNSTILE_SECRET")
    assert _follow()[0] == 503
    assert not wired["conn"].inserted()


def test_a_limited_sender_is_refused_without_spending_their_token(wired):
    wired["conn"] = Conn(counts={"ip_3600": 5})
    status, body = _follow()
    assert status == 429 and body["code"] == "rate_limited" and not wired["verified"]


def test_an_unknown_title_or_a_bad_address_is_refused(wired):
    wired["conn"] = Conn(title=False)
    assert _follow()[0] == 404
    assert _follow(email="not-an-address")[0] == 422


# ── privacy, as the contract messages pin it ─────────────────────────────────────

def test_the_router_is_the_one_reader_of_the_table():
    readers = []
    for base, _, files in os.walk(API):
        if "tests" in base:
            continue
        for f in files:
            if f.endswith(".py") and re.search(r"\btitle_follow\b", open(os.path.join(base, f), encoding="utf-8").read()):
                readers.append(f)
    # person_notices.py (the /my/notifications page) asks THIS router, through follows_of(), and
    # reads no row of its own (2026-11-02).
    assert sorted(set(readers)) == ["follows.py", "main.py", "person_notices.py", "title_follow.py", "titlefollow.py"], readers
    notices = open(os.path.join(API, "routers", "person_notices.py"), encoding="utf-8").read()
    assert "tfr.follows_of(conn, email)" in notices
    assert "tf.TABLE" not in notices and "FROM title_follow" not in notices


def test_the_mcp_role_loses_the_table_and_no_mcp_tool_reaches_it():
    assert "await mcpprivate.revoke(conn, (TABLE,))" in _read("api", "modules", "titlefollow.py")
    assert "title_follow" not in _read("api", "mcp_server.py")


def test_no_log_line_names_the_email():
    src = _read("api", "routers", "title_follow.py")
    for line in re.findall(r"logger\.\w+\((.*)\)", src):
        assert "email" not in line.lower(), line


def test_every_route_needs_the_machine_key_and_none_is_cached():
    src = _read("api", "routers", "title_follow.py")
    assert src.count("await require_editor(request)") == 7
    assert "/oce/" not in src.split('"""', 2)[2] and src.count("headers=NO_STORE") >= 7
    assert "app.include_router(title_follow_router)" in _read("api", "main.py")


def test_stopping_forgets_the_address_and_an_unconfirmed_one_is_deleted_within_a_week():
    # The privacy note promises both (owner, 2026-10-28), so each is pinned where it runs.
    assert "email = ''" in tf.UNSUB_SQL and "email_hash = ''" in tf.UNSUB_SQL and "ip_hash = ''" in tf.UNSUB_SQL
    assert tf.UNCONFIRMED_DAYS == 7 and "confirmed_at IS NULL" in tf.PURGE_SQL and "7 days" in tf.PURGE_SQL
    src = _read("api", "routers", "title_follow.py")
    assert "tf.UNSUB_SQL" in src and "SET unsubscribed_at" not in src, "the one unsubscribe statement"
    due = src.split('async def due(', 1)[1].split('\n@router', 1)[0]
    assert due.index("tf.PURGE_SQL") < due.index("conn.fetch("), "the daily run purges first"
    note = _read("app", "resources", "legal", "privacy.md")
    assert "**Following.**" in note and "7 days" in note and "list number" in note


def test_a_second_request_within_minutes_sends_nothing_and_says_it_is_on_its_way(wired):
    # 2026-11-08: three of 19 requests were pairs sent the same second (the form submitted twice).
    wired["conn"].recent = True
    status, body = _follow()
    assert status == 200 and body["ok"] and body["already_sent"] is True
    assert "token" not in body, "no new link exists, so none can be emailed"
    assert not wired["conn"].inserted() and not wired["verified"], "nothing stored, no Turnstile token spent"
    assert any(s == tf.RECENT_SQL and a[1] == "70210" for s, a in wired["conn"].sql)


def test_confirm_and_unsubscribe_reach_their_own_handlers(wired):
    """⚠⚠ 2026-11-08: `POST /title-follow/{code}` was declared first and `{code}` matches any
    segment, so /title-follow/confirm and /title-follow/unsubscribe answered 422 on prod: every
    confirmation link read "not valid any more" (19 requests, 0 confirmed) and every stop link
    failed. Posted THROUGH THE ROUTER, so the order is what is tested."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app = FastAPI()
    app.include_router(r.router)
    c = TestClient(app)
    got = c.post("/title-follow/confirm", json={"token": "x" * 20})
    assert got.status_code == 404 and got.json()["code"] == "no_follow", got.text   # the confirm handler's answer
    got = c.post("/title-follow/unsubscribe", json={"id": 1, "sig": "0" * 16})
    assert got.status_code == 404 and got.json()["code"] == "no_follow", got.text
    got = c.post("/title-follow/70210", json={"email": EMAIL, "ip": IP, "turnstile": "tok"})
    assert got.status_code == 200 and got.json()["ok"], got.text                     # and a follow still works
    paths = [(sorted(rt.methods)[0], rt.path) for rt in r.router.routes]
    assert paths.index(("POST", "/title-follow/{code}")) > paths.index(("POST", "/title-follow/confirm"))
    assert paths.index(("POST", "/title-follow/{code}")) > paths.index(("POST", "/title-follow/unsubscribe"))


def test_the_stats_are_counts_from_the_table_and_never_an_address():
    # FOLLOWING-PLAN §4: Analytics cannot see a one-click stop or /my, so the table is the measure.
    sql = tf.STATS_SQL
    for col in ("requested_7d", "confirmed_7d", "stopped_7d", "active", "titles"):
        assert f"AS {col}" in sql
    assert "email" not in sql.replace("email_hash", ""), "counts only"


# ── the one-time re-send after #1194 (owner, 2026-11-08) ─────────────────────────

def _reissue(apply):
    resp = asyncio.run(r.reissue(None, r.ReissueIn(apply=apply)))
    return resp.status_code, json.loads(resp.body)


def test_a_reissue_dry_run_counts_and_touches_nothing(wired):
    wired["conn"].waiting = [{"id": 11, "title_code": "70210", "email": EMAIL}]
    status, body = _reissue(False)
    assert status == 200 and body["count"] == 1 and body["items"] == []
    assert not [s for s, _ in wired["conn"].sql if s.startswith("UPDATE")]


def test_a_reissue_replaces_the_stored_hash_and_returns_only_the_new_token(wired):
    wired["conn"].waiting = [{"id": 11, "title_code": "70210", "email": EMAIL}]
    status, body = _reissue(True)
    [item] = body["items"]
    assert item["title"] == "POLICE OFFICER" and item["id"] == 11
    [(sql, args)] = [(s, a) for s, a in wired["conn"].sql if s.startswith(tf.REISSUE_SET_SQL)]
    assert args == (11, tf.token_hash(item["token"])), "the new token's hash replaces the old one"


def test_the_reissue_query_sends_once_per_address_and_title_and_never_twice():
    q = tf.REISSUE_SQL
    assert "DISTINCT ON (email_hash, title_code)" in q and "created_at DESC" in q
    assert "reissued_at IS NOT NULL" in q and "confirmed_at IS NULL AND unsubscribed_at IS NULL" in q
    assert "coalesce(reissued_at, created_at)" in tf.PURGE_SQL, "a reissued link gets its own 7 days"
