"""The questions flow's lows from review 2026-11-20 (L3–L6), each pinned by running the code.

L3: a held reply approved twice at once is posted once. L4: a held reply says whether its sender
passed DMARC, whatever it is held for (a hold after decide() said "post" is a verified one). L5: a
suggestion's capped holds stop at HOLD_LIMIT with no receipt; mail to an unknown reply address keeps
no body and goes after UNKNOWN_DAYS. L6: My Questions' lists read each project once, not each row.
The ones marked @pg need a throwaway Postgres (SITE_TASKS_TEST_PG_DSN or ASK_TEST_PG_DSN).
"""
import asyncio
import os
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Response

import routers.site_questions as sq

rp, sr, sc = sq.rp, sq.sr, sq.sc
PASS = {"Authentication-Results": "mx.resend.com; spf=pass; dkim=pass header.d=example.org; "
                                  "dmarc=pass (p=REJECT) header.from=example.org"}
FAIL = {"Authentication-Results": "mx.resend.com; spf=fail; dmarc=fail (p=NONE) header.from=example.org"}
REC = {"id": 7, "project": "p", "slug": "open", "number": 24, "email": "jordan@example.org", "state": "sent", "live": True}


def _msg(sender, headers=PASS, text="Two deployments."):
    return {"from": f"Jordan <{sender}>", "to": ["q24.x@reply.databook.nyc"], "headers": headers, "text": text}


# ── L5: the capped holds (pure) ──────────────────────────────────────────────

@pytest.mark.parametrize("rec,msg,public", [
    ({**REC, "state": "revoked"}, _msg("jordan@example.org"), True),
    (REC, _msg("jordan@example.org"), False),
    ({**REC, "live": False}, _msg("jordan@example.org"), True),
    (REC, _msg("jordan@example.org", FAIL), True),
])
def test_past_the_hold_limit_a_capped_reply_is_dropped_with_no_receipt(rec, msg, public):
    under = rp.decide(msg, {**rec, "held_so_far": rp.HOLD_LIMIT - 1}, public, 0)
    assert under["action"] == "hold" and under["receipt"] is not None
    over = rp.decide(msg, {**rec, "held_so_far": rp.HOLD_LIMIT}, public, 0)
    assert (over["action"], over["receipt"], over["receipt_to"]) == ("drop", None, None)


def test_the_hold_limit_never_stops_a_good_reply_or_changes_the_forward_limit():
    assert rp.decide(_msg("jordan@example.org"), {**REC, "held_so_far": 99}, True, 0)["action"] == "post"
    assert rp.decide(_msg("pat@example.org"), {**REC, "held_so_far": 99}, True, 0)["action"] == "hold"
    assert rp.decide(_msg("pat@example.org"), REC, True, rp.FORWARD_LIMIT)["action"] == "drop"


# ── L6: one read per project, not per row ────────────────────────────────────

def test_a_list_of_rows_reads_each_project_once(monkeypatch):
    calls = {"live": 0, "tasks": 0, "hidden": 0, "fetch": 0}

    async def live(project, member):
        calls["live"] += 1
        return None, {"project": {"name": "Site"}, "addressees": {}}

    async def tasks_of(conn, project):
        calls["tasks"] += 1
        return [{"number": 1, "status": "open", "title": "T", "outcome_url": None}]

    async def hidden(conn, project, tasks):
        calls["hidden"] += 1
        return frozenset()

    async def noop(conn):
        return None

    class Conn:
        async def fetch(self, sql, *a):
            calls["fetch"] += 1
            return [{"target_id": "q1", "n": 3}]

        async def fetchval(self, sql, *a):
            calls["fetch"] += 1
            return 3 if "q1" in a else 0

    monkeypatch.setattr(sq.psr, "_live", live)
    monkeypatch.setattr(sq, "_public_question", lambda p, m, n: {"number": int(n), "slug": f"q{int(n)}", "body": "B", "to": []})
    monkeypatch.setattr(sq.ps, "for_viewer", lambda *a, **k: {"manifest": {}})
    monkeypatch.setattr(sq.st, "enabled", lambda m: True)
    monkeypatch.setattr(sq.st, "tasks_of", tasks_of)
    monkeypatch.setattr(sq.st, "hidden_comments", hidden)
    monkeypatch.setattr(sq.st, "visible", lambda *a: True)
    monkeypatch.setattr(sq.st, "waiting_slugs", lambda t: ["q1"])
    monkeypatch.setattr(sq.st, "question_slugs", lambda t: [])
    monkeypatch.setattr(sq.st, "affects", lambda *a: None)
    monkeypatch.setattr(sq.sc, "ensure_schema", noop)

    async def run():
        cache, conn = {}, Conn()
        return [await sq._email_question(conn, "p", 1 + (i % 2), cache) for i in range(200)]

    out = asyncio.run(run())
    assert out[0]["answers"] == 3 and out[0]["moves"][0]["ref"] == "T1" and out[1]["answers"] == 0
    assert out[1]["moves"] == [], "a question's own tasks, from the project's one read"
    assert calls == {"live": 1, "tasks": 1, "hidden": 1, "fetch": 1}, calls


