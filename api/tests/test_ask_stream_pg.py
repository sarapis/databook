"""The one-chat view's SQL against a REAL Postgres (docs/ONE-CHAT-PLAN.md S0): which topic a
question joins, what the stream lists, "Same topic as before", and the Basic/Advanced view.

Runs only when ASK_TEST_PG_DSN names a throwaway database, with test_ask_sql_pg.py's harness
(loaded by path). Fictional data only.
"""
import asyncio
import datetime
import importlib.util
import json
import os

import pytest

asyncpg = pytest.importorskip("asyncpg")
DSN = os.environ.get("ASK_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="ASK_TEST_PG_DSN not set (needs a throwaway Postgres)")

_spec = importlib.util.spec_from_file_location(
    "ask_sql_pg_harness", os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_ask_sql_pg.py"))
H = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(H)

from routers import ask_stream  # noqa: E402

KEY = H.KEY
A, B, C = "A" * 22, "B" * 22, "C" * 22


def _run(fn):
    """The harness's throwaway schema, plus this file's tables, with ask_stream on the same pool."""
    async def body(pool):
        await pool.execute("DROP TABLE IF EXISTS ask_view")

        async def go(a):
            # Who a person is (ask._person_by_id) comes from the shared harness (H.GRANTS: an
            # admin, a member of every project, unless a test says otherwise), with the real
            # membership rules: a stand-in here once overrode it with no grants (#1454 + #1456).
            orig = (ask_stream.PostgresModelAsync, ask_stream.psr._conn)
            ask_stream.PostgresModelAsync = H._pm(pool)
            ask_stream.psr._conn = lambda: asyncpg.connect(DSN)
            await pool.execute(a.DDL)
            try:
                return await fn(a, pool)
            finally:
                ask_stream.PostgresModelAsync, ask_stream.psr._conn = orig
        try:
            return await H._with_pm(pool, go)
        finally:
            await pool.execute("DROP TABLE IF EXISTS ask_view")
    os.environ["ASK_AGENT_KEY"] = KEY
    H.run(body)


async def _topic(a, pool, cid, pid=7, q="Which DCAS contracts end soonest?", idle_h=0.0, **cols):
    assert await a._save_turn(pid, H._conv(a, cid, 1, q, [{"role": "user", "parts": [{"text": q}]}]), None,
                              project=cols.pop("project", None))
    sets = ["updated_at = now() - make_interval(secs => $2)"] + [f"{k} = ${i + 3}" for i, k in enumerate(cols)]
    await pool.execute(f"UPDATE ask_conversation SET {', '.join(sets)} WHERE id = $1", cid, idle_h * 3600,
                       *cols.values())


async def _stream_ticket(pool, token, pid=7, mode="stream", models=None):
    await pool.execute("INSERT INTO ask_ticket (token_hash, person_id, expires_at, topic_mode, models) "
                       "VALUES ($1, $2, now() + interval '2 minutes', $3, $4::text[])",
                       H.ask.ticket_hash(token), pid, mode, models)


def test_a_stream_question_joins_the_latest_databook_topic_within_the_hour_and_is_checked_after_it():
    async def go(a, pool):
        await _topic(a, pool, A, idle_h=0.2)
        # Newer, but never the stream's: a project chat, an archived chat, an artifact's thread,
        # and another person's topic.
        await _topic(a, pool, "P" * 22, project="sample-project")
        await _topic(a, pool, "R" * 22, archived_at=datetime.datetime.now(datetime.timezone.utc))
        await _topic(a, pool, "T" * 22, artifact_id="x" * 16)
        await _topic(a, pool, "O" * 22, pid=8)

        await _stream_ticket(pool, "h" * 40)
        out = await a.redeem(a.RedeemIn(ticket="h" * 40, conversation_id="O" * 22, model="gemini"), KEY)
        assert out["topic"] == "hour" and out["conversation"]["id"] == A, "the api's pick, not the page's"
        assert out["model"] == "default" and "topic_check" not in out

        await pool.execute("UPDATE ask_conversation SET updated_at = now() - interval '2 hours' WHERE id = $1", A)
        await _stream_ticket(pool, "c" * 40)
        out = await a.redeem(a.RedeemIn(ticket="c" * 40), KEY)
        assert out["topic"] == "check" and out["conversation"]["id"] == A
        assert out["topic_check"] == {"title": "Which DCAS contracts end soonest?",
                                      "question": "Which DCAS contracts end soonest?", "answer": "answer 1"}

        await _stream_ticket(pool, "f" * 40, mode="fresh")
        out = await a.redeem(a.RedeemIn(ticket="f" * 40, conversation_id=A), KEY)
        assert out["topic"] == "fresh" and out["conversation"] is None

        await _stream_ticket(pool, "n" * 40, pid=9)
        out = await a.redeem(a.RedeemIn(ticket="n" * 40), KEY)
        assert out["topic"] == "first" and out["conversation"] is None, "nothing yet: a first topic"

        # A topic on a model this person may no longer use: a new topic, never a refusal.
        await pool.execute("UPDATE ask_conversation SET model = 'gemini', updated_at = now() WHERE id = $1", A)
        await _stream_ticket(pool, "g" * 40, models=["default"])
        out = await a.redeem(a.RedeemIn(ticket="g" * 40), KEY)
        assert out["topic"] == "first" and out["conversation"] is None

        # The list view's tickets are untouched: no topic, the chat the page named.
        await H._ticket(pool, "l" * 40, 7)
        out = await a.redeem(a.RedeemIn(ticket="l" * 40, conversation_id="P" * 22), KEY)
        assert "topic" not in out and out["conversation"]["id"] == "P" * 22
    _run(go)


def test_the_stream_lists_only_the_persons_databook_topics_oldest_first():
    async def go(a, pool):
        await _topic(a, pool, A, idle_h=3)
        await _topic(a, pool, B, idle_h=1)
        await _topic(a, pool, "P" * 22, project="sample-project")
        await _topic(a, pool, "O" * 22, pid=8)
        H._as(a, 7)
        body = H._body(await ask_stream.stream(H._Req()))
        assert [t["id"] for t in body["topics"]] == [A, B] and body["more"] is False
        assert body["topics"][0]["transcript"][0]["question"] == "Which DCAS contracts end soonest?"
    _run(go)


def test_same_topic_as_before_folds_a_topic_into_the_one_before_it_with_everything_that_names_its_turns():
    async def go(a, pool):
        await _topic(a, pool, A, idle_h=3)
        assert await a._save_turn(7, H._conv(a, A, 2, "And the next?", [{"role": "user", "parts": [{"text": "x"}]}]), None)
        await pool.execute("UPDATE ask_conversation SET updated_at = now() - interval '3 hours' WHERE id = $1", A)
        await _topic(a, pool, B, q="What about their budget?", idle_h=0)
        rec = await pool.fetchval("INSERT INTO answer_record (question, answer, model, tools, evidence, client, "
                                  "person_id, conversation_id, turn) VALUES ('q', 'a', 'm', '[]', '[]', 'ask', 7, $1, 1) "
                                  "RETURNING id", B)
        conn = await asyncpg.connect(DSN)
        try:
            await H._real("askfeedback").ensure(conn)
            await H._real("askartifacts").ensure(conn)
        finally:
            await conn.close()
        await pool.execute("INSERT INTO ask_feedback (person_id, kind, conversation_id, turn, rating, snapshot) "
                           "VALUES (7, 'turn', $1, 1, 'up', '{}'::jsonb)", B)
        art = "a" * 16
        await pool.execute("INSERT INTO ask_artifact (id, owner_person_id, kind, title, origin_conversation, origin_turn) "
                           "VALUES ($1, 7, 'table', 'Sample', $2, 1)", art, B)

        H._as(a, 8)
        with pytest.raises(Exception) as e:
            await ask_stream.join(H._Req(), B)
        assert e.value.status_code == 404, "someone else's topic reads as missing"
        H._as(a, 7)
        with pytest.raises(Exception) as e:
            await ask_stream.join(H._Req(), A)
        assert e.value.status_code == 409, "the first topic has nothing before it"

        out = H._body(await ask_stream.join(H._Req(), B))
        assert out == {"joined_into": A, "turns": 3}
        row = await pool.fetchrow("SELECT turns, transcript, history FROM ask_conversation WHERE id = $1", A)
        tr = json.loads(row["transcript"])
        assert row["turns"] == 3 and [e["turn"] for e in tr] == [1, 2, 3]
        assert tr[2]["question"] == "What about their budget?"
        assert [h["parts"][0]["text"] for h in json.loads(row["history"])][-1] == "What about their budget?"
        assert await pool.fetchval("SELECT count(*) FROM ask_conversation WHERE id = $1", B) == 0
        assert tuple(await pool.fetchrow("SELECT conversation_id, turn FROM answer_record WHERE id = $1", rec)) == (A, 3)
        assert tuple(await pool.fetchrow("SELECT conversation_id, turn FROM ask_feedback WHERE person_id = 7")) == (A, 3)
        assert tuple(await pool.fetchrow("SELECT origin_conversation, origin_turn FROM ask_artifact WHERE id = $1",
                                         art)) == (A, 3)

        # Different models: refused, nothing changed.
        await _topic(a, pool, C, q="Something else", idle_h=0)
        await pool.execute("UPDATE ask_conversation SET model = 'gemini' WHERE id = $1", C)
        with pytest.raises(Exception) as e:
            await ask_stream.join(H._Req(), C)
        assert e.value.status_code == 409
        assert await pool.fetchval("SELECT turns FROM ask_conversation WHERE id = $1", A) == 3
    _run(go)


def test_a_mixed_provider_history_keeps_the_later_topics_own():
    gem = [{"role": "user", "parts": [{"text": "q"}]}]
    oai = [{"role": "user", "content": "q"}]
    assert ask_stream.joined_history(gem, gem) == gem + gem
    assert ask_stream.joined_history(gem, oai) == oai and ask_stream.joined_history(oai, gem) == gem
    assert ask_stream.joined_history(None, oai) == oai


def test_the_view_defaults_to_advanced_only_for_people_who_chatted_before_it_existed_and_a_choice_sticks(monkeypatch):
    monkeypatch.setattr(ask_stream, "VIEW_CUTOVER",
                        datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1))

    async def go(a, pool):
        await _topic(a, pool, A)
        await pool.execute("UPDATE ask_conversation SET created_at = '2026-11-01' WHERE id = $1", A)
        await _topic(a, pool, B, pid=8)
        H._as(a, 7)
        assert H._body(await ask_stream.get_view(H._Req())) == {"view": "advanced", "chosen": False}
        H._as(a, 8)
        assert H._body(await ask_stream.get_view(H._Req())) == {"view": "basic", "chosen": False}
        assert H._body(await ask_stream.set_view(H._Req(), ask_stream.ViewIn(view="advanced")))["view"] == "advanced"
        assert H._body(await ask_stream.get_view(H._Req())) == {"view": "advanced", "chosen": True}
        H._as(a, 9)
        assert H._body(await ask_stream.get_view(H._Req()))["view"] == "basic"
    _run(go)
