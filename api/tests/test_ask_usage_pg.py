"""routers/ask_usage.py's SQL against a REAL Postgres: the totals, and who is left out of them.

The health-check probe (person 999001) and the test ids (999000 and up) are counted on their
own lines and never in real use; a signed-out public question is counted once though it sits on
two ask_public_usage rows (its device's and its IP's); a refused turn's question is found in
the transcript, where alone it is kept; one person's drill-in reads every turn with its cost.

Runs only when ASK_TEST_PG_DSN names a throwaway database (CI sets it; see test_ask_sql_pg.py).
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

import routers.answers as answers  # noqa: E402
import routers.ask as ask  # noqa: E402
import routers.ask_usage as au  # noqa: E402

TODAY = datetime.date(2026, 12, 2)
TABLES = "ask_feedback, ask_ticket, ask_usage, ask_public_usage, ask_conversation, ask_model_grant, ask_view, answer_record, pinned_object"


def _askfeedback():
    spec = importlib.util.spec_from_file_location("askfeedback_real_usage", os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules", "askfeedback.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


SEED = """
-- the signed-in chat: two people, the probe, one test id
INSERT INTO ask_usage (person_id, day, questions, cost_usd) VALUES
    (1,      '2026-12-02', 3, 0.030000),
    (1,      '2026-10-06', 2, 0.020000),
    (11,     '2026-12-01', 5, 0.009500),
    (999001, '2026-12-02', 16, 0.140000),
    (999001, '2026-11-01', 16, 0.150000),
    (999011, '2026-10-06', 7, 0.084600);
-- the public assistants: a signed-in person, and a signed-out reader on a device AND an IP row
INSERT INTO ask_public_usage (subject, day, questions, cost_usd) VALUES
    ('person:11',  '2026-11-09', 1, 0.001300),
    ('device:abc', '2026-11-28', 2, 0.002000),
    ('ip:xyz',     '2026-11-28', 2, 0);
INSERT INTO ask_conversation (id, person_id, title, turns, transcript) VALUES
    ('conv11aaaa', 11, 'civil service titles', 2, $$[
        {"turn": 1, "at": "2026-12-01T11:07:23+00:00", "question": "what popular civil service titles pay the most without needing an exam?",
         "answer": "That is outside what I can look up.", "out_of_scope": true, "tools": []},
        {"turn": 2, "at": "2026-12-01T11:08:10+00:00", "question": "how many micropurchases did NYC make in 2025",
         "answer": "About 12,000.", "tools": ["get_contract_stats"], "record_id": 900}
    ]$$::jsonb),
    ('convprobe1', 999001, 'probe', 1, $$[
        {"turn": 1, "question": "probe question", "answer": "no", "out_of_scope": true}
    ]$$::jsonb);
INSERT INTO answer_record (id, question, answer, model, tools, evidence, client, person_id, visibility, conversation_id, turn, cost_usd)
VALUES (900, 'how many micropurchases did NYC make in 2025', 'About 12,000.', 'deepseek', '[]', '[]', 'ask', 11, 'private',
        'conv11aaaa', 2, 0.001781);
INSERT INTO ask_ticket (token_hash, person_id, expires_at, redeemed_at, day, settled_at, outcome, cost_usd, mode, project, tools, record_id) VALUES
    (repeat('a', 64), 11, now(), now(), '2026-12-01', now(), 'out_of_scope', 0.000707, 'workspace', NULL, NULL, NULL),
    (repeat('b', 64), 11, now(), now(), '2026-12-01', now(), 'answered', 0.001781, 'workspace', NULL, ARRAY['get_contract_stats'], 900),
    (repeat('c', 64), 11, now(), now(), '2026-11-09', now(), 'answered', 0.001300, 'public', 'civil-service-reform', NULL, NULL),
    (repeat('d', 64), NULL, now(), now(), '2026-11-28', now(), 'answered', 0.001000, 'public', 'civil-service-reform', NULL, NULL),
    (repeat('e', 64), NULL, now(), now(), '2026-11-28', now(), 'out_of_scope', 0.001000, 'public', 'digital-services', NULL, NULL),
    (repeat('f', 64), NULL, now(), NULL, NULL, NULL, NULL, NULL, 'public', 'digital-services', NULL, NULL),
    (repeat('g', 64), 999001, now(), now(), '2026-12-02', now(), 'out_of_scope', 0.01, 'workspace', NULL, NULL, NULL);
INSERT INTO ask_feedback (person_id, kind, conversation_id, turn, rating, reasons, comment, snapshot) VALUES
    (11, 'turn', 'conv11aaaa', 2, 'down', ARRAY['wrong'], 'that is not right', $${"question": "how many micropurchases did NYC make in 2025"}$$::jsonb);
