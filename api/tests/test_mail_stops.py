"""A stop stays stopped (review 2026-11-20, M3 M4 M6 M7; Theme 1: "may this address be mailed for
this purpose", asked by every sender at SEND time).

Each test EXECUTES the code against a throwaway Postgres (SITE_TASKS_TEST_PG_DSN), the routers'
too, with only the machine-credential check and the bits that read other services faked:
  - M4: "Don't email me suggestions" holds a suggestion already waiting on the weekly limit, and
    the sender asks the opt-out and stop lists again when it sends, whatever the row's state;
  - M6: a bounce or complaint stops notice emails (siterecommend.stops, asked by /notices/due); a
    link opt-out stops suggestions only, and never weakens a bounce;
  - M7: parallel suggestions from one person naming different addresses cannot pass their cap;
  - M3: a reply webhook delivered again (the app now answers 5xx so Resend retries) holds once
    and posts once, even when the retry overlaps the first post.
"""
import asyncio
import importlib.util
import os
import sys
from types import SimpleNamespace

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(API, "modules"))

DSN = os.environ.get("SITE_TASKS_TEST_PG_DSN") or os.environ.get("ASK_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="SITE_TASKS_TEST_PG_DSN not set (needs a throwaway Postgres)")

Q = {"slug": "open", "number": 24}
Q2 = {"slug": "other", "number": 25}


def _routers():
    from routers import person_notices as pnr
    from routers import site_questions as sq
    return pnr, sq


def _sr():
    return _routers()[1].sr


async def _fresh():
    import asyncpg
    c = await asyncpg.connect(DSN)
    await c.execute("DROP TABLE IF EXISTS project_site_reply, project_site_recommendation, recommendation_optout, "
                    "project_site_reminder_stop")
    pnr, sq = _routers()
    sq.sr._ready = False
    sq.rp._ready = False
    return c


async def _state(c, rid):
    r = await c.fetchrow("SELECT state, held_reason FROM project_site_recommendation WHERE id = $1", rid)
    return (r["state"], r["held_reason"])


def _machine(monkeypatch, *mods):
    async def ok(_request):
        return None

    async def conn():
        import asyncpg
        return await asyncpg.connect(DSN)
    for m in mods:
        monkeypatch.setattr(m, "require_editor", ok)
    monkeypatch.setattr(mods[0].psr, "_conn", conn)


# ── M4 ───────────────────────────────────────────────────────────────────────

def test_an_opt_out_holds_a_suggestion_already_waiting_on_the_weekly_limit():
    sr = _sr()

    async def run():
        c = await _fresh()
        try:
            a = await sr.recommend(c, "p", Q, "jordan@example.org", None, None, 5, "sam@example.org")
            await sr.mark_sent(c, (await sr.due(c))[0]["ids"], True)                 # day 0: mailed
            b = await sr.recommend(c, "p", Q2, "jordan@example.org", None, None, 6, "val@example.org")
            assert await sr.due(c) == [] and await _state(c, b["id"]) == ("held", "weekly")   # day 1: waits
            await sr.opt_out(c, "jordan@example.org", "link")                          # day 2: stop
            assert await _state(c, b["id"]) == ("held", "optout")
            await c.execute("UPDATE project_site_recommendation SET sent_at = now() - interval '8 days' WHERE id = $1", a["id"])
            assert await sr.due(c) == [], "day 7: never mailed"
        finally:
            await c.close()
    asyncio.run(run())


def test_the_sender_asks_the_opt_out_and_stop_lists_again_when_it_sends():
    sr = _sr()

    async def run():
        c = await _fresh()
        try:
            await c.execute("CREATE TABLE project_site_reminder_stop (project text, email text)")
            a = await sr.recommend(c, "p", Q, "kim@example.org", None, None, 5, "sam@example.org")
            b = await sr.recommend(c, "p", Q, "lee@example.org", None, None, 6, "val@example.org")
            d = await sr.recommend(c, "q", Q, "lee@example.org", None, None, 7, "kai@example.org")
            # stops that reach the lists without passing through opt_out()'s own UPDATE
            await c.execute("INSERT INTO recommendation_optout (email_hash, source) VALUES ($1, 'complaint')",
                            sr.email_hash("kim@example.org"))
            await c.execute("INSERT INTO project_site_reminder_stop VALUES ('p', 'lee@example.org')")
            due = await sr.due(c)
            assert [e["ids"] for e in due] == [[d["id"]]], "only the project lee did not stop"
            assert await _state(c, a["id"]) == ("held", "optout")
            assert await _state(c, b["id"]) == ("held", "stopped")
        finally:
            await c.close()
    asyncio.run(run())


# ── M6 ───────────────────────────────────────────────────────────────────────

def test_a_bounce_or_complaint_stops_every_purpose_and_a_link_opt_out_only_suggestions():
    sr = _sr()

    async def run():
        c = await _fresh()
        try:
            assert await sr.stops(c, "jo@example.org", "notice") is None
            await sr.opt_out(c, "jo@example.org", "link")
            assert await sr.stops(c, "jo@example.org", "notice") is None, "a link opt-out is about suggestions"
            assert await sr.stops(c, "jo@example.org", "suggestion") == "optout"
            await sr.opt_out(c, "jo@example.org", "bounce")
            assert await sr.stops(c, "Jo@Example.org", "notice") == "bounce", "a later bounce replaces the link's source"
            await sr.opt_out(c, "jo@example.org", "link")
            assert await sr.stops(c, "jo@example.org", "notice") == "bounce", "and a later link never weakens it"
            await sr.opt_out(c, "pat@example.org", "complaint")
            assert await sr.stops(c, "pat@example.org", "suggestion") == "complaint"
            with pytest.raises(ValueError):
                await sr.stops(c, "pat@example.org", "newsletter")
        finally:
            await c.close()
    asyncio.run(run())


def test_the_notices_sender_leaves_out_a_person_whose_address_bounced(monkeypatch):
    pnr, sq = _routers()
    _machine(monkeypatch, pnr)
    people = {11: SimpleNamespace(id=11, email="ok@example.org", name="Ok", grants=[]),
              12: SimpleNamespace(id=12, email="gone@example.org", name="Gone", grants=[])}

    async def due(conn, mode):
        return {11: [{"id": 1, "project": "p"}], 12: [{"id": 2, "project": "p"}]}

    async def person_by_id(pid):
        return people[pid]

    async def site_view(project, person, cache):
        return None                                    # the site is gone for them: the notice is withheld
    monkeypatch.setattr(pnr.pn, "due", due)
    monkeypatch.setattr(pnr.useridentity, "person_by_id", person_by_id)
    monkeypatch.setattr(pnr, "_site_view", site_view)

    async def run():
        c = await _fresh()
        try:
            await sq.sr.opt_out(c, "gone@example.org", "bounce")
        finally:
            await c.close()
        return await pnr.notices_due(SimpleNamespace(), SimpleNamespace(headers={}), "digest")
    out = asyncio.run(run())
    assert out["withheld"] == [1], "person 12 is neither mailed nor marked: their address bounced"
    assert out["people"] == []


# ── M7 ───────────────────────────────────────────────────────────────────────

def test_parallel_suggestions_from_one_person_cannot_pass_their_daily_cap():
    sr = _sr()

    async def run():
        import asyncpg
        c = await _fresh()
        await sr.ensure_schema(c)
        conns = [await asyncpg.connect(DSN) for _ in range(8)]
        try:
            async def one(i, conn):
                try:
                    await sr.recommend(conn, "p", {"slug": f"q{i}", "number": i + 1}, f"x{i}@example.org", None, None,
                                       5, "sam@example.org")
                    return True
                except sr.OverCap:
                    return False
            made = await asyncio.gather(*[one(i, k) for i, k in enumerate(conns)])
            assert sum(made) == sr.PER_DAY
            assert await c.fetchval("SELECT count(*) FROM project_site_recommendation WHERE recommender_id = 5") == sr.PER_DAY
        finally:
            for k in conns:
                await k.close()
            await c.close()
    asyncio.run(run())


# ── M3 ───────────────────────────────────────────────────────────────────────

MSG = {"message_id": "<m1@example.org>", "from": "Jordan <jordan@example.org>", "to": ["nobody@example.org"],
       "cc": [], "headers": {}, "text": "Two deployments.", "html": ""}


def test_a_reply_delivered_twice_is_held_once_and_receipted_once(monkeypatch):
    pnr, sq = _routers()
    _machine(monkeypatch, sq)

    async def run():
        c = await _fresh()
        await c.close()
        first = await sq.reply_received(SimpleNamespace(), dict(MSG))
        again = await sq.reply_received(SimpleNamespace(), dict(MSG))
        return first, again
    first, again = asyncio.run(run())
    assert first["action"] == "hold"
    assert again["action"] == "duplicate" and again["receipt"] is None


def test_a_redelivered_reply_that_overlaps_the_first_post_is_posted_once(monkeypatch):
    pnr, sq = _routers()
    _machine(monkeypatch, sq)
    posts = []

    async def slow_post(conn, rec, pid, email, answer):
        posts.append(pid)
        await asyncio.sleep(0.3)
        return {"comment_id": 900 + len(posts), "site": "P"}
    monkeypatch.setattr(sq, "_post_answer", slow_post)

    async def run():
        c = await _fresh()
        try:
            rid = (await sq.sr.recommend(c, "p", Q, "jordan@example.org", None, None, 5, "sam@example.org"))["id"]
            await sq.rp.ensure_schema(c)
        finally:
            await c.close()
        body = {"recommendation_id": rid, "person_id": 3, "answer": "Two deployments.", "message_id": "<m1@example.org>"}
        return await asyncio.gather(sq.reply_post(SimpleNamespace(), dict(body)), sq.reply_post(SimpleNamespace(), dict(body)))
    a, b = asyncio.run(run())
    assert len(posts) == 1, "one answer for one message"
    assert sorted([a["action"], b["action"]]) == ["duplicate", "posted"]


# ── M7: held rows come back by themselves (owner, 2026-11-20) ────────────────

def _ids(due):
    return [i for e in due for i in e["ids"]]


def test_rows_held_by_the_project_cap_go_in_a_later_days_batch_before_newer_ones():
    sr = _sr()

    async def run():
        c = await _fresh()
        try:
            mk = lambda i: sr.recommend(c, "p", {"slug": f"q{i}", "number": i + 1}, f"x{i}@example.org", None, None,
                                        100 + i, f"by{i}@example.org")
            first = [(await mk(i))["id"] for i in range(sr.PROJECT_PER_DAY + 2)]
            await sr.mark_sent(c, _ids(await sr.due(c, limit=100)), True)
            held = first[-2:]
            assert [await _state(c, i) for i in held] == [("held", "project_cap")] * 2
            assert await sr.due(c, limit=100) == [], "still today: the cap holds"
            newer = [(await mk(i))["id"] for i in range(50, 50 + sr.PROJECT_PER_DAY)]
            await c.execute("UPDATE project_site_recommendation SET sent_at = now() - interval '2 days' WHERE sent_at IS NOT NULL")
            sent = _ids(await sr.due(c, limit=100))
            assert len(sent) == sr.PROJECT_PER_DAY and set(held) <= set(sent), "the held two go first"
            assert not set(newer[-2:]) & set(sent), "the two newest wait instead"
            assert [await _state(c, i) for i in newer[-2:]] == [("held", "project_cap")] * 2
        finally:
            await c.close()
    asyncio.run(run())


def test_a_failed_send_is_tried_again_a_day_later_three_tries_in_all_and_asks_the_lists_again():
    sr = _sr()

    async def run():
        c = await _fresh()
        try:
            a = (await sr.recommend(c, "p", Q, "jordan@example.org", None, None, 5, "sam@example.org"))["id"]
            age = "UPDATE project_site_recommendation SET state_at = now() - interval '25 hours' WHERE id = $1"
            for n in range(1, sr.SEND_ATTEMPTS + 1):
                assert _ids(await sr.due(c)) == [a]
                await sr.mark_sent(c, [a], False)
                assert await _state(c, a) == ("held", "send_failed")
                assert await c.fetchval("SELECT attempts FROM project_site_recommendation WHERE id = $1", a) == n
                assert await sr.due(c) == [], "not again within a day"
                await c.execute(age, a)
            assert await sr.due(c) == [], "after the last try it stays held"
            # a retry asks the opt-out list again
            b = (await sr.recommend(c, "p", Q, "kim@example.org", None, None, 6, "val@example.org"))["id"]
            await sr.due(c)
            await sr.mark_sent(c, [b], False)
            await c.execute(age, b)
            await c.execute("INSERT INTO recommendation_optout (email_hash, source) VALUES ($1, 'bounce')",
                            sr.email_hash("kim@example.org"))
            assert await sr.due(c) == [] and await _state(c, b) == ("held", "optout")
        finally:
            await c.close()
    asyncio.run(run())


@pytest.mark.parametrize("reason", ["project_cap", "send_failed", "not_public"])
def test_a_held_suggestion_older_than_thirty_days_is_never_picked_up_again(reason):
    sr = _sr()

    async def run():
        c = await _fresh()
        try:
            young = (await sr.recommend(c, "p", Q, "young@example.org", None, None, 5, "sam@example.org"))["id"]
            old = (await sr.recommend(c, "p", Q2, "old@example.org", None, None, 6, "val@example.org"))["id"]
            await c.execute("UPDATE project_site_recommendation SET state = 'held', held_reason = $1, attempts = 1, "
                            "state_at = now() - interval '2 days' WHERE id = ANY($2::bigint[])", reason, [young, old])
            await c.execute("UPDATE project_site_recommendation SET created_at = now() - interval '31 days' WHERE id = $1", old)
            assert _ids(await sr.due(c)) == [young], "within 30 days: tried again; older: never"
            assert await _state(c, old) == ("held", reason), "the stale one stays held as it was"
        finally:
            await c.close()
    asyncio.run(run())


def test_a_retry_never_sends_a_question_the_address_already_got():
    sr = _sr()

    async def run():
        c = await _fresh()
        try:
            a = (await sr.recommend(c, "p", Q, "jordan@example.org", None, None, 5, "sam@example.org"))["id"]
            b = (await sr.recommend(c, "p", Q, "jordan@example.org", None, None, 6, "val@example.org"))["id"]
            await c.execute("UPDATE project_site_recommendation SET state = 'held', held_reason = 'send_failed', "
                            "state_at = now() - interval '2 days' WHERE id = $1", b)
            await c.execute("UPDATE project_site_recommendation SET state = 'sent', sent_at = now() - interval '8 days' WHERE id = $1", a)
            assert await sr.due(c) == []
            assert await _state(c, b) == ("held", "cap_address_question")
        finally:
            await c.close()
    asyncio.run(run())


def test_a_suggestion_held_as_not_public_is_sent_once_its_question_is_public_again_within_thirty_days(monkeypatch):
    pnr, sq = _routers()
    _machine(monkeypatch, sq)
    public = {"on": False}

    async def email_question(conn, project, number, cache):
        return {"number": number, "site": "P", "text": "Q?"} if public["on"] else None

    async def credits(ids):
        return {}
    monkeypatch.setattr(sq, "_email_question", email_question)
    monkeypatch.setattr(sq, "_credits", credits)
    age = "UPDATE project_site_recommendation SET state_at = now() - interval '2 hours' WHERE id = $1"
    call = lambda: sq.recommendations_due(SimpleNamespace(), SimpleNamespace(headers={}))

    async def run():
        c = await _fresh()
        try:
            a = (await sq.sr.recommend(c, "p", Q, "jordan@example.org", None, None, 5, "sam@example.org"))["id"]
            old = (await sq.sr.recommend(c, "p", Q2, "pat@example.org", None, None, 6, "val@example.org"))["id"]
            assert (await call())["people"] == []
            assert await _state(c, a) == ("held", "not_public") and await _state(c, old) == ("held", "not_public")
            await c.execute(age, a)
            assert (await call())["people"] == []
            assert await _state(c, a) == ("held", "not_public"), "still not public: still held"
            await c.execute(age, a)
            await c.execute(age, old)
            await c.execute("UPDATE project_site_recommendation SET created_at = now() - interval '31 days' WHERE id = $1", old)
            public["on"] = True
            out = (await call())["people"]
            assert [i["id"] for p in out for i in p["items"]] == [a], "public again: sent; past its 30 days: never"
            assert await _state(c, old) == ("held", "not_public")
        finally:
            await c.close()
    asyncio.run(run())