# ── against a throwaway Postgres ─────────────────────────────────────────────

DSN = os.environ.get("SITE_TASKS_TEST_PG_DSN") or os.environ.get("ASK_TEST_PG_DSN")
pg = pytest.mark.skipif(not DSN, reason="SITE_TASKS_TEST_PG_DSN not set (needs a throwaway Postgres)")


async def _fresh():
    import asyncpg
    c = await asyncpg.connect(DSN)
    await c.execute("DROP TABLE IF EXISTS project_site_reply, project_site_recommendation, recommendation_optout, project_site_comment")
    await c.execute("DO $$ BEGIN CREATE ROLE databook_mcp; EXCEPTION WHEN duplicate_object THEN NULL; END $$")
    rp._ready = sr._ready = sc._ready = False
    return c


async def _connect():
    import asyncpg
    return await asyncpg.connect(DSN)


async def _suggestion(c):
    a = await sr.recommend(c, "p", {"slug": "open", "number": 24}, "jordan@example.org", None, None, 5, "sam@example.org")
    reply = (await sr.due(c))[0]["items"][0]["reply_token"]
    await sr.mark_sent(c, [a["id"]], True)
    return a["id"], reply


@pg
def test_a_held_reply_approved_twice_at_once_is_posted_once(monkeypatch):
    posts = []

    async def post_answer(conn, rec, pid, email, answer):
        posts.append(pid)
        await asyncio.sleep(0.3)            # the window two approvals used to share
        return {"comment_id": 100 + len(posts), "site": "Site"}

    async def gate(request, kind):
        return None, SimpleNamespace(id=9, email="manager@example.org")

    monkeypatch.setattr(sq, "gate", gate)
    monkeypatch.setattr(sq.ps, "project_access", lambda person, project: {"manager": True, "member": True})
    monkeypatch.setattr(sq.psr, "_conn", _connect)
    monkeypatch.setattr(sq, "_post_answer", post_answer)

    async def run():
        c = await _fresh()
        try:
            rid, reply = await _suggestion(c)
            rec = await rp.find(c, 24, reply)
            msg = {**_msg("pat@example.org"), "message_id": "<m1@example.org>"}
            held = await rp.hold(c, rec, rp.decide(msg, rec, True, 0), msg)

            async def approve():
                try:
                    return await sq.reply_decide("p", held, "approve", SimpleNamespace(state=SimpleNamespace()), Response(),
                                                 {"person_id": 31})
                except HTTPException as e:
                    return e.status_code

            out = await asyncio.gather(approve(), approve())
            assert posts == [31], f"posted {len(posts)} times"
            assert sorted(o if isinstance(o, int) else 200 for o in out) == [200, 409]
            assert await c.fetchval("SELECT state FROM project_site_reply WHERE id = $1", held) == "approved"
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_a_reply_held_after_it_was_cleared_to_post_is_held_as_verified(monkeypatch):
    async def editor(request):
        return None

    async def limited(conn, rec, pid, email, answer):
        raise sc.RateLimited()

    monkeypatch.setattr(sq, "require_editor", editor)
    monkeypatch.setattr(sq.psr, "_conn", _connect)
    monkeypatch.setattr(sq, "_post_answer", limited)

    async def run():
        c = await _fresh()
        try:
            rid, _ = await _suggestion(c)
            out = await sq.reply_post(SimpleNamespace(state=SimpleNamespace()),
                                      {"person_id": 31, "answer": "Two.", "recommendation_id": rid, "message_id": "<m2@example.org>"})
            assert out["reason"] == "limit"
            assert await c.fetchval("SELECT dmarc FROM project_site_reply WHERE message_id = '<m2@example.org>'") is True
            held = await rp.held(c, "p")
            assert [(h["reason"], h["dmarc"]) for h in held] == [("limit", True)]
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_holds_are_counted_per_suggestion_and_unknown_mail_keeps_no_body_and_goes():
    async def run():
        c = await _fresh()
        try:
            rid, reply = await _suggestion(c)
            for i in range(rp.HOLD_LIMIT):
                rec = await rp.find(c, 24, reply)
                assert rec["held_so_far"] == i
                msg = {**_msg("jordan@example.org", FAIL), "message_id": f"<d{i}@example.org>"}
                d = rp.decide(msg, rec, True, 0)
                assert (d["action"], d["reason"]) == ("hold", "dmarc")
                await rp.hold(c, rec, d, msg)
            rec = await rp.find(c, 24, reply)
            assert rp.decide(_msg("jordan@example.org", FAIL), rec, True, 0)["action"] == "drop"

            msg = {**_msg("anyone@example.org", text="A long body " * 500), "message_id": "<u1@example.org>"}
            d = rp.decide(msg, None, False, 0)
            assert d["reason"] == "unknown"
            uid = await rp.hold(c, None, d, msg)
            row = await c.fetchrow("SELECT answer, body_text FROM project_site_reply WHERE id = $1", uid)
            assert (row["answer"], row["body_text"]) == (None, None), "no reader, so no body"
            await c.execute("UPDATE project_site_reply SET created_at = now() - make_interval(days => $1 + 1) WHERE id = $2",
                            rp.UNKNOWN_DAYS, uid)
            await rp.hold(c, None, d, {**msg, "message_id": "<u2@example.org>"})
            assert not await c.fetchval("SELECT 1 FROM project_site_reply WHERE id = $1", uid), "gone after UNKNOWN_DAYS"
            assert await c.fetchval("SELECT count(*) FROM project_site_reply WHERE reason = 'dmarc'") == rp.HOLD_LIMIT, \
                "only unknown mail is deleted"
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_an_unverified_reply_not_from_the_address_we_wrote_to_is_never_approved(monkeypatch):
    """Owner, 2026-11-20 (L4, option a): declined only. A verified forwarded reply, or an unverified one
    from the address we wrote to, approves as before."""
    posts = []

    async def post_answer(conn, rec, pid, email, answer):
        posts.append(email)
        return {"comment_id": 100 + len(posts), "site": "Site"}

    async def gate(request, kind):
        return None, SimpleNamespace(id=9, email="manager@example.org")

    monkeypatch.setattr(sq, "gate", gate)
    monkeypatch.setattr(sq.ps, "project_access", lambda person, project: {"manager": True, "member": True})
    monkeypatch.setattr(sq.psr, "_conn", _connect)
    monkeypatch.setattr(sq, "_post_answer", post_answer)

    async def run():
        c = await _fresh()
        try:
            _, reply = await _suggestion(c)
            rec = await rp.find(c, 24, reply)
            ids = {}
            for key, sender, headers in (("forged", "mayor@example.org", FAIL), ("forwarded", "pat@example.org", PASS),
                                         ("own", "jordan@example.org", FAIL)):
                msg = {**_msg(sender, headers), "message_id": f"<{key}@example.org>"}
                ids[key] = await rp.hold(c, rec, rp.decide(msg, rec, True, 0), msg)

            async def approve(rid):
                try:
                    return await sq.reply_decide("p", rid, "approve", SimpleNamespace(state=SimpleNamespace()), Response(),
                                                 {"person_id": 31})
                except HTTPException as e:
                    return e

            refused = await approve(ids["forged"])
            assert isinstance(refused, HTTPException) and refused.status_code == 409 and "could not be verified" in refused.detail
            assert posts == [] and await c.fetchval("SELECT state FROM project_site_reply WHERE id = $1", ids["forged"]) == "held"
            assert not isinstance(await approve(ids["forwarded"]), HTTPException)
            assert not isinstance(await approve(ids["own"]), HTTPException)
            assert posts == ["pat@example.org", "jordan@example.org"]
            declined = await sq.reply_decide("p", ids["forged"], "decline", SimpleNamespace(state=SimpleNamespace()), Response(), {})
            assert declined["to"] is None, "never written back to"
        finally:
            await c.close()
    asyncio.run(run())