"""


def run(body):
    async def go():
        conn = await asyncpg.connect(DSN)
        try:
            await conn.execute(f"DROP TABLE IF EXISTS {TABLES}")
            await conn.execute(ask.DDL)
            await conn.execute(answers.DDL)
            for stmt in _askfeedback().DDL:
                await conn.execute(stmt)
            await conn.execute(SEED)
            return await body(conn)
        finally:
            await conn.execute(f"DROP TABLE IF EXISTS {TABLES}")
            await conn.close()
    return asyncio.run(go())


def test_real_use_leaves_out_the_probe_and_the_test_ids_and_counts_a_public_question_once():
    async def body(conn):
        s = await au.summary(conn, TODAY)
        t = s["totals"]
        assert (t["people"]["questions"], round(t["people"]["cost_usd"], 6)) == (10, 0.0595)
        assert (t["probe"]["questions"], round(t["probe"]["cost_usd"], 6)) == (32, 0.29)
        assert (t["test"]["questions"], round(t["test"]["cost_usd"], 6)) == (7, 0.0846)
        # person:11 (1) + device:abc (2); the IP row's 2 are the device's again, never added
        assert (t["public"]["questions"], round(t["public"]["cost_usd"], 6)) == (3, 0.0033)
        assert s["real_use"]["questions"] == 13 and round(s["real_use"]["cost_usd"], 6) == 0.0628
        assert s["all"]["questions"] == 10 + 32 + 7 + 3          # everything, each kind once
        # the windows: today's 3 and yesterday's 5 in 7 days; device's 11-28 in 7 days too
        assert t["people"]["questions_7d"] == 8 and t["public"]["questions_7d"] == 2
        assert t["probe"]["questions_30d"] == 16 and t["people"]["questions_30d"] == 8
    run(body)


def test_weeks_and_days_keep_each_kind_apart():
    async def body(conn):
        s = await au.summary(conn, TODAY)
        week = next(w for w in s["weeks"] if w["period"] == "2026-11-30")
        assert week["people"]["questions"] == 8 and week["probe"]["questions"] == 16
        assert "public" not in week and "test" not in week
        assert s["weeks"][0]["period"] == "2026-11-30"                 # newest first, Monday weeks
        day = next(d for d in s["days"] if d["period"] == "2026-11-28")
        assert day == {"period": "2026-11-28", "public": {"questions": 2, "cost_usd": 0.002}}
        assert all(d["period"] >= "2026-11-03" for d in s["days"])      # thirty days
    run(body)


def test_people_are_marked_and_real_people_come_first():
    async def body(conn):
        s = await au.summary(conn, TODAY)
        who = {p["person_id"]: p for p in s["people"]}
        assert who[999001]["who"] == "probe" and who[999011]["who"] == "test"
        assert who[1]["who"] == who[11]["who"] == "people"
        assert [p["who"] for p in s["people"]][:2] == ["people", "people"]
        p11 = who[11]
        assert (p11["questions"], p11["public_questions"], p11["conversations"], p11["turns"], p11["refused"], p11["ratings"]) \
            == (5, 1, 1, 2, 1, 1)
        assert p11["first_day"] == "2026-11-09" and p11["last_day"] == "2026-12-01"
    run(body)


def test_a_refused_question_is_read_from_the_transcript_and_the_probe_s_are_left_out():
    async def body(conn):
        s = await au.summary(conn, TODAY)
        assert [(r["person_id"], r["turn"]) for r in s["refusals"]] == [(11, 1)]
        assert s["refusals"][0]["question"].startswith("what popular civil service titles")
        counts = {(r["mode"], r["project"]): r["refused"] for r in s["refusal_counts"]}
        assert counts == {("workspace", ""): 1, ("public", "digital-services"): 1}   # the probe's ticket is not
    run(body)


def test_feedback_and_the_public_assistants_by_project():
    async def body(conn):
        s = await au.summary(conn, TODAY)
        f = s["feedback"][0]
        assert (f["person_id"], f["rating"], f["reasons"], f["turn"]) == (11, "down", ["wrong"], 2)
        assert f["question"] == "how many micropurchases did NYC make in 2025"
        pp = {p["project"]: p for p in s["public_projects"]}
        assert (pp["civil-service-reform"]["tickets"], pp["civil-service-reform"]["signed_in"]) == (2, 1)
        assert (pp["digital-services"]["tickets"], pp["digital-services"]["refused"]) == (1, 1)  # unredeemed one left out
        assert len(s["public_questions"]) == 3
        json.dumps(s)                                                 # the response serialises
    run(body)


def test_one_person_reads_every_turn_with_its_cost_and_their_tickets():
    async def body(conn):
        d = await au.person_detail(conn, 11)
        (conv,) = d["conversations"]
        t1, t2 = conv["transcript"]
        assert t1["out_of_scope"] and t1["cost_usd"] is None and t1["question"].startswith("what popular")
        assert (t2["cost_usd"], t2["tools"], t2["record_id"]) == (0.001781, ["get_contract_stats"], 900)
        assert [t["outcome"] for t in d["tickets"]].count("out_of_scope") == 1 and len(d["tickets"]) == 3
        assert d["usage"] == [{"day": "2026-12-01", "questions": 5, "cost_usd": 0.0095}]
        assert d["feedback"][0]["rating"] == "down"
        probe = await au.person_detail(conn, 999001)
        assert probe["who"] == "probe"
        nobody = await au.person_detail(conn, 4242)
        assert not (nobody["conversations"] or nobody["tickets"] or nobody["usage"] or nobody["feedback"])
        json.dumps(d)
    run(body)
