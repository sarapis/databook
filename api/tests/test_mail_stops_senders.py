"""Every sender asks whether the address may be mailed (review 2026-11-22 C7 and C10, the rest of
2026-11-20 M6): the follow digests and the "still waiting" reminders leave out an address Resend
reported bounced or complained, and the person's notification settings say so.

Executes the routers against a throwaway Postgres (SITE_TASKS_TEST_PG_DSN), with the machine
check and the other services' reads faked, as test_mail_stops.py does. Fictional data only."""
import asyncio
import json
import os
import sys
from types import SimpleNamespace

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(API, "modules"))

DSN = os.environ.get("SITE_TASKS_TEST_PG_DSN") or os.environ.get("ASK_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="SITE_TASKS_TEST_PG_DSN not set (needs a throwaway Postgres)")


def _sr():
    from routers import site_questions as sq
    return sq.sr


async def _connect():
    import asyncpg
    return await asyncpg.connect(DSN)


async def _fresh():
    c = await _connect()
    await c.execute("DROP TABLE IF EXISTS project_site_reply, project_site_recommendation, recommendation_optout, "
                    "project_site_reminder_stop, project_site_addressee_person")
    _sr()._ready = False
    return c


async def _ok(_request):
    return None


def _follows(monkeypatch, readers):
    from routers import follows as fr
    monkeypatch.setattr(fr, "require_editor", _ok)
    monkeypatch.setattr(fr, "_conn", _connect)
    monkeypatch.setattr(fr, "_key", lambda: "k")
    monkeypatch.setattr(fr, "DUE_FOLLOWS_SQL", "SELECT 1 WHERE $1::text IS NULL")
    for name in ("PURGE_SQL", "PURGE_DELIVERY_SQL", "PURGE_READER_SQL"):
        monkeypatch.setattr(fr.fl, name, "SELECT 1")

    async def no_legacy(conn):
        return False
    monkeypatch.setattr(fr, "_has_legacy", no_legacy)
    monkeypatch.setattr(fr, "due_items", lambda *a: [dict(r) for r in readers])
    return fr


def _run_follows(fr, stops):
    async def run():
        c = await _fresh()
        try:
            for email, source in stops:
                await _sr().opt_out(c, email, source)
        finally:
            await c.close()
        return await fr.due(SimpleNamespace(), "immediate")
    return [r["email"] for r in json.loads(asyncio.run(run()).body)["readers"]]


def test_the_follow_sender_leaves_out_an_address_that_bounced_or_complained(monkeypatch):
    fr = _follows(monkeypatch, [{"email": e, "email_hash": e[:2], "follows": []}
                                for e in ("ok@example.org", "gone@example.org", "spam@example.org")])
    got = _run_follows(fr, [("gone@example.org", "bounce"), ("spam@example.org", "complaint")])
    assert got == ["ok@example.org"]


def test_a_link_opt_out_of_suggestions_does_not_stop_a_follow_digest(monkeypatch):
    """A follow is mail the reader asked for: "don't email me suggestions" is about suggestions."""
    fr = _follows(monkeypatch, [{"email": "me@example.org", "email_hash": "me", "follows": []}])
    assert _run_follows(fr, [("me@example.org", "link")]) == ["me@example.org"]


def test_the_reminder_sender_leaves_out_an_address_that_bounced(monkeypatch):
    from routers import site_reminders as rr
    monkeypatch.setattr(rr, "require_editor", _ok)
    monkeypatch.setattr(rr, "_conn", _connect)
    manifest = {"project": {"name": "Sample site"}, "addressees": {"a": {"name": "Sample group"}}}

    async def people(conn, project):
        return {"a": ["ok@example.org", "gone@example.org"]}

    async def known(emails, project):
        return {e: i for i, e in enumerate(emails, 1)}, set()

    async def empty_set(conn, project):
        return set()

    async def empty_map(conn, project):
        return {}

    async def member(pid, project):
        return True

    async def answered(conn, project, pid):
        return {}
    monkeypatch.setattr(rr.psr, "LIVE_SQL", "SELECT '{}'::jsonb AS manifest WHERE $1::text IS NOT NULL")
    monkeypatch.setattr(rr.psr, "_json", lambda v: manifest)
    monkeypatch.setattr(rr.ps, "is_private", lambda m: False)
    monkeypatch.setattr(rr.ps, "for_viewer", lambda p, m, f, member: {"manifest": manifest})
    monkeypatch.setattr(rr.siteaddress, "people", people)
    monkeypatch.setattr(rr, "_known", known)
    monkeypatch.setattr(rr.sitereminders, "stopped", empty_set)
    monkeypatch.setattr(rr.sitereminders, "last_sent", empty_map)
    monkeypatch.setattr(rr, "_is_member", member)
    monkeypatch.setattr(rr.siteaddress, "answered_by", answered)
    monkeypatch.setattr(rr.siteaddress, "waiting", lambda seen, keys, ans: ["q1"])
    monkeypatch.setattr(rr.sitereminders, "due", lambda waiting, last, now: True)
    monkeypatch.setattr(rr.sitereminders, "listed", lambda *a: [])

    async def run():
        c = await _fresh()
        try:
            await c.execute("CREATE TABLE project_site_addressee_person (project text, email text)")
            await c.execute("INSERT INTO project_site_addressee_person VALUES ('sample', 'ok@example.org')")
            await _sr().opt_out(c, "gone@example.org", "bounce")
        finally:
            await c.close()
        try:
            return await rr.reminders_due(SimpleNamespace())
        finally:
            c = await _connect()
            await c.execute("DROP TABLE IF EXISTS project_site_addressee_person")
            await c.close()
    assert [r["email"] for r in asyncio.run(run())["reminders"]] == ["ok@example.org"]


def test_the_notification_settings_say_when_the_address_is_stopped():
    async def run(addr):
        c = await _fresh()
        try:
            await _sr().opt_out(c, "gone@example.org", "bounce")
            return await _sr().stops(c, addr, "notice")
        finally:
            await c.close()
    assert asyncio.run(run("gone@example.org")) == "bounce"
    assert asyncio.run(run("ok@example.org")) is None
    with open(os.path.join(API, "routers", "person_notices.py"), encoding="utf-8") as fh:
        assert '"address_stopped": await sr.stops(conn, email, "notice") if email else None' in fh.read()
    with open(os.path.join(os.path.dirname(API), "app", "resources", "views", "my", "notifications.blade.php"),
              encoding="utf-8") as fh:
        assert "$s['address_stopped']" in fh.read(), "the page says the address is stopped"


def test_a_reply_no_person_can_be_found_for_is_held_once_for_the_managers(monkeypatch):
    """Review 2026-11-22 C9: the app finds no person for the address (a disabled account, or two
    people holding it). Held with reason no_person, once per message, where the managers see it."""
    from routers import site_questions as sq
    monkeypatch.setattr(sq, "require_editor", _ok)
    monkeypatch.setattr(sq.psr, "_conn", _connect)

    async def run():
        c = await _fresh()
        try:
            rid = (await sq.sr.recommend(c, "p", {"slug": "open", "number": 24}, "jordan@example.org", None, None, 5,
                                         "sam@example.org"))["id"]
            await sq.rp.ensure_schema(c)
        finally:
            await c.close()
        body = {"recommendation_id": rid, "answer": "Two deployments.", "message_id": "<m9@example.org>"}
        first = await sq.reply_hold(SimpleNamespace(), dict(body))
        again = await sq.reply_hold(SimpleNamespace(), dict(body))
        c = await _connect()
        try:
            held = await sq.rp.held(c, "p")
        finally:
            await c.close()
        return first, again, held
    first, again, held = asyncio.run(run())
    assert first == {"action": "hold", "reason": "no_person"}
    assert again["action"] == "duplicate"
    assert [(h["reason"], h["answer"], h["dmarc"]) for h in held] == [("no_person", "Two deployments.", True)]
