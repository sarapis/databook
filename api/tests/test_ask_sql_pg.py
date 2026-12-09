"""routers/ask.py's SQL against a REAL Postgres: what a fake cannot prove.

A ticket redeems once; the cap holds when questions race; a charge settles once;
a refund gives back exactly one question; the answer_record columns migrate in
place over an existing table; a conversation is handed only to its own person,
saves one turn after another, and goes with its private answers.

Runs only when ASK_TEST_PG_DSN names a throwaway database (it creates and drops
its own tables), e.g. a one-off container:
    docker run -d --rm --name askpg -e POSTGRES_PASSWORD=x -p 127.0.0.1:55432:5432 postgres:17-alpine
    ASK_TEST_PG_DSN=postgresql://postgres:x@127.0.0.1:55432/postgres python3 -m pytest tests/test_ask_sql_pg.py
"""
import asyncio
import datetime
import hashlib
import json
import os

import pytest

asyncpg = pytest.importorskip("asyncpg")
DSN = os.environ.get("ASK_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="ASK_TEST_PG_DSN not set (needs a throwaway Postgres)")

import routers.answers as answers  # noqa: E402
import routers.ask as ask  # noqa: E402

DAY = datetime.date(2026, 10, 5)
KEY = "k" * 40
OLD_ANSWER_RECORD = """
CREATE TABLE answer_record (id BIGSERIAL PRIMARY KEY, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    question TEXT NOT NULL, answer TEXT NOT NULL, model TEXT NOT NULL, tools JSONB NOT NULL,
    evidence JSONB NOT NULL, client TEXT);
INSERT INTO answer_record (question, answer, model, tools, evidence, client)
VALUES ('eval q', 'eval a', 'm', '[]', '[]', 'civic-ai-eval');
"""


# forget_person keeps answers that are evidence for a contract review or a
# solicitation brief. Those modules' own DDL lives in modules/ (a MagicMock under
# conftest), so the columns forget_person reads are made here, and their _ensure
# is a no-op in the tests that forget (_evidence_modules). Deleting an ACCOUNT also
# deletes its MCP keys (routers/mcp_keys.py, tested on its own): a stub here.
EVIDENCE = """
CREATE TABLE review_evidence (id BIGSERIAL PRIMARY KEY, person_id BIGINT, answer_record_id BIGINT,
    removed_at TIMESTAMPTZ);
CREATE TABLE solicitation_evidence (id BIGSERIAL PRIMARY KEY, person_id BIGINT, answer_record_id BIGINT,
    removed_at TIMESTAMPTZ);
"""


ADMIN = [{"role": "admin", "scope": None}]
GRANTS: dict = {}          # person id -> grants, for ask._person_by_id and _as (default ADMIN)


class _evidence_modules:
    """contract_review._ensure and solicitation_briefs._ensure as no-ops, and
    mcp_keys.forget_person as "no keys"."""
    def __enter__(self):
        from routers import contract_review, mcp_keys, solicitation_briefs

        async def nothing():
            return None

        async def no_keys(person_id):
            return 0

        async def person_by_id(person_id):
            # ask._person_by_id reads the accounts database (useridentity, a MagicMock here): a
            # person holds GRANTS[id], an admin (a member of every project) unless a test says.
            import types
            return types.SimpleNamespace(id=person_id, grants=GRANTS.get(person_id, ADMIN))
        # Saved artifacts (A3) on the same throwaway database, with their real modules
        # (conftest replaces `modules` with a mock); the membership rule is the real one too.
        import modules
        from routers import ask as ask_router, ask_artifacts, ask_feedback
        self.swaps = [(modules, "projectsites", _real("projectsites")), (ask_router, "_person_by_id", person_by_id), (ask_feedback, "_conn", _fb_conn), (ask_feedback, "af", _real("askfeedback")),
                      (ask_feedback, "aa", _real("askartifacts")),
                      (contract_review, "_ensure", nothing), (solicitation_briefs, "_ensure", nothing),
                      (mcp_keys, "forget_person", no_keys), (ask_artifacts, "_conn", _art_conn),
                      (ask_artifacts, "aa", _real("askartifacts")), (ask_artifacts, "arttable", _real("arttable")), (ask_artifacts, "artview", _real("artview"))]
        self.orig = [getattr(m, n) for m, n, _ in self.swaps]
        for m, n, f in self.swaps:
            setattr(m, n, f)

    def __exit__(self, *exc):
        for (m, n, _), f in zip(self.swaps, self.orig):
            setattr(m, n, f)
        return False


def run(coro_fn):
    async def go():
        pool = await asyncpg.create_pool(DSN, min_size=1, max_size=30)
        try:
            async with pool.acquire() as c:
                await c.execute("DROP TABLE IF EXISTS helper_run, ask_feedback, preview_link, ask_artifact_share_day, ask_artifact_rerun, ask_artifact_version, ask_artifact, ask_ticket, ask_usage, ask_public_usage, ask_conversation, ask_model_grant, answer_record, pinned_object, review_evidence, solicitation_evidence")
                await c.execute(OLD_ANSWER_RECORD)            # as prod has it before this PR
                await c.execute(ask.DDL)
                await c.execute(answers.DDL)
                await c.execute(EVIDENCE)
            return await coro_fn(pool)
        finally:
            async with pool.acquire() as c:
                await c.execute("DROP TABLE IF EXISTS helper_run, ask_feedback, preview_link, ask_artifact_share_day, ask_artifact_rerun, ask_artifact_version, ask_artifact, ask_ticket, ask_usage, ask_public_usage, ask_conversation, ask_model_grant, answer_record, pinned_object, review_evidence, solicitation_evidence")
            await pool.close()
    return asyncio.run(go())


async def _ticket(pool, token, person_id, ttl=120):
    await pool.execute("INSERT INTO ask_ticket (token_hash, person_id, expires_at) "
                       "VALUES ($1, $2, now() + make_interval(secs => $3))", ask.ticket_hash(token), person_id, ttl)


async def _redeem(pool, token, cap=20):
    async with pool.acquire() as c:
        return [dict(r) for r in await c.fetch(ask.REDEEM_SQL, ask.ticket_hash(token), DAY, cap)]


def test_a_ticket_redeems_once_and_an_expired_one_never():
    async def body(pool):
        await _ticket(pool, "a" * 40, 7)
        first = await _redeem(pool, "a" * 40)
        assert first[0]["person_id"] == 7 and first[0]["questions"] == 1
        assert await _redeem(pool, "a" * 40) == []           # used
        assert await _redeem(pool, "never-issued" * 4) == []  # unknown
        await _ticket(pool, "b" * 40, 7, ttl=-1)
        assert await _redeem(pool, "b" * 40) == []           # expired
        assert await pool.fetchval("SELECT questions FROM ask_usage WHERE person_id = 7") == 1
    run(body)


def test_the_cap_holds_when_questions_race():
    async def body(pool):
        tokens = [f"{i:02d}" + "t" * 40 for i in range(30)]
        for t in tokens:
            await _ticket(pool, t, 7)
        results = await asyncio.gather(*(_redeem(pool, t, cap=20) for t in tokens))
        debited = [r[0]["questions"] for r in results if r and r[0]["questions"] is not None]
        refused = [r for r in results if r and r[0]["questions"] is None]
        assert sorted(debited) == list(range(1, 21)) and len(refused) == 10
        assert await pool.fetchval("SELECT questions FROM ask_usage WHERE person_id = 7 AND day = $1", DAY) == 20
        # Another person's day is untouched by this one's cap.
        await _ticket(pool, "z" * 40, 8)
        assert (await _redeem(pool, "z" * 40))[0]["questions"] == 1
    run(body)


def test_an_unlimited_ticket_has_no_cap_and_a_capped_one_still_holds():
    async def body(pool):
        for i in range(30):
            await _ticket(pool, f"{i:02d}" + "u" * 40, 7)
        got = [await _redeem(pool, f"{i:02d}" + "u" * 40, cap=None) for i in range(30)]
        assert [r[0]["questions"] for r in got] == list(range(1, 31)), "no daily cap (admin)"
        await _ticket(pool, "v" * 40, 8)
        assert (await _redeem(pool, "v" * 40, cap=200))[0]["questions"] == 1
    run(body)


def test_the_new_columns_migrate_in_place_over_the_old_tables_and_a_ticket_carries_its_limits():
    """Deploy day: ask_ticket and ask_conversation exist without the 2026-10-11 columns."""
    async def body(pool):
        async with pool.acquire() as c:
            await c.execute("DROP TABLE ask_ticket, ask_conversation")
            await c.execute("""CREATE TABLE ask_ticket (id BIGSERIAL PRIMARY KEY, token_hash CHAR(64) NOT NULL UNIQUE,
                person_id BIGINT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), expires_at TIMESTAMPTZ NOT NULL,
                redeemed_at TIMESTAMPTZ, day DATE, settled_at TIMESTAMPTZ, outcome TEXT, cost_usd NUMERIC(10, 6));
                CREATE TABLE ask_conversation (id TEXT PRIMARY KEY, person_id BIGINT NOT NULL, title TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                turns INT NOT NULL DEFAULT 0, transcript JSONB NOT NULL DEFAULT '[]'::jsonb, history JSONB);""")
            await _ticket(pool, "o" * 40, 7)                 # issued before the deploy
            await c.execute(ask.DDL)
            await c.execute(ask.DDL)                         # idempotent
            old = dict(await c.fetchrow(ask.LIVE_TICKET_SQL, ask.ticket_hash("o" * 40)))
            assert ask.ticket_limits(old) == (200, ["default"])
            # what ticket() writes: the TEXT[] parameter round-trips
            await c.execute("INSERT INTO ask_ticket (token_hash, person_id, expires_at, daily_cap, unlimited, models) "
                            "VALUES ($1, $2, now() + make_interval(secs => $3), $4, $5, $6::text[])",
                            ask.ticket_hash("n" * 40), 7, 120, None, True, ["default", "gemini"])
            new = dict(await c.fetchrow(ask.LIVE_TICKET_SQL, ask.ticket_hash("n" * 40)))
            assert ask.ticket_limits(new) == (None, ["default", "gemini"])
            await c.execute("INSERT INTO ask_model_grant (person_id, model, granted_by) VALUES (7, 'gemini', 1)")
            assert await c.fetchval("SELECT count(*) FROM ask_model_grant") == 1
    run(body)


def test_a_charge_settles_once_and_a_refund_gives_back_one_question():
    async def body(pool):
        for t in ("a" * 40, "b" * 40):
            await _ticket(pool, t, 7)
            await _redeem(pool, t)
        charge = await pool.fetchval("SELECT id FROM ask_ticket WHERE token_hash = $1", ask.ticket_hash("a" * 40))
        settled = await pool.fetch(ask.SETTLE_SQL, charge, "failed", 0.004)
        assert [dict(r) for r in settled] == [{"person_id": 7, "day": DAY, "mode": "workspace",
                                               "subject": None, "ip_subject": None, "project": None,
                                               "artifact": None}]
        assert await pool.fetch(ask.SETTLE_SQL, charge, "failed", 0.004) == []      # once
        await pool.execute("UPDATE ask_usage SET cost_usd = cost_usd + $3, questions = greatest(0, questions - $4) "
                           "WHERE person_id = $1 AND day = $2", 7, DAY, 0.004, 1)
        row = await pool.fetchrow("SELECT questions, cost_usd::float8 AS c FROM ask_usage WHERE person_id = 7")
        assert row["questions"] == 1 and abs(row["c"] - 0.004) < 1e-9
        # A ticket never redeemed cannot be settled (no refund for nothing).
        await _ticket(pool, "c" * 40, 7)
        unredeemed = await pool.fetchval("SELECT id FROM ask_ticket WHERE token_hash = $1", ask.ticket_hash("c" * 40))
        assert await pool.fetch(ask.SETTLE_SQL, unredeemed, "failed", None) == []
    run(body)


def test_the_refund_cap_counts_only_this_persons_failed_turns_today():
    """Review 2026-11-14 M20: FAILED_TODAY_SQL counts the settled-failed charges of one
    person (workspace) or one subject (public) on one day, the current one included."""
    async def body(pool):
        for t, outcome in (("a" * 40, "failed"), ("b" * 40, "failed"), ("c" * 40, "answered")):
            await _ticket(pool, t, 7)
            await _redeem(pool, t)
            charge = await pool.fetchval("SELECT id FROM ask_ticket WHERE token_hash = $1", ask.ticket_hash(t))
            await pool.fetch(ask.SETTLE_SQL, charge, outcome, 0.001)
        await _ticket(pool, "d" * 40, 8)
        await _redeem(pool, "d" * 40)
        other = await pool.fetchval("SELECT id FROM ask_ticket WHERE token_hash = $1", ask.ticket_hash("d" * 40))
        await pool.fetch(ask.SETTLE_SQL, other, "failed", 0.001)
        assert (await pool.fetch(ask.FAILED_TODAY_SQL, 7, DAY))[0]["n"] == 2
        assert (await pool.fetch(ask.FAILED_TODAY_SQL, 7, DAY + datetime.timedelta(days=1)))[0]["n"] == 0
        await _public_ticket(pool, "p" * 40, "device:a", "ip:n")
        await _redeem_public(pool, "p" * 40)
        pub = await pool.fetchval("SELECT id FROM ask_ticket WHERE token_hash = $1", ask.ticket_hash("p" * 40))
        await pool.fetch(ask.SETTLE_SQL, pub, "failed", 0.001)
        assert (await pool.fetch(ask.FAILED_TODAY_PUBLIC_SQL, "device:a", DAY))[0]["n"] == 1
        assert (await pool.fetch(ask.FAILED_TODAY_SQL, 7, DAY))[0]["n"] == 2
    run(body)


def test_answer_record_migrates_in_place_and_old_records_stay_public():
    async def body(pool):
        rows = await pool.fetch("SELECT visibility, person_id FROM answer_record")
        assert [dict(r) for r in rows] == [{"visibility": "public", "person_id": None}]
        await pool.execute(answers.DDL)                    # idempotent: a second deploy changes nothing
        cols = {r["column_name"] for r in await pool.fetch(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'answer_record'")}
        assert {"person_id", "visibility", "conversation_id", "turn", "removed", "cost_usd"} <= cols
    run(body)


def test_forgetting_deletes_private_answers_unlinks_published_and_spares_others():
    async def body(pool):
        import routers.ask as a

        class PM:      # the router's DB helper, over this pool
            @staticmethod
            async def select_safe(sql, dd=[]):
                return [dict(r) for r in await pool.fetch(sql, *dd)]

            @staticmethod
            async def execute(sql, params=[]):
                return await pool.execute(sql, *params)
        import routers.helpers as hr
        orig_a, orig_ans = a.PostgresModelAsync, answers.PostgresModelAsync
        orig_hr, orig_hm = hr.PostgresModelAsync, hr.hm
        a.PostgresModelAsync = answers.PostgresModelAsync = hr.PostgresModelAsync = PM
        hr.hm, hr._ensured = _real("helpers"), False      # the AI helpers' run store, made for real
        guard = _evidence_modules()
        guard.__enter__()
        try:
            await hr._ensure()
            for pid in (7, 8):                             # a job finder run each (docs/AI-HELPERS-PLAN.md §5)
                await pool.execute("INSERT INTO helper_run (helper, charge_id, prompt_sha, model, request, outcome, "
                                   "person_id) VALUES ('job-finder', $1, 's', 'm', 'parks', 'answered', $1)", pid)
            ins = ("INSERT INTO answer_record (question, answer, model, tools, evidence, client, person_id, visibility, "
                   "conversation_id) VALUES ($1, 'a', 'm', '[]', '[]', 'ask', $2, $3, 'c')")
            for q, pid, vis in [("mine private", 7, "private"), ("mine published", 7, "public"),
                                ("theirs private", 8, "private")]:
                await pool.execute(ins, q, pid, vis)
            await _ticket(pool, "a" * 40, 7)
            await _redeem(pool, "a" * 40)                                  # today's usage row
            await pool.execute("INSERT INTO ask_usage (person_id, day, questions) VALUES (7, '2026-09-01', 4)")
            self_out = await a.forget_person(7, account=False)
            assert self_out["deleted"] == 1 and self_out["unlinked"] == 1 and self_out["usage_days"] == 0
            assert self_out["helper_runs_deleted"] == 1, "clearing one's history takes one's job finder runs"
            assert [r["person_id"] for r in await pool.fetch("SELECT person_id FROM helper_run")] == [8]
            rows = {r["question"]: dict(r) for r in await pool.fetch(
                "SELECT question, person_id, visibility, conversation_id FROM answer_record")}
            assert "mine private" not in rows and "eval q" in rows
            assert rows["mine published"]["person_id"] is None and rows["mine published"]["conversation_id"] is None
            assert rows["theirs private"]["person_id"] == 8
            assert await pool.fetchval("SELECT count(*) FROM ask_usage WHERE person_id = 7") == 2
            orig_today = a.today
            a.today = lambda: DAY + datetime.timedelta(days=1)             # the account goes tomorrow
            try:
                acct = await a.forget_person(7, account=True)
            finally:
                a.today = orig_today
            assert acct["usage_days"] == 2                                 # 09-01 and DAY are now past days
            assert await pool.fetchval("SELECT count(*) FROM ask_usage WHERE person_id = 7") == 0
            assert await pool.fetchval("SELECT count(*) FROM ask_ticket WHERE person_id = 7") == 0
        finally:
            guard.__exit__()
            a.PostgresModelAsync, answers.PostgresModelAsync = orig_a, orig_ans
            hr.PostgresModelAsync, hr.hm = orig_hr, orig_hm
            a._ensured = answers._ensured = hr._ensured = False
    run(body)


def _pm(pool):
    class PM:      # the router's DB helper, over this pool
        @staticmethod
        async def select_safe(sql, dd=[]):
            return [dict(r) for r in await pool.fetch(sql, *dd)]

        @staticmethod
        async def execute(sql, params=[]):
            return await pool.execute(sql, *params)
    return PM


class _Req:
    pass


def _real(name):
    """A real api module, loaded by path (conftest replaces the `modules` package)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(f"{name}_real", os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules", f"{name}.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


async def _art_conn():
    """routers/ask_artifacts._conn on the throwaway database: a connection, its schema made sure of."""
    conn = await asyncpg.connect(DSN)
    async with conn.transaction():          # serialized as the real one is (two saves at once)
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext('ask_artifact'))")
        await _real("askartifacts").ensure(conn)
    return conn


async def _fb_conn():
    """routers/ask_feedback._conn on the throwaway database, its schema made sure of."""
    conn = await asyncpg.connect(DSN)
    await _real("askfeedback").ensure(conn)
    return conn


def _with_pm(pool, fn):
    import routers.ask as a

    async def go():
        import routers.helpers as hr
        orig_a, orig_ans, orig_today = a.PostgresModelAsync, answers.PostgresModelAsync, a.today
        orig_hr, orig_hm = hr.PostgresModelAsync, hr.hm
        a.PostgresModelAsync = answers.PostgresModelAsync = hr.PostgresModelAsync = _pm(pool)
        hr.hm = _real("helpers")            # the AI helpers' run store, made for real (forget_person)
        a.today = lambda: DAY
        a._ensured = answers._ensured = True
        hr._ensured = False
        try:
            with _evidence_modules():
                return await fn(a)
        finally:
            a.PostgresModelAsync, answers.PostgresModelAsync, a.today = orig_a, orig_ans, orig_today
            hr.PostgresModelAsync, hr.hm = orig_hr, orig_hm
            a._ensured = answers._ensured = hr._ensured = False
    return go()


def _conv(a, cid, turn, q, history):
    return a.ConversationIn(id=cid, turn=turn, history=history,
                            entry=a.TurnIn(question=q, answer=f"answer {turn}", tools=["t", "t"]))


def test_a_conversation_is_handed_only_to_its_own_person_and_saves_turn_after_turn():
    async def body(pool):
        async def go(a):
            cid = "c" * 22
            assert await a._save_turn(7, _conv(a, cid, 1, "  First   question?  ", [{"role": "user"}]), 31)
            # turn 2 of the right person lands; a second turn 2 (two tabs) and a skip do not
            assert await a._save_turn(7, _conv(a, cid, 2, "Second?", [{"role": "user"}, {"role": "model"}]), 32)
            assert not await a._save_turn(7, _conv(a, cid, 2, "Raced?", [{"x": 1}]), 33)
            assert not await a._save_turn(7, _conv(a, cid, 4, "Skipped?", [{"x": 1}]), 34)
            # someone else can neither append to it nor take its id
            assert not await a._save_turn(8, _conv(a, cid, 3, "Theirs?", [{"x": 1}]), 35)
            assert not await a._save_turn(8, _conv(a, cid, 1, "Theirs, new?", [{"x": 1}]), 36)
            r = await pool.fetchrow("SELECT person_id, title, turns, transcript, history FROM ask_conversation WHERE id = $1", cid)
            assert r["person_id"] == 7 and r["title"] == "First question?" and r["turns"] == 2
            tr = json.loads(r["transcript"])
            assert [e["question"] for e in tr] == ["  First   question?  ", "Second?"]
            assert [e["record_id"] for e in tr] == [31, 32] and tr[0]["tools"] == ["t"]
            assert json.loads(r["history"]) == [{"role": "user"}, {"role": "model"}]

            # redeem: the owner's ticket gets the history back; another person's ticket is
            # refused WITHOUT burning (it still redeems for a new conversation afterwards)
            await _ticket(pool, "o" * 40, 7)
            out = await a.redeem(a.RedeemIn(ticket="o" * 40, conversation_id=cid), KEY)
            assert out["conversation"] == {"id": cid, "turns": 2, "history": [{"role": "user"}, {"role": "model"}],
                                           "model": "default"}
            assert out["model"] == "default" and out["models"] == ["default"], "a bare ticket: the default only"
            await _ticket(pool, "x" * 40, 8)
            r = await a.redeem(a.RedeemIn(ticket="x" * 40, conversation_id=cid), KEY)
            assert r.status_code == 409 and json.loads(r.body)["code"] == "conversation_expired"
            assert (await a.redeem(a.RedeemIn(ticket="x" * 40), KEY))["conversation"] is None
            # a spent ticket asking for a conversation is a spent ticket, not an oracle
            r = await a.redeem(a.RedeemIn(ticket="o" * 40, conversation_id=cid), KEY)
            assert json.loads(r.body)["code"] == "ticket_invalid"
        return await _with_pm(pool, go)
    os.environ["ASK_AGENT_KEY"] = KEY
    run(body)


def test_deleting_a_conversation_takes_its_private_answers_and_keeps_published_ones():
    async def body(pool):
        async def go(a):
            cid, other = "d" * 22, "e" * 22
            await a._save_turn(7, _conv(a, cid, 1, "q1", []), None)
            await a._save_turn(7, _conv(a, other, 1, "q2", []), None)
            ins = ("INSERT INTO answer_record (question, answer, model, tools, evidence, client, person_id, visibility, "
                   "conversation_id) VALUES ($1, 'a', 'm', '[]', '[]', 'ask', $2, $3, $4)")
            for q, pid, vis, c in [("private", 7, "private", cid), ("published", 7, "public", cid),
                                   ("other conversation", 7, "private", other), ("not mine", 8, "private", cid)]:
                await pool.execute(ins, q, pid, vis, c)

            async def as_person(pid):
                async def gate(request, role, scope=None):
                    import types
                    return {}, types.SimpleNamespace(id=pid, may=lambda r: True)
                a.gate = gate
            orig_gate = a.gate
            try:
                await as_person(8)
                with pytest.raises(Exception) as e:
                    await a.delete_conversation(_Req(), cid)          # not theirs: a 404, nothing goes
                assert getattr(e.value, "status_code", None) == 404
                await as_person(7)
                listed = json.loads((await a.conversations(_Req())).body)["conversations"]
                assert {c["id"] for c in listed} == {cid, other}
                out = await a.delete_conversation(_Req(), cid)
                assert out == {"deleted": True, "answers_deleted": 1, "artifacts_kept": 0}
                rows = {r["question"]: dict(r) for r in await pool.fetch(
                    "SELECT question, person_id, conversation_id FROM answer_record")}
                assert "private" not in rows
                assert rows["published"]["conversation_id"] is None and rows["published"]["person_id"] == 7
                assert rows["other conversation"]["conversation_id"] == other
                assert rows["not mine"]["conversation_id"] == cid          # someone else's row is untouched
                # forgetting the person takes the rest
                assert (await a.forget_person(7, account=False))["conversations"] == 1
                assert await pool.fetchval("SELECT count(*) FROM ask_conversation") == 0
            finally:
                a.gate = orig_gate
        return await _with_pm(pool, go)
    run(body)


# ── the front-end chat (plan §3 A1) ─────────────────────────────────────────

async def _public_ticket(pool, token, subject, ip_subject, cap=5, person_id=None):
    await pool.execute(
        "INSERT INTO ask_ticket (token_hash, person_id, expires_at, daily_cap, unlimited, models, "
        "mode, subject, ip_subject) VALUES ($1, $2, now() + interval '2 minutes', $3, false, "
        "ARRAY['default'], 'public', $4, $5)", ask.ticket_hash(token), person_id, cap, subject, ip_subject)


async def _redeem_public(pool, token, cap=5, ip_cap=30):
    async with pool.acquire() as c:
        return [dict(r) for r in await c.fetch(ask.REDEEM_PUBLIC_SQL, ask.ticket_hash(token), DAY, cap, ip_cap)]


async def _usage(pool, subject):
    return await pool.fetchval("SELECT questions FROM ask_public_usage WHERE subject = $1 AND day = $2", subject, DAY)


def test_a_public_ticket_redeems_once_debits_device_and_ip_and_never_the_workspace_table():
    async def body(pool):
        await _public_ticket(pool, "p" * 40, "device:a", "ip:n")
        first = await _redeem_public(pool, "p" * 40)
        assert first == [{"id": first[0]["id"], "person_id": None, "ip_subject": "ip:n",
                          "questions": 1, "ip_questions": 1}]
        assert await _redeem_public(pool, "p" * 40) == []                       # used
        assert (await _usage(pool, "device:a"), await _usage(pool, "ip:n")) == (1, 1)
        assert await pool.fetchval("SELECT count(*) FROM ask_usage") == 0
        # A WORKSPACE ticket never redeems through the public statement, nor a public one
        # through the Workspace's.
        await _ticket(pool, "w" * 40, 7)
        assert await _redeem_public(pool, "w" * 40) == []
        await _public_ticket(pool, "q" * 40, "device:a", "ip:n")
        assert await _redeem(pool, "q" * 40) == [], "the Workspace statement never burns a public ticket"
        # A signed-in reader: no IP, the person's own subject.
        await _public_ticket(pool, "s" * 40, "person:7", None, cap=20, person_id=7)
        got = await _redeem_public(pool, "s" * 40, cap=20)
        assert got[0]["questions"] == 1 and got[0]["ip_questions"] is None and got[0]["person_id"] == 7
    run(body)


def test_the_device_cap_holds_when_questions_race():
    async def body(pool):
        tokens = [f"{i:02d}" + "d" * 40 for i in range(12)]
        for t in tokens:
            await _public_ticket(pool, t, "device:a", "ip:n")
        results = await asyncio.gather(*(_redeem_public(pool, t) for t in tokens))
        debited = sorted(r[0]["questions"] for r in results if r[0]["questions"] is not None)
        assert debited == [1, 2, 3, 4, 5]
        assert await _usage(pool, "device:a") == 5
        # The IP may count a raced question the device then refused (never the reverse).
        assert 5 <= await _usage(pool, "ip:n") <= 12
    run(body)


def test_the_ip_cap_holds_across_devices_when_cookies_are_cleared():
    async def body(pool):
        tokens = [(f"{i:02d}" + "i" * 40, f"device:{i}") for i in range(40)]
        for t, dev in tokens:
            await _public_ticket(pool, t, dev, "ip:n")
        results = await asyncio.gather(*(_redeem_public(pool, t, ip_cap=30) for t, _ in tokens))
        answered = [r for r in results if r[0]["questions"] is not None]
        assert len(answered) == 30 and await _usage(pool, "ip:n") == 30
        refused = [r for r in results if r[0]["questions"] is None]
        assert len(refused) == 10 and all(r[0]["ip_questions"] is None for r in refused)
        assert await pool.fetchval("SELECT count(*) FROM ask_public_usage WHERE subject LIKE 'device:%'") == 30
    run(body)


def test_a_public_charge_settles_once_with_its_subjects_and_a_signed_out_ticket_needs_no_person():
    async def body(pool):
        await _public_ticket(pool, "p" * 40, "device:a", "ip:n")
        await _redeem_public(pool, "p" * 40)
        charge = await pool.fetchval("SELECT id FROM ask_ticket WHERE token_hash = $1", ask.ticket_hash("p" * 40))
        settled = [dict(r) for r in await pool.fetch(ask.SETTLE_SQL, charge, "failed", 0.002)]
        assert settled == [{"person_id": None, "day": DAY, "mode": "public",
                            "subject": "device:a", "ip_subject": "ip:n", "project": None,
                            "artifact": None}]
        assert await pool.fetch(ask.SETTLE_SQL, charge, "failed", 0.002) == []
        spent = await pool.fetchval(ask.SPENT_TODAY_SQL, DAY)
        assert spent == 0
        await pool.execute("UPDATE ask_public_usage SET cost_usd = 0.25 WHERE subject = 'device:a'")
        await pool.execute("INSERT INTO ask_usage (person_id, day, questions, cost_usd) VALUES (7, $1, 1, 0.5)", DAY)
        assert abs(await pool.fetchval(ask.SPENT_TODAY_SQL, DAY) - 0.75) < 1e-9, "the ceiling counts both chats"
    run(body)


def test_the_public_columns_migrate_in_place_and_old_tickets_read_as_workspace():
    async def body(pool):
        async with pool.acquire() as c:
            await c.execute("DROP TABLE ask_ticket, ask_public_usage")
            await c.execute("""CREATE TABLE ask_ticket (id BIGSERIAL PRIMARY KEY, token_hash CHAR(64) NOT NULL UNIQUE,
                person_id BIGINT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), expires_at TIMESTAMPTZ NOT NULL,
                redeemed_at TIMESTAMPTZ, day DATE, settled_at TIMESTAMPTZ, outcome TEXT, cost_usd NUMERIC(10, 6),
                daily_cap INT, unlimited BOOLEAN NOT NULL DEFAULT false, models TEXT[])""")
            await _ticket(pool, "o" * 40, 7)
            await c.execute(ask.DDL)
            await c.execute(ask.DDL)                         # idempotent
            old = dict(await c.fetchrow(ask.LIVE_TICKET_SQL, ask.ticket_hash("o" * 40)))
            assert old["mode"] == "workspace" and old["subject"] is None
            await _public_ticket(pool, "p" * 40, "device:a", "ip:n")   # person_id may now be NULL
    run(body)


# ── the chat list: rename, archive, the lookups a ticket used (plan §6 D) ───

def test_rename_archive_and_the_list_hold_against_postgres():
    async def body(pool):
        for cid, pid, title in (("c" * 12, 7, "Mine"), ("d" * 12, 8, "Theirs")):
            await pool.execute("INSERT INTO ask_conversation (id, person_id, title, turns) VALUES ($1, $2, $3, 1)",
                               cid, pid, title)
        assert await _list(pool, 7, False) == ["c" * 12] and await _list(pool, 7, True) == []
        assert [dict(r) for r in await pool.fetch(ask.RENAME_SQL, "c" * 12, 7, "Renamed")] == [{"id": "c" * 12, "title": "Renamed"}]
        assert await pool.fetch(ask.RENAME_SQL, "d" * 12, 7, "Not yours") == []
        first = await pool.fetchrow(ask.ARCHIVE_SQL, "c" * 12, 7, True)
        again = await pool.fetchrow(ask.ARCHIVE_SQL, "c" * 12, 7, True)
        assert first["archived_at"] is not None and again["archived_at"] == first["archived_at"], "archiving twice keeps the first time"
        assert await _list(pool, 7, False) == [] and await _list(pool, 7, True) == ["c" * 12]
        assert await pool.fetch(ask.ARCHIVE_SQL, "d" * 12, 7, True) == []
        # A new turn brings it back to the list.
        entry = json.dumps({"question": "q", "answer": "a"})
        await pool.execute(ask.UPDATE_TURN_SQL, "c" * 12, 7, entry, "[]", 2)
        assert await _list(pool, 7, False) == ["c" * 12]
        assert await pool.fetchval("SELECT title FROM ask_conversation WHERE id = $1", "d" * 12) == "Theirs"
    run(body)


async def _list(pool, pid, archived):
    return [r["id"] for r in await pool.fetch(ask.LIST_SQL, pid, 100, archived, True, [])]


def test_a_tickets_lookups_are_names_only():
    async def body(pool):
        await _ticket(pool, "a" * 40, 7)
        await _redeem(pool, "a" * 40)
        charge = await pool.fetchval("SELECT id FROM ask_ticket WHERE token_hash = $1", ask.ticket_hash("a" * 40))
        await pool.execute(ask.TOOLS_SQL, charge, ["get_spending", "search_contracts"])
        assert await pool.fetchval("SELECT tools FROM ask_ticket WHERE id = $1", charge) == ["get_spending", "search_contracts"]
    run(body)



def test_a_tickets_timings_are_kept_as_jsonb():
    """Design study 2026-11-20, step 1: the column the api adds itself (DDL) takes clean_timings' value."""
    async def body(pool):
        await _ticket(pool, "a" * 40, 7)
        await _redeem(pool, "a" * 40)
        charge = await pool.fetchval("SELECT id FROM ask_ticket WHERE token_hash = $1", ask.ticket_hash("a" * 40))
        kept = ask.clean_timings({"model_ms": [2100, 3300], "tool_ms": [["get_spending", 640]], "turn_ms": 7400})
        await pool.execute(ask.TIMINGS_SQL, charge, json.dumps(kept))
        stored = await pool.fetchval("SELECT timings->'tool_ms'->0->>1 FROM ask_ticket WHERE id = $1", charge)
        assert stored == "640"
    run(body)

# ── project chats (plan §8 F) ───────────────────────────────────────────────

def test_a_move_refiles_once_appends_its_line_and_keeps_the_order():
    async def body(pool):
        await pool.execute("INSERT INTO ask_conversation (id, person_id, title, turns, updated_at) "
                           "VALUES ($1, 7, 'Mine', 1, '2026-10-01T00:00:00Z')", "c" * 12)
        entry = json.dumps({"kind": "moved", "project": "digital-services", "name": "Digital Services"})
        moved = await pool.fetch(ask.MOVE_SQL, "c" * 12, 7, "digital-services", entry)
        assert [dict(r) for r in moved] == [{"id": "c" * 12, "project": "digital-services"}]
        assert await pool.fetch(ask.MOVE_SQL, "c" * 12, 7, "digital-services", entry) == [], "already there: no-op"
        assert await pool.fetch(ask.MOVE_SQL, "c" * 12, 8, None, entry) == [], "not theirs"
        row = await pool.fetchrow("SELECT transcript, updated_at FROM ask_conversation WHERE id = $1", "c" * 12)
        assert [t["kind"] for t in json.loads(row["transcript"])] == ["moved"]
        assert row["updated_at"].isoformat().startswith("2026-10-01"), "a move does not reorder the list"
        back = await pool.fetch(ask.MOVE_SQL, "c" * 12, 7, None, json.dumps({"kind": "moved", "project": None}))
        assert back[0]["project"] is None
    run(body)


def test_a_charge_reads_its_project_only_while_in_flight():
    async def body(pool):
        await _ticket(pool, "p" * 40, 7)
        await _redeem(pool, "p" * 40)
        charge = await pool.fetchval("SELECT id FROM ask_ticket WHERE token_hash = $1", ask.ticket_hash("p" * 40))
        assert await pool.fetch(ask.PROJECT_CHARGE_SQL, charge) == [], "no project: nothing to read"
        await pool.execute(ask.CHARGE_PROJECT_SQL, charge, "digital-services")
        assert [dict(r) for r in await pool.fetch(ask.PROJECT_CHARGE_SQL, charge)] == [{"person_id": 7, "project": "digital-services"}]
        await pool.execute("UPDATE ask_ticket SET redeemed_at = now() - interval '20 minutes' WHERE id = $1", charge)
        assert await pool.fetch(ask.PROJECT_CHARGE_SQL, charge) == [], "too old"
        await pool.execute("UPDATE ask_ticket SET redeemed_at = now() WHERE id = $1", charge)
        await pool.fetch(ask.SETTLE_SQL, charge, "answered", 0.001)
        assert await pool.fetch(ask.PROJECT_CHARGE_SQL, charge) == [], "settled: the question is done"
    run(body)


def test_the_first_turn_saves_the_project():
    async def body(pool):
        entry = json.dumps({"question": "q", "answer": "a"})
        await pool.execute(ask.SAVE_TURN_SQL, "c" * 12, 7, "t", entry, "[]", "default", "digital-services", None)
        assert await pool.fetchval("SELECT project FROM ask_conversation WHERE id = $1", "c" * 12) == "digital-services"
        assert await _list(pool, 7, False) == ["c" * 12]
        assert (await pool.fetchrow(ask.LIST_SQL, 7, 10, False, True, []))["project"] == "digital-services"
    run(body)


# ── a project left: its chats and artifacts go with it, in SQL (docs/ONE-CHAT-PLAN.md S0a) ──

KEPT = [{"role": "member", "scope": "project:kept"}]      # 7 is still a member of `kept`, has left `left`


def test_the_project_chat_lookups_hold_against_postgres():
    """CONVERSATION_PROJECT_SQL and ANSWER_CONVERSATION_SQL on real tables, and through the
    routes that use them: a left project's private answer cannot be read or published."""
    async def body(pool):
        async def go(a):
            orig_gate = a.gate
            try:
                for cid, project in (("n" * 22, None), ("l" * 22, "left"), ("k" * 22, "kept")):
                    await pool.execute("INSERT INTO ask_conversation (id, person_id, title, turns, project) "
                                       "VALUES ($1, 7, 't', 1, $2)", cid, project)
                assert await pool.fetchval(a.CONVERSATION_PROJECT_SQL, "l" * 22, 7) == "left"
                assert [dict(r) for r in await pool.fetch(a.CONVERSATION_PROJECT_SQL, "n" * 22, 7)] == [{"project": None}]
                assert await pool.fetch(a.CONVERSATION_PROJECT_SQL, "l" * 22, 8) == [], "someone else's: nothing"
                rec = {}
                for cid in ("l" * 22, "k" * 22):
                    rec[cid] = await pool.fetchval(
                        "INSERT INTO answer_record (question, answer, model, tools, evidence, person_id, conversation_id, visibility) "
                        "VALUES ('q', 'a', 'm', '[]', '[]', 7, $1, 'private') RETURNING id", cid)
                assert await pool.fetchval(a.ANSWER_CONVERSATION_SQL, rec["l" * 22], 7) == "l" * 22
                assert await pool.fetch(a.ANSWER_CONVERSATION_SQL, rec["l" * 22], 8) == [], "someone else's: nothing"
                _as(a, 7, KEPT)
                for call in (a.own_answer, a.publish):
                    with pytest.raises(Exception) as e:
                        await call(_Req(), rec["l" * 22])
                    assert e.value.status_code == 404
                assert await pool.fetchval("SELECT visibility FROM answer_record WHERE id = $1", rec["l" * 22]) == "private"
                assert (await a.publish(_Req(), rec["k" * 22]))["visibility"] == "public", "still a member: it publishes"
            finally:
                a.gate = orig_gate
        return await _with_pm(pool, go)
    run(body)


def test_a_left_projects_chats_leave_the_list_in_sql_so_a_page_still_fills():
    """Review item 5: the list's LIMIT counts only chats the person may read. The three newest
    chats are under a project 7 has left; a page of two still shows two chats."""
    async def body(pool):
        async def go(a):
            orig_gate = a.gate
            try:
                for i, (cid, project) in enumerate((("n" * 22, None), ("k" * 22, "kept"), ("1" * 22, "left"),
                                                    ("2" * 22, "left"), ("3" * 22, "left"))):
                    await pool.execute("INSERT INTO ask_conversation (id, person_id, title, turns, project, updated_at) "
                                       "VALUES ($1, 7, 't', 1, $2, '2026-11-01T00:00:00Z'::timestamptz + make_interval(mins => $3))",
                                       cid, project, i)
                ids = lambda rows: [r["id"] for r in rows]
                assert ids(await pool.fetch(a.LIST_SQL, 7, 2, False, False, ["kept"])) == ["k" * 22, "n" * 22]
                assert ids(await pool.fetch(a.LIST_SQL, 7, 2, False, True, [])) == ["3" * 22, "2" * 22], "an admin: all"
                assert ids(await pool.fetch(a.LIST_SQL, 7, 9, False, False, [])) == ["n" * 22], "no project: only open chats"
                _as(a, 7, KEPT)
                listed = _body(await a.conversations(_Req(), limit=2))["conversations"]
                assert [(c["id"], c["project"]) for c in listed] == [("k" * 22, "kept"), ("n" * 22, None)]
                _as(a, 7, ADMIN)
                assert len(_body(await a.conversations(_Req(), limit=2))["conversations"]) == 2
            finally:
                a.gate = orig_gate
        return await _with_pm(pool, go)
    run(body)


def test_a_left_projects_artifacts_leave_the_list_in_sql_and_a_taken_down_one_stays():
    async def body(pool):
        async def go(a):
            from routers import ask_artifacts as art
            orig_gate = a.gate
            try:
                _as(a, 7, ADMIN)
                made = []
                for cid in ("x" * 22, "y" * 22):
                    await a._save_turn(7, _art_conv(a, cid, tables=(ART_TABLE, SITE_TABLE)), None)
                    for item in ("sp1", "site1", "answer"):
                        made.append(_body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item=item)))["artifact"]["id"])
                # open, NO_PROJECT, kept, kept (taken down), left, left (taken down)
                for aid, restricted in zip(made, (None, "*", "kept", "kept", "left", "left")):
                    await pool.execute("UPDATE ask_artifact SET restricted_to = $2 WHERE id = $1", aid, restricted)
                for aid in (made[3], made[5]):
                    await pool.execute("UPDATE ask_artifact SET taken_down_at = now(), taken_down_reason = 'r' "
                                       "WHERE id = $1", aid)
                conn = await asyncpg.connect(DSN)
                try:
                    in_sql = {r["id"] for r in await conn.fetch(art.LIST_SQL, 7, None, 500, "*", False, ["kept"])}
                    assert in_sql == set(made[:4]), "the SQL leaves the left project's out, taken down or not"
                    assert {r["id"] for r in await conn.fetch(art.LIST_SQL, 7, None, 500, "*", True, [])} == set(made)
                    assert {r["id"] for r in await conn.fetch(art.LIST_SQL, 8, None, 500, "*", True, [])} == set()
                finally:
                    await conn.close()
                _as(a, 7, KEPT)
                listed = {x["id"]: x for x in _body(await art.list_artifacts(_Req(), None))["artifacts"]}
                assert set(listed) == set(made[:4])
                assert listed[made[3]]["taken_down"] and listed[made[3]]["taken_down_reason"] == "r", \
                    "a taken-down artifact stays in its owner's list, with the reason"
            finally:
                a.gate = orig_gate
        return await _with_pm(pool, go)
    run(body)


# ── a settle that fails part-way is finished by its retry (review 2026-11-20 M14) ──

def _settle_flaky(a, charge, outcome, fail_times, conv=None, record=True, cost=0.004):
    """Settle through the router with file_answer failing its first `fail_times` calls (the
    tools write, the cost, the record, the turn: each is its own statement). Returns the
    responses: a raise is the 500 the chat service retries (gate.settle)."""
    from fastapi import BackgroundTasks
    real = answers.file_answer
    calls = {"n": 0}

    async def flaky(*args, **kw):
        calls["n"] += 1
        if calls["n"] <= fail_times:
            raise ConnectionError("pool closed")
        return await real(*args, **kw)
    a.answers.file_answer = flaky
    rec = a.RecordIn(question="q", answer="a.", model="m", tools=["get_spending"], conversation_id="c" * 12,
                     turn=1) if record else None
    body = a.SettleIn(charge_id=charge, outcome=outcome, cost_usd=cost, record=rec, conversation=conv)

    async def go():
        out = []
        try:
            for _ in range(3):          # gate.settle: the first try and two retries
                try:
                    r = await a.settle(body, BackgroundTasks(), KEY)
                except ConnectionError:
                    out.append("500")
                    continue
                out.append(r if isinstance(r, dict) else r.status_code)
                if isinstance(r, dict) or r.status_code == 409:
                    break
        finally:
            a.answers.file_answer = real
        return out
    return go()


def test_a_settle_that_fails_after_the_cost_is_counted_is_finished_by_the_retry(monkeypatch):
    monkeypatch.setenv("ASK_AGENT_KEY", KEY)
    monkeypatch.setattr(answers, "resolve", lambda *a, **k: asyncio.sleep(0, result=[]))

    async def body(pool):
        await _ticket(pool, "a" * 40, 7)
        await _redeem(pool, "a" * 40)
        charge = await pool.fetchval("SELECT id FROM ask_ticket WHERE token_hash = $1", ask.ticket_hash("a" * 40))

        async def fn(a):
            conv = _conv(a, "c" * 12, 1, "q", [])
            return await _settle_flaky(a, charge, "answered", 1, conv=conv)
        out = await _with_pm(pool, fn)
        assert out[0] == "500" and isinstance(out[1], dict), f"the retry was refused: {out}"
        assert out[1]["record_id"] is not None and out[1]["saved"] is True, out
        usage = await pool.fetchrow("SELECT questions, cost_usd::float8 AS c FROM ask_usage WHERE person_id = 7")
        assert usage["questions"] == 1 and abs(usage["c"] - 0.004) < 1e-9, "counted once, not twice"
        assert await pool.fetchval("SELECT count(*) FROM answer_record WHERE person_id = 7") == 1
        t = await pool.fetchrow("SELECT settle_open, uncounted, record_id FROM ask_ticket WHERE id = $1", charge)
        assert (t["settle_open"], t["uncounted"], t["record_id"]) == (False, False, out[1]["record_id"])
        assert await pool.fetchval("SELECT turns FROM ask_conversation WHERE id = $1", "c" * 12) == 1

        async def again(a):
            return await _settle_flaky(a, charge, "answered", 0)
        assert await _with_pm(pool, again) == [409], "finished: a later settle changes nothing"
    run(body)


def test_an_answered_settle_stopped_before_filing_is_filed_by_the_retry_and_a_held_filing_is_a_503(monkeypatch):
    # Review 2026-11-22 C2: SETTLE_SQL claimed the filing, so a settle that stopped before it
    # (a failing tools or cost write) kept the retry from filing for two minutes, and the retry
    # saved the turn with no record and answered 200.
    monkeypatch.setenv("ASK_AGENT_KEY", KEY)
    monkeypatch.setattr(answers, "resolve", lambda *a, **k: asyncio.sleep(0, result=[]))
    from fastapi import BackgroundTasks, HTTPException

    async def body(pool):
        for t in ("a" * 40, "b" * 40):
            await _ticket(pool, t, 7)
            await _redeem(pool, t)
        a_id, b_id = [await pool.fetchval("SELECT id FROM ask_ticket WHERE token_hash = $1", ask.ticket_hash(t))
                      for t in ("a" * 40, "b" * 40)]
        await pool.fetch(ask.SETTLE_SQL, a_id, "answered", 0.004)        # stopped right after it

        async def fn(a):
            return await _settle_flaky(a, a_id, "answered", 0)
        out = await _with_pm(pool, fn)
        assert isinstance(out[0], dict) and out[0]["record_id"] is not None, f"the retry did not file: {out}"
        assert await pool.fetchval("SELECT count(*) FROM answer_record WHERE person_id = 7") == 1
        assert await pool.fetchval("SELECT settle_open FROM ask_ticket WHERE id = $1", a_id) is False

        # Another settle is filing it right now: the retry says the record is owed, and saves nothing.
        await pool.fetch(ask.SETTLE_SQL, b_id, "answered", 0.004)
        await pool.execute("UPDATE ask_ticket SET filing_at = now() WHERE id = $1", b_id)

        async def held(a):
            rec = a.RecordIn(question="q", answer="a.", model="m", tools=[], conversation_id="d" * 12, turn=1)
            try:
                await a.settle(a.SettleIn(charge_id=b_id, outcome="answered", cost_usd=0.004, record=rec,
                                          conversation=_conv(a, "d" * 12, 1, "q", [])), BackgroundTasks(), KEY)
            except HTTPException as e:
                return e.status_code
            return "200"
        assert await _with_pm(pool, held) == 503
        assert await pool.fetchval("SELECT count(*) FROM ask_conversation WHERE id = $1", "d" * 12) == 0, "no turn without its record"
        assert await pool.fetchval("SELECT settle_open FROM ask_ticket WHERE id = $1", b_id) is True, "still owed"
        # Re-review 2026-11-23 C4: when the api starts, a claim held by a settle that died is released.
        await pool.execute(ask.RELEASE_DEAD_CLAIMS_SQL)
        assert await pool.fetchval("SELECT filing_at FROM ask_ticket WHERE id = $1", b_id) is None
    run(body)


def test_a_failed_settle_retried_gives_the_question_back_once_and_two_racing_count_once(monkeypatch):
    monkeypatch.setenv("ASK_AGENT_KEY", KEY)

    async def body(pool):
        for t in ("a" * 40, "b" * 40):
            await _ticket(pool, t, 7)
            await _redeem(pool, t)
        a_id, b_id = [await pool.fetchval("SELECT id FROM ask_ticket WHERE token_hash = $1", ask.ticket_hash(t))
                      for t in ("a" * 40, "b" * 40)]
        # A settle that stopped right after SETTLE_SQL (the api restarted under it).
        await pool.fetch(ask.SETTLE_SQL, a_id, "failed", 0.002)

        async def fn(a):
            return await _settle_flaky(a, a_id, "failed", 0, record=False, cost=0.002)
        out = await _with_pm(pool, fn)
        assert out == [{"record_id": None, "refunded": True, "saved": False}]
        assert await pool.fetchval("SELECT questions FROM ask_usage WHERE person_id = 7") == 1, "2 asked, 1 given back"
        # Two settles of one stopped charge, racing: the count lands once.
        await pool.fetch(ask.SETTLE_SQL, b_id, "out_of_scope", 0.003)
        await asyncio.gather(*(pool.execute(ask.COUNT_SQL, 7, DAY, 0.003, 0, False, b_id) for _ in range(5)))
        c = await pool.fetchval("SELECT cost_usd::float8 FROM ask_usage WHERE person_id = 7")
        assert abs(c - 0.005) < 1e-9, c
    run(body)


def test_a_public_count_refunds_the_device_and_the_ip_once(monkeypatch):
    async def body(pool):
        await _public_ticket(pool, "p" * 40, "device:a", "ip:n")
        await _redeem_public(pool, "p" * 40)
        charge = await pool.fetchval("SELECT id FROM ask_ticket WHERE token_hash = $1", ask.ticket_hash("p" * 40))
        await pool.fetch(ask.SETTLE_SQL, charge, "failed", 0.002)
        for _ in range(2):
            await pool.execute(ask.COUNT_PUBLIC_SQL, "device:a", DAY, 0.002, 1, True, charge, "ip:n")
        assert await _usage(pool, "device:a") == 0 and await _usage(pool, "ip:n") == 0
        assert abs(await pool.fetchval("SELECT cost_usd::float8 FROM ask_public_usage WHERE subject = 'device:a'")
                   - 0.002) < 1e-9
        assert await pool.fetchval("SELECT refunded FROM ask_ticket WHERE id = $1", charge) is True
    run(body)


# ── saved artifacts (design study 2026-11-21, A3) ───────────────────────────

ART_TABLE = {"kind": "table", "tool": "get_spending", "id": "sp1", "title": "Sample: paid by vendor",
             "columns": [{"key": "vendor", "label": "Vendor", "format": "text"},
                         {"key": "paid", "label": "Paid", "format": "money"}],
             "rows": [{"vendor": "Sample Carting", "paid": 100}], "tiles": [], "total_rows": 1,
             "source_url": "", "note": "", "call": {"tool": "get_spending", "args": {"vendor": "Sample Carting"}}}
SITE_TABLE = {**ART_TABLE, "id": "site1", "tool": "read_site_document", "call": None}


def _art_conv(a, cid, sources=(), tables=(ART_TABLE,)):
    return a.ConversationIn(id=cid, turn=1, history=[], entry=a.TurnIn(
        question="Who did Sanitation pay?", answer="Sample Carting was paid $100.", tools=["get_spending"],
        artifacts=list(tables), sources=list(sources)))


def _as(a, pid, grants=None):
    async def gate(request, role, scope=None):
        import types
        return {}, types.SimpleNamespace(id=pid, may=lambda r: True,
                                         grants=grants if grants is not None else GRANTS.get(pid, ADMIN))
    a.gate = gate


def _body(resp):
    return json.loads(resp.body)


def test_save_copies_from_the_callers_own_transcript_and_saving_twice_opens_the_first():
    async def body(pool):
        async def go(a):
            from routers import ask_artifacts as art
            orig_gate = a.gate
            try:
                cid = "s" * 22
                await a._save_turn(7, _art_conv(a, cid), 41)
                _as(a, 8)                                   # someone else names 7's conversation
                with pytest.raises(Exception) as e:
                    await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="sp1"))
                assert e.value.status_code == 404 and "gone" in e.value.detail
                _as(a, 7)
                r = await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="sp1"))
                first = _body(r)["artifact"]
                assert r.status_code == 201 and r.headers["cache-control"] == "no-store, private"
                assert first["kind"] == "table" and first["title"] == "Sample: paid by vendor" and not first["restricted"]
                v = _body(await art.read(_Req(), first["id"], None))["version"]
                assert v["content"]["data"]["rows"] == [{"vendor": "Sample Carting", "vendor__text": "", "paid": 100, "paid__text": ""}]
                assert v["content"]["call"] == {"tool": "get_spending", "args": {"vendor": "Sample Carting"}}
                assert v["made_by"] == "save" and v["n"] == 1
                again = await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="sp1"))
                assert again.status_code == 200 and _body(again)["artifact"]["id"] == first["id"]
                with pytest.raises(Exception) as e:
                    await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="not-a-table"))
                assert e.value.status_code == 404
                doc = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="answer", title="My note")))["artifact"]
                dv = _body(await art.read(_Req(), doc["id"], None))["version"]["content"]
                assert doc["kind"] == "doc" and doc["title"] == "My note" and not doc["restricted"]
                assert dv["body_md"] == "Sample Carting was paid $100." and dv["tables"][0]["call"]["tool"] == "get_spending"
                assert await pool.fetchval("SELECT count(*) FROM ask_artifact WHERE owner_person_id = 7") == 2
            finally:
                a.gate = orig_gate
        return await _with_pm(pool, go)
    run(body)


def test_a_double_click_on_save_keeps_one_artifact():
    async def body(pool):
        async def go(a):
            from routers import ask_artifacts as art
            orig_gate = a.gate
            try:
                cid = "d" * 22
                await a._save_turn(7, _art_conv(a, cid), None)
                _as(a, 7)
                r1, r2 = await asyncio.gather(*(art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="sp1"))
                                                for _ in range(2)))
                assert sorted((r1.status_code, r2.status_code)) == [200, 201]
                assert _body(r1)["artifact"]["id"] == _body(r2)["artifact"]["id"]
                assert await pool.fetchval("SELECT count(*) FROM ask_artifact WHERE owner_person_id = 7") == 1
                with pytest.raises(Exception) as e:
                    await art.read(_Req(), "Z" * 16, None)
                assert e.value.status_code == 404 and e.value.headers["Cache-Control"] == "no-store, private"
            finally:
                a.gate = orig_gate
        return await _with_pm(pool, go)
    run(body)


def test_someone_elses_artifact_reads_like_a_missing_one():
    async def body(pool):
        async def go(a):
            from routers import ask_artifacts as art
            orig_gate = a.gate
            try:
                cid = "m" * 22
                await a._save_turn(7, _art_conv(a, cid), None)
                _as(a, 7)
                aid = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="sp1")))["artifact"]["id"]
                _as(a, 8)
                for call in (lambda: art.read(_Req(), aid, None), lambda: art.rename(_Req(), art.TitleIn(title="x"), aid),
                             lambda: art.delete(_Req(), aid), lambda: art.copy(_Req(), aid),
                             lambda: art.restore(_Req(), aid, 1), lambda: art.read(_Req(), "Z" * 16, None)):
                    with pytest.raises(Exception) as e:
                        await call()
                    assert e.value.status_code == 404 and e.value.detail == "no such artifact"
                assert _body(await art.list_artifacts(_Req(), None))["artifacts"] == []
                assert await pool.fetchval("SELECT title FROM ask_artifact WHERE id = $1", aid) == "Sample: paid by vendor"
            finally:
                a.gate = orig_gate
        return await _with_pm(pool, go)
    run(body)


def test_project_material_is_restricted_and_a_copy_keeps_the_restriction():
    async def body(pool):
        async def go(a):
            from routers import ask_artifacts as art
            orig_gate = a.gate
            try:
                cid = "p" * 22
                await a._save_turn(7, _art_conv(a, cid, sources=[{"n": 1, "kind": "document", "title": "Site page"}],
                                                tables=(ART_TABLE, SITE_TABLE)), None, project="csr")
                _as(a, 7)
                table = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="sp1")))["artifact"]
                site = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="site1")))["artifact"]
                doc = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="answer")))["artifact"]
                assert not table["restricted"], "an open MCP tool's table stays open in a project chat"
                assert site["restricted_to"] == "csr" and doc["restricted_to"] == "csr"
                cp = _body(await art.copy(_Req(), doc["id"]))["artifact"]
                assert cp["restricted_to"] == "csr" and cp["origin_conversation"] is None
                assert cp["title"].startswith("Copy of ")
            finally:
                a.gate = orig_gate
        return await _with_pm(pool, go)
    run(body)


def test_restore_makes_a_new_newest_version_and_rename_changes_only_the_title():
    async def body(pool):
        async def go(a):
            from routers import ask_artifacts as art
            orig_gate = a.gate
            try:
                cid = "r" * 22
                await a._save_turn(7, _art_conv(a, cid), None)
                _as(a, 7)
                aid = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="sp1")))["artifact"]["id"]
                # a second version, as an edit (B1) will write it
                await pool.execute("INSERT INTO ask_artifact_version (artifact_id, n, content, made_by, sha256) "
                                   "VALUES ($1, 2, $2::jsonb, 'view', repeat('0', 64))", aid, json.dumps({"data": {}}))
                await pool.execute("UPDATE ask_artifact SET head_version = 2 WHERE id = $1", aid)
                out = _body(await art.restore(_Req(), aid, 1))["artifact"]
                assert out["head_version"] == 3
                got = _body(await art.read(_Req(), aid, None))
                assert got["version"]["n"] == 3 and got["version"]["made_by"] == "restore" and got["version"]["note"] == "from version 1"
                assert got["version"]["content"]["data"]["title"] == "Sample: paid by vendor"
                assert [v["n"] for v in got["versions"]] == [3, 2, 1]
                assert _body(await art.read(_Req(), aid, 2))["version"]["n"] == 2
                renamed = _body(await art.rename(_Req(), art.TitleIn(title="  New   name "), aid))["artifact"]
                assert renamed["title"] == "New name" and renamed["head_version"] == 3
            finally:
                a.gate = orig_gate
        return await _with_pm(pool, go)
    run(body)


def test_a_view_writes_a_version_never_changes_the_data_and_refuses_a_stale_base():
    async def body(pool):
        async def go(a):
            from routers import ask_artifacts as art
            orig_gate = a.gate
            try:
                cid = "v" * 22
                two = {**ART_TABLE, "rows": [{"vendor": "Sample Carting", "paid": 100}, {"vendor": "Sample Salt", "paid": 300}],
                       "total_rows": 2, "tiles": [{"label": "Paid", "text": "$400"}]}
                await a._save_turn(7, _art_conv(a, cid, tables=(two,)), None)
                _as(a, 7)
                aid = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="sp1")))["artifact"]["id"]
                saved = await pool.fetchval("SELECT content FROM ask_artifact_version WHERE artifact_id = $1 AND n = 1", aid)
                view = {"sort": {"key": "paid", "dir": "desc"}, "columns": ["vendor", "paid"],
                        "filters": [{"key": "paid", "op": "gt", "value": 150}], "chart": {"kind": "column", "label": "vendor", "value": "paid"}}
                out = _body(await art.set_view(_Req(), art.ViewIn(base_version=1, view=view), aid))
                assert out["changed"] and out["artifact"]["head_version"] == 2
                assert out["shown"]["table"]["rows"] == [{"vendor": "Sample Salt", "vendor__text": "", "paid": 300, "paid__text": ""}]
                assert out["shown"]["table"]["tiles"] == [], "tiles summarise the whole lookup"
                got = _body(await art.read(_Req(), aid, None))["version"]
                assert got["made_by"] == "view" and got["note"] == ("Showing only rows where Paid is over 150; "
                                                                  "Sorted by Paid, highest first; Made it a column chart of Paid")
                assert "columns" not in got["content"]["view"], "every column in the saved order is no setting"
                c2 = got["content"]
                assert c2["data"] == json.loads(saved)["data"], "a view never changes the stored data"
                assert c2["shown"]["table"]["chart"] == {"kind": "column", "label": "vendor", "value": "paid"}
                assert c2["shown"]["rows_saved"] == 2 and c2["shown"]["rows_matching"] == 1
                # the same view again: no new version
                again = _body(await art.set_view(_Req(), art.ViewIn(base_version=2, view=view), aid))
                assert not again["changed"] and again["artifact"]["head_version"] == 2
                # a stale tab
                with pytest.raises(Exception) as e:
                    await art.set_view(_Req(), art.ViewIn(base_version=1, view={"limit": 1}), aid)
                assert e.value.status_code == 409 and "another tab" in e.value.detail
                # an unknown column, said in words, and nothing written
                with pytest.raises(Exception) as e:
                    await art.set_view(_Req(), art.ViewIn(base_version=2, view={"columns": ["agency"]}), aid)
                assert e.value.status_code == 422 and "Vendor, Paid" in e.value.detail
                assert await pool.fetchval("SELECT head_version FROM ask_artifact WHERE id = $1", aid) == 2
                # restore brings the saved view back as version 3
                assert _body(await art.restore(_Req(), aid, 1))["artifact"]["head_version"] == 3
                back = _body(await art.read(_Req(), aid, None))["version"]["content"]
                assert back["view"] == {} and len(back["shown"]["table"]["rows"]) == 2
                # a document's table, named by its id
                doc = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="answer")))["artifact"]["id"]
                d = _body(await art.set_view(_Req(), art.ViewIn(base_version=1, view={"limit": 1}, table_id="sp1"), doc))
                assert d["changed"] and len(d["shown"]["table"]["rows"]) == 1
                with pytest.raises(Exception) as e:
                    await art.set_view(_Req(), art.ViewIn(base_version=2, view={"limit": 1}, table_id="nope"), doc)
                assert e.value.status_code == 404
                # someone else's: the same 404 as a missing one
                _as(a, 8)
                with pytest.raises(Exception) as e:
                    await art.set_view(_Req(), art.ViewIn(base_version=3, view={"limit": 1}), aid)
                assert e.value.status_code == 404
            finally:
                a.gate = orig_gate
        return await _with_pm(pool, go)
    run(body)


def test_an_artifact_chat_turn_redeems_its_artifact_writes_a_version_and_keeps_its_thread_out_of_chats(monkeypatch):
    monkeypatch.setenv("ASK_AGENT_KEY", KEY)
    monkeypatch.setattr(answers, "resolve", lambda *a, **k: asyncio.sleep(0, result=[]))

    async def body(pool):
        async def go(a):
            from fastapi import BackgroundTasks
            from routers import ask_artifacts as art
            orig_gate = a.gate
            try:
                cid = "w" * 22
                await a._save_turn(7, _art_conv(a, cid), None)
                _as(a, 7)
                aid = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="sp1")))["artifact"]["id"]
                doc = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="answer")))["artifact"]["id"]
                assert await art.editable_by_chat(7, aid)
                assert not await art.editable_by_chat(8, aid), "someone else's"
                assert await art.editable_by_chat(7, doc), "documents too, since B4"

                async def ticket(token, person, artifact):
                    await _ticket(pool, token, person)
                    await pool.execute("UPDATE ask_ticket SET artifact = $2 WHERE token_hash = $1",
                                       ask.ticket_hash(token), artifact)

                # redeem hands over the artifact as it stands, on the default model
                await ticket("e" * 40, 7, aid)
                out = await a.redeem(a.RedeemIn(ticket="e" * 40, model="gemini"), KEY)
                assert out["model"] == "default" and out["artifact"]["id"] == aid and out["artifact"]["head_version"] == 1
                assert out["artifact"]["table"]["values"]["vendor"] == ["Sample Carting"]
                assert out["artifact"]["thread_id"] is None and out["conversation"] is None
                charge = await pool.fetchval("SELECT id FROM ask_ticket WHERE token_hash = $1", ask.ticket_hash("e" * 40))
                thread = "t" * 22
                conv = a.ConversationIn(id=thread, turn=1, history=[{"role": "user", "content": "hide paid"}],
                                        entry=a.TurnIn(question="hide paid", answer="Hid Paid.", tools=["set_view"]))
                rec = a.RecordIn(question="hide paid", answer="Hid Paid.", model="m", tools=["set_view"],
                                 conversation_id=thread, turn=1)
                settled = await a.settle(a.SettleIn(charge_id=charge, outcome="answered", cost_usd=0.0001, record=rec,
                                                    conversation=conv, artifact=a.ArtifactEditIn(
                                                        id=aid, base_version=1, view={"columns": ["vendor"]})),
                                         BackgroundTasks(), KEY)
                assert settled["artifact"] == {"version": 2, "note": "Hid Paid"} and settled["saved"]
                got = _body(await art.read(_Req(), aid, None))
                assert got["version"]["made_by"] == "chat" and got["version"]["content"]["view"] == {"columns": ["vendor"]}
                assert got["thread"]["id"] == thread and got["thread"]["turns"][0]["artifact_version"] == 2
                # E3: an artifact ticket from the chat it came from continues this thread; never someone else's
                assert await art.artifact_thread(7, aid) == thread and await art.artifact_thread(8, aid) is None
                # the thread is not a chat: not listed, not readable or continued as one
                listed = json.loads((await a.conversations(_Req(), 100, False)).body)["conversations"]
                assert thread not in [c["id"] for c in listed] and cid in [c["id"] for c in listed]
                with pytest.raises(Exception) as e:
                    await a.conversation(_Req(), thread)
                assert e.value.status_code == 404
                await _ticket(pool, "n" * 40, 7)                 # a plain chat ticket
                r = await a.redeem(a.RedeemIn(ticket="n" * 40, conversation_id=thread), KEY)
                assert json.loads(r.body)["code"] == "conversation_expired"

                # the follow-up continues the thread; a stale base writes nothing and says why
                await ticket("f" * 40, 7, aid)
                out = await a.redeem(a.RedeemIn(ticket="f" * 40, conversation_id=thread), KEY)
                assert out["conversation"]["turns"] == 1 and out["artifact"]["thread_id"] == thread
                charge = await pool.fetchval("SELECT id FROM ask_ticket WHERE token_hash = $1", ask.ticket_hash("f" * 40))
                conv2 = a.ConversationIn(id=thread, turn=2, history=[], entry=a.TurnIn(question="sort", answer="Sorted."))
                settled = await a.settle(a.SettleIn(charge_id=charge, outcome="answered", cost_usd=0.0001,
                                                    record=rec.model_copy(update={"turn": 2}), conversation=conv2,
                                                    artifact=a.ArtifactEditIn(id=aid, base_version=1, view={"limit": 1})),
                                         BackgroundTasks(), KEY)
                assert settled["artifact"] == {"version": None, "refused": "changed"}
                turns = _body(await art.read(_Req(), aid, None))["thread"]["turns"]
                assert turns[1]["artifact_version"] is None and "changed in another tab" in turns[1]["answer"]
                assert await pool.fetchval("SELECT head_version FROM ask_artifact WHERE id = $1", aid) == 2

                # a change on a ticket that named no artifact is never written
                await _ticket(pool, "g" * 40, 7)
                await a.redeem(a.RedeemIn(ticket="g" * 40), KEY)
                charge = await pool.fetchval("SELECT id FROM ask_ticket WHERE token_hash = $1", ask.ticket_hash("g" * 40))
                settled = await a.settle(a.SettleIn(charge_id=charge, outcome="answered", cost_usd=0.0001, record=rec,
                                                    artifact=a.ArtifactEditIn(id=aid, base_version=2, view={"limit": 1})),
                                         BackgroundTasks(), KEY)
                assert "artifact" not in settled
                assert await pool.fetchval("SELECT head_version FROM ask_artifact WHERE id = $1", aid) == 2

                # someone else's ticket naming it, or a deleted artifact, costs no question
                await ticket("h" * 40, 8, aid)
                r = await a.redeem(a.RedeemIn(ticket="h" * 40), KEY)
                assert json.loads(r.body)["code"] == "artifact_gone"
                await art.delete(_Req(), aid)
                assert await pool.fetchval("SELECT count(*) FROM ask_conversation WHERE id = $1", thread) == 0, \
                    "its thread goes with it"
            finally:
                a.gate = orig_gate
        return await _with_pm(pool, go)
    run(body)


def test_run_again_writes_todays_table_keeps_the_view_stores_no_failure_and_stops_at_twenty(monkeypatch):
    monkeypatch.setenv("ASK_AGENT_KEY", KEY)
    monkeypatch.setattr(answers, "resolve", lambda *a, **k: asyncio.sleep(0, result=[]))

    async def body(pool):
        async def go(a):
            import types
            from fastapi import BackgroundTasks
            from routers import ask_artifacts as art
            orig_gate, orig_mc = a.gate, art.mcpcall
            calls, reply = [], {"rows": [{"vendor": "Sample Carting", "paid": 150}, {"vendor": "Sample Salt", "paid": 90}]}

            class Err(RuntimeError):
                pass

            async def call_tool(tool, args):
                calls.append((tool, args))
                if reply.get("fail"):
                    raise Err("down")
                return {"isError": False, "structuredContent": {"artifacts": [
                    {**{k: v for k, v in ART_TABLE.items() if k not in ("call", "tool")}, "rows": reply["rows"], "total_rows": 2}]}}
            art.mcpcall = types.SimpleNamespace(call_tool=call_tool, McpCallError=Err)
            try:
                cid = "x" * 22
                site_called = {**SITE_TABLE, "call": {"tool": "read_site_document", "args": {"doc": "plan"}}}
                await a._save_turn(7, _art_conv(a, cid, tables=(ART_TABLE, site_called)), None)
                _as(a, 7)
                aid = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="sp1")))["artifact"]["id"]
                await art.set_view(_Req(), art.ViewIn(base_version=1, view={"sort": {"key": "paid", "dir": "asc"}}), aid)

                out = _body(await art.rerun(_Req(), art.RerunIn(base_version=2), aid))
                assert out["version"] == 3 and out["note"] == "Ran the lookup again"
                assert calls == [("get_spending", {"vendor": "Sample Carting"})], "the recorded lookup, as recorded"
                got = _body(await art.read(_Req(), aid, None))["version"]
                c = got["content"]
                assert got["made_by"] == "rerun" and c["view"] == {"sort": {"key": "paid", "dir": "asc"}}, "the view is kept"
                assert [r["paid"] for r in c["shown"]["table"]["rows"]] == [90, 150], "today's rows, through the view"
                assert c["call"] == {"tool": "get_spending", "args": {"vendor": "Sample Carting"}} and c["as_of"]
                assert c["rerunnable"] is True

                # changed arguments, recorded on the new version
                out = _body(await art.rerun(_Req(), art.RerunIn(base_version=3, args={"vendor": "Sample Salt"}), aid))
                assert out["note"] == "Ran the lookup again with vendor: Sample Salt"
                assert calls[-1] == ("get_spending", {"vendor": "Sample Salt"})

                # a failed lookup writes nothing, and still counts toward the day's re-runs
                reply["fail"] = True
                with pytest.raises(Exception) as e:
                    await art.rerun(_Req(), art.RerunIn(base_version=4), aid)
                assert e.value.status_code == 502 and "nothing was changed" in e.value.detail
                assert await pool.fetchval("SELECT head_version FROM ask_artifact WHERE id = $1", aid) == 4
                reply.pop("fail")
                # a stale tab
                with pytest.raises(Exception) as e:
                    await art.rerun(_Req(), art.RerunIn(base_version=3), aid)
                assert e.value.status_code == 409

                # a project tool's table is never run again
                site = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="site1")))["artifact"]["id"]
                with pytest.raises(Exception) as e:
                    await art.rerun(_Req(), art.RerunIn(base_version=1), site)
                assert e.value.status_code == 422
                assert _body(await art.read(_Req(), site, None))["version"]["content"]["rerunnable"] is False

                # the artifact chat's rerun_lookup comes through settle to the same place
                await _ticket(pool, "r" * 40, 7)
                await pool.execute("UPDATE ask_ticket SET artifact = $2 WHERE token_hash = $1", ask.ticket_hash("r" * 40), aid)
                red = await a.redeem(a.RedeemIn(ticket="r" * 40), KEY)
                assert red["artifact"]["call"] == {"tool": "get_spending", "args": {"vendor": "Sample Salt"}}
                charge = await pool.fetchval("SELECT id FROM ask_ticket WHERE token_hash = $1", ask.ticket_hash("r" * 40))
                thread = "q" * 22
                conv = a.ConversationIn(id=thread, turn=1, history=[], entry=a.TurnIn(question="for Sample Carting", answer="Ran the lookup again."))
                rec = a.RecordIn(question="q", answer="a", model="m", tools=["rerun_lookup"], conversation_id=thread, turn=1)
                settled = await a.settle(a.SettleIn(charge_id=charge, outcome="answered", cost_usd=0.0001, record=rec, conversation=conv,
                                                    artifact=a.ArtifactEditIn(id=aid, base_version=4, rerun={"args": {"vendor": "Sample Carting"}})),
                                         BackgroundTasks(), KEY)
                assert settled["artifact"] == {"version": 5, "note": "Ran the lookup again with vendor: Sample Carting"}
                turns = _body(await art.read(_Req(), aid, None))["thread"]["turns"]
                assert turns[0]["answer"] == "Ran the lookup again with vendor: Sample Carting."
                with pytest.raises(Exception):
                    a.ArtifactEditIn(id=aid, base_version=5, view={}, rerun={"args": {}})   # exactly one

                # twenty a day, failures counted: 4 so far (3 here + 1 through the chat)
                await pool.execute("UPDATE ask_artifact_rerun SET runs = 20 WHERE person_id = 7")
                with pytest.raises(Exception) as e:
                    await art.rerun(_Req(), art.RerunIn(base_version=5), aid)
                assert e.value.status_code == 429 and "20 lookups" in e.value.detail
                assert len(calls) == 4, "refused before any lookup (and a stale tab never looked)"
            finally:
                a.gate, art.mcpcall = orig_gate, orig_mc
        return await _with_pm(pool, go)
    run(body)


def test_a_document_chat_turn_writes_checked_text_its_tables_and_evidence(monkeypatch):
    monkeypatch.setenv("ASK_AGENT_KEY", KEY)
    monkeypatch.setattr(answers, "resolve", lambda *a, **k: asyncio.sleep(0, result=[]))

    async def body(pool):
        async def go(a):
            from fastapi import BackgroundTasks
            from routers import ask_artifacts as art
            orig_gate = a.gate
            try:
                cid = "d" * 22
                await a._save_turn(7, _art_conv(a, cid), None)
                _as(a, 7)
                doc = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="answer")))["artifact"]["id"]
                await _ticket(pool, "j" * 40, 7)
                await pool.execute("UPDATE ask_ticket SET artifact = $2 WHERE token_hash = $1", ask.ticket_hash("j" * 40), doc)
                red = await a.redeem(a.RedeemIn(ticket="j" * 40), KEY)
                d = red["artifact"]
                assert d["kind"] == "doc" and d["doc"]["body_md"] == "Sample Carting was paid $100."
                assert [t["id"] for t in d["doc"]["tables"]] == ["sp1"] and d["doc"]["evidence"] == []
                assert "get_spending" in d["lookup_tools"] and "read_site_document" not in d["lookup_tools"]
                assert d["doc"]["sources_max"] == 0
                charge = await pool.fetchval("SELECT id FROM ask_ticket WHERE token_hash = $1", ask.ticket_hash("j" * 40))
                new_table = {**ART_TABLE, "id": "sp9", "title": "Sample: FY2027"}
                thread = "k" * 22
                conv = a.ConversationIn(id=thread, turn=1, history=[], entry=a.TurnIn(
                    question="add 2027", answer="Changed the text in one place; added a table."))
                rec = a.RecordIn(question="q", answer="a", model="m", tools=["get_spending", "edit_text"],
                                 conversation_id=thread, turn=1)
                edit = a.ArtifactEditIn(id=doc, base_version=1, doc={
                    "body_md": "Sample Carting was paid $100, and $90 in FY2027.[^4] Sample.[^1]", "removed": [{"sentence": "x", "figures": ["$5"]}],
                    "tables_add": [new_table], "tables_remove": ["sp1"], "evidence_add": ["Sample Carting FY2027: 90"],
                    "sources_add": [{"n": 1, "kind": "city", "title": "Spending: Sample", "link": "https://databook.nyc/v/1-sample"}]})
                settled = await a.settle(a.SettleIn(charge_id=charge, outcome="answered", cost_usd=0.0001, record=rec,
                                                    conversation=conv, artifact=edit), BackgroundTasks(), KEY)
                assert settled["artifact"]["version"] == 2
                v = _body(await art.read(_Req(), doc, None))
                c = v["version"]["content"]
                assert v["version"]["made_by"] == "chat" and c["body_md"].endswith("$90 in FY2027. Sample.[^1]"), \
                    "a footnote mark with no source behind it is taken out; one the chat's lookup backs stays"
                assert [(x["n"], x["kind"], x["link"]) for x in c["sources"]] == [(1, "city", "https://databook.nyc/v/1-sample")]
                assert [t["data"]["id"] for t in c["tables"]] == ["sp9"] and c["removed"][0]["sentence"] == "x"
                assert json.loads(await pool.fetchval("SELECT evidence FROM ask_artifact_version WHERE artifact_id = $1 AND n = 2",
                                                      doc)) == ["Sample Carting FY2027: 90"]
                assert v["thread"]["turns"][0]["answer"] == "Changed the text in one place; added a table."
                assert v["artifact"]["restricted"] is False, "an open tool's table keeps it open"

                # a table from a tool that is not open makes it restricted, for good
                await _ticket(pool, "l" * 40, 7)
                await pool.execute("UPDATE ask_ticket SET artifact = $2 WHERE token_hash = $1", ask.ticket_hash("l" * 40), doc)
                await a.redeem(a.RedeemIn(ticket="l" * 40, conversation_id=thread), KEY)
                charge = await pool.fetchval("SELECT id FROM ask_ticket WHERE token_hash = $1", ask.ticket_hash("l" * 40))
                edit = a.ArtifactEditIn(id=doc, base_version=2, doc={"body_md": "Sample text.", "tables_add": [SITE_TABLE]})
                conv2 = a.ConversationIn(id=thread, turn=2, history=[], entry=a.TurnIn(question="q", answer="a"))
                settled = await a.settle(a.SettleIn(charge_id=charge, outcome="answered", cost_usd=0.0001,
                                                    record=rec.model_copy(update={"turn": 2}), conversation=conv2, artifact=edit),
                                         BackgroundTasks(), KEY)
                assert settled["artifact"]["version"] == 3
                assert _body(await art.read(_Req(), doc, None))["artifact"]["restricted"] is True
                # an empty text, or a stale base, writes nothing
                assert (await art.write_doc_version(7, doc, 3, {"body_md": "  "}))["refused"] == "invalid"
                assert (await art.write_doc_version(7, doc, 1, {"body_md": "New."}))["refused"] == "changed"
                assert (await art.write_doc_version(8, doc, 3, {"body_md": "New."}))["refused"] == "gone"
            finally:
                a.gate = orig_gate
        return await _with_pm(pool, go)
    run(body)


def test_typed_text_is_a_marked_version_of_a_document_only():
    async def body(pool):
        async def go(a):
            from routers import ask_artifacts as art
            orig_gate = a.gate
            try:
                cid = "y" * 22
                await a._save_turn(7, _art_conv(a, cid), None)
                _as(a, 7)
                doc = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="answer")))["artifact"]["id"]
                table = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="sp1")))["artifact"]["id"]
                out = _body(await art.set_text(_Req(), art.TextIn(base_version=1, body_md="My words.\r\n\n<script>x</script>"), doc))
                assert out["changed"] and out["artifact"]["head_version"] == 2
                v = _body(await art.read(_Req(), doc, None))["version"]
                assert v["made_by"] == "manual" and v["content"]["human_edited"] is True
                assert v["content"]["body_md"] == "My words.\n\n<script>x</script>", "stored as typed; the page escapes it"
                assert v["content"]["sources"] == [] and "removed" in v["content"], "the rest of the document stays"
                assert not _body(await art.set_text(_Req(), art.TextIn(base_version=2, body_md="My words.\n\n<script>x</script>"), doc))["changed"]
                for base, aid, code in ((1, doc, 409), (1, table, 422)):
                    with pytest.raises(Exception) as e:
                        await art.set_text(_Req(), art.TextIn(base_version=base, body_md="x"), aid)
                    assert e.value.status_code == code
                _as(a, 8)
                with pytest.raises(Exception) as e:
                    await art.set_text(_Req(), art.TextIn(base_version=2, body_md="theirs"), doc)
                assert e.value.status_code == 404
            finally:
                a.gate = orig_gate
        return await _with_pm(pool, go)
    run(body)


def test_deleting_a_chat_keeps_its_artifacts_and_clears_the_link_and_the_account_takes_them():
    async def body(pool):
        async def go(a):
            from routers import ask_artifacts as art
            orig_gate = a.gate
            try:
                cid = "k" * 22
                await a._save_turn(7, _art_conv(a, cid), None)
                _as(a, 7)
                aid = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="sp1")))["artifact"]["id"]
                listed = _body(await art.list_artifacts(_Req(), None))["artifacts"]
                assert listed[0]["chat_exists"] is True
                assert (await a.delete_conversation(_Req(), cid))["artifacts_kept"] == 1
                got = _body(await art.read(_Req(), aid, None))
                assert got["artifact"]["origin_conversation"] is None and got["chat_title"] is None
                assert _body(await art.list_artifacts(_Req(), "table"))["artifacts"][0]["id"] == aid
                assert _body(await art.list_artifacts(_Req(), "doc"))["artifacts"] == []
                assert (await a.forget_person(7, account=False))["artifacts_deleted"] == 0
                assert await pool.fetchval("SELECT count(*) FROM ask_artifact") == 1, "clearing history keeps them"
                assert (await a.forget_person(7, account=True))["artifacts_deleted"] == 1
                assert await pool.fetchval("SELECT count(*) FROM ask_artifact_version") == 0, "versions go with it"
            finally:
                a.gate = orig_gate
        return await _with_pm(pool, go)
    run(body)


def test_old_versions_past_the_cap_go_but_never_the_shared_or_previewed_one():
    """Review 2026-11-22 C6: versions were unbounded full copies. PRUNE_SQL keeps the newest
    MAX_VERSIONS plus the version a link shows and any a live preview link pins."""
    async def body(pool):
        aa = _real("askartifacts")
        from routers import ask_artifacts as art
        async with pool.acquire() as c:
            await aa.ensure(c)
            await c.execute("INSERT INTO ask_artifact (id, owner_person_id, kind, title, head_version, shared_version, share) "
                            "VALUES ('Ab3dEf6hIj9kLm2n', 7, 'table', 'Sample', 12, 2, 'public')")
            for n in range(1, 13):
                await c.execute(art.VERSION_SQL, "Ab3dEf6hIj9kLm2n", n, "{}", None, "view", None, "0" * 64)
            await c.execute("INSERT INTO preview_link (token_hash, artifact_id, artifact_version, audience, created_by, expires_at) "
                            "VALUES ($1, 'Ab3dEf6hIj9kLm2n', 4, 'public', 7, now() + interval '1 day')", "a" * 64)
            await c.execute("INSERT INTO preview_link (token_hash, artifact_id, artifact_version, audience, created_by, expires_at, revoked_at) "
                            "VALUES ($1, 'Ab3dEf6hIj9kLm2n', 5, 'public', 7, now() + interval '1 day', now())", "b" * 64)
            await c.execute(art.PRUNE_SQL, "Ab3dEf6hIj9kLm2n", 5)
            kept = [r["n"] for r in await c.fetch("SELECT n FROM ask_artifact_version ORDER BY n")]
            assert kept == [2, 4, 8, 9, 10, 11, 12], kept      # newest 5, the shared one, the live preview's
            assert await c.fetchval(art.VERSIONS_TODAY_SQL, "Ab3dEf6hIj9kLm2n") == 7
    run(body)


def test_no_mcp_tool_reads_an_artifact():
    async def body(pool):
        aa = _real("askartifacts")
        async with pool.acquire() as c:
            await c.execute("DO $$ BEGIN CREATE ROLE databook_mcp; EXCEPTION WHEN duplicate_object THEN NULL; END $$")
            await aa.ensure(c)
            await c.execute("GRANT SELECT ON ask_artifact, ask_artifact_version TO databook_mcp")   # as a careless grant would
            assert await aa.ensure(c) is True
            for t in aa.TABLES:
                assert not await c.fetchval("SELECT has_table_privilege('databook_mcp', $1, 'SELECT')", t), t
            await c.execute("DROP TABLE preview_link, ask_artifact_version, ask_artifact")
            await c.execute("DROP ROLE databook_mcp")

def test_the_open_mcps_role_cannot_read_the_private_chat_tables():
    """Prod's default privileges give databook_mcp SELECT on every new table (seen 2026-11-22:
    it could read ask_conversation). _ensure takes the private ones back and checks it took."""
    async def body(pool):
        await pool.execute("DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'databook_mcp') "
                           "THEN CREATE ROLE databook_mcp; END IF; END $$")
        try:
            await pool.execute("ALTER DEFAULT PRIVILEGES GRANT SELECT ON TABLES TO databook_mcp")
            await pool.execute("DROP TABLE IF EXISTS " + ", ".join(ask.PRIVATE_TABLES))
            await pool.execute(ask.DDL)                         # made as prod made them: readable
            readable = "SELECT t FROM unnest($1::text[]) t WHERE has_table_privilege('databook_mcp', t, 'SELECT')"
            assert len(await pool.fetch(readable, list(ask.PRIVATE_TABLES))) == len(ask.PRIVATE_TABLES)
            orig, ask.PostgresModelAsync, ask._ensured = ask.PostgresModelAsync, _pm(pool), False
            try:
                await ask._ensure()
            finally:
                ask.PostgresModelAsync, ask._ensured = orig, False
            assert await pool.fetch(readable, list(ask.PRIVATE_TABLES)) == []
        finally:
            await pool.execute("ALTER DEFAULT PRIVILEGES REVOKE SELECT ON TABLES FROM databook_mcp")
            await pool.execute("DROP OWNED BY databook_mcp")
            await pool.execute("DROP ROLE databook_mcp")
    run(body)


def test_the_owners_preview_is_the_public_page_and_nobody_elses():
    """C1: the Preview draws from public_page (routers/artifact_share.py) at the newest
    version or the one asked for; someone else's artifact is the same 404 as a missing one."""
    async def body(pool):
        async def go(a):
            from routers import artifact_share as sh
            from routers import ask_artifacts as art
            orig_gate = a.gate
            try:
                cid = "w" * 22
                await a._save_turn(7, _art_conv(a, cid), None)
                _as(a, 7)
                aid = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="sp1")))["artifact"]["id"]
                await art.set_view(_Req(), art.ViewIn(base_version=1, view={"caption": "Sample only"}), aid)
                out = _body(await sh.owner_preview(_Req(), aid, None))
                assert out["page"]["version"] == 2 and out["page"]["caption"] == "Sample only" and out["head_version"] == 2
                assert out["page"]["byline"] == sh.ANONYMOUS and out["restricted"] is False
                assert "thread" not in out["page"] and "call" not in json.dumps(out["page"])
                assert _body(await sh.owner_preview(_Req(), aid, 1))["page"]["caption"] is None
                with pytest.raises(Exception) as e:
                    await sh.owner_preview(_Req(), aid, 9)
                assert e.value.status_code == 404
                _as(a, 8)
                with pytest.raises(Exception) as e:
                    await sh.owner_preview(_Req(), aid, None)
                assert e.value.status_code == 404 and e.value.detail == "no such artifact"
            finally:
                a.gate = orig_gate
        return await _with_pm(pool, go)
    run(body)


def _shares(sh, viewer=None):
    """artifact_share's two request checks, stood in for: the app's key, and a viewer."""
    async def key(request):
        return None

    async def who(request):
        return viewer
    sh._app_key, sh._viewer = key, who


def test_sharing_pins_a_version_survives_edits_until_update_and_stop_kills_the_link_for_good():
    """C2 end to end: share → the page shows the pinned version; an edit after sharing changes
    nothing until Update; Stop → the same 404 as an unknown token; sharing again makes a NEW
    link and the old one stays dead; only the hash is stored; a link share needs a viewer."""
    async def body(pool):
        async def go(a):
            import types
            from routers import artifact_share as sh
            from routers import ask_artifacts as art
            orig = (a.gate, sh._app_key, sh._viewer)
            try:
                cid = "s" * 22
                await a._save_turn(7, _art_conv(a, cid), None)
                _as(a, 7)
                _shares(sh)
                aid = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="sp1")))["artifact"]["id"]
                await pool.execute("DELETE FROM ask_artifact_share_day")
                out = _body(await sh.share(_Req(), sh.ShareIn(level="public"), aid))
                token = out["token"]
                assert out["share"] == "public" and out["shared_version"] == 1 and len(token) == 43
                stored = await pool.fetchrow("SELECT share_token_hash, shared_as FROM ask_artifact WHERE id = $1", aid)
                assert stored["share_token_hash"] == hashlib.sha256(token.encode()).hexdigest() and token not in json.dumps(dict(stored))
                assert stored["shared_as"] == sh.ANONYMOUS
                page = _body(await sh.read_shared(_Req(), sh.TokenIn(token=token)))
                assert page["page"]["version"] == 1 and page["artifact_id"] == aid and page["level"] == "public"

                # an edit after sharing does not change the shared page ...
                await art.set_view(_Req(), art.ViewIn(base_version=1, view={"caption": "A later edit"}), aid)
                assert _body(await sh.read_shared(_Req(), sh.TokenIn(token=token)))["page"]["caption"] is None
                # Re-review 2026-11-23 C2: a new link (lost it?) keeps the version viewers see.
                token = _body(await sh.share(_Req(), sh.ShareIn(level="public", new_link=True), aid))["token"]
                assert _body(await sh.read_shared(_Req(), sh.TokenIn(token=token)))["page"]["caption"] is None, \
                    "a new link never publishes a later draft"
                # ... until Update
                assert _body(await sh.share_update(_Req(), aid))["shared_version"] == 2
                assert _body(await sh.read_shared(_Req(), sh.TokenIn(token=token)))["page"]["caption"] == "A later edit"
                # changing the level keeps the link; a link share needs a signed-in viewer
                again = _body(await sh.share(_Req(), sh.ShareIn(level="link"), aid))
                assert again["token"] is None and again["share"] == "link"
                with pytest.raises(Exception) as e:
                    await sh.read_shared(_Req(), sh.TokenIn(token=token))
                assert e.value.status_code == 401
                _shares(sh, types.SimpleNamespace(id=99))
                assert _body(await sh.read_shared(_Req(), sh.TokenIn(token=token)))["level"] == "link"

                # stop: dead, and indistinguishable from unknown and malformed tokens
                await sh.share_stop(_Req(), aid)
                for t in (token, "x" * 43, "short-but-ok", "A" * 43):
                    with pytest.raises(Exception) as e:
                        await sh.read_shared(_Req(), sh.TokenIn(token=t))
                    assert e.value.status_code == 404 and e.value.detail == "not found", t
                # sharing again makes a new link; the old one stays dead
                new = _body(await sh.share(_Req(), sh.ShareIn(level="public"), aid))["token"]
                assert new != token
                assert _body(await sh.read_shared(_Req(), sh.TokenIn(token=new)))["page"]["version"] == 2
                with pytest.raises(Exception) as e:
                    await sh.read_shared(_Req(), sh.TokenIn(token=token))
                assert e.value.status_code == 404
                # E5: "always the latest": an edit shows at once, no Update; off again pins the newest
                assert _body(await sh.share(_Req(), sh.ShareIn(level="public", latest=True), aid))["share_latest"] is True
                await art.set_view(_Req(), art.ViewIn(base_version=2, view={"caption": "Shown at once"}), aid)
                assert _body(await sh.read_shared(_Req(), sh.TokenIn(token=new)))["page"]["caption"] == "Shown at once"
                out = _body(await sh.share(_Req(), sh.ShareIn(level="public", latest=False), aid))
                assert out["share_latest"] is False and out["shared_version"] == 3
                # E4: a signed-in viewer copies what the link shows; signed out, asked to sign in
                _shares(sh, None)
                with pytest.raises(Exception) as e:
                    await sh.copy_shared(_Req(), sh.TokenIn(token=new))
                assert e.value.status_code == 401
                _shares(sh, types.SimpleNamespace(id=42))
                copied = _body(await sh.copy_shared(_Req(), sh.TokenIn(token=new)))["artifact"]
                c = await pool.fetchrow("SELECT owner_person_id, restricted_to, origin_conversation FROM ask_artifact WHERE id = $1",
                                        copied["id"])
                assert dict(c) == {"owner_person_id": 42, "restricted_to": None, "origin_conversation": None}
                vc = json.loads(await pool.fetchval("SELECT content FROM ask_artifact_version WHERE artifact_id = $1", copied["id"]))
                assert vc["call"] is None and vc["view"] == {}, "no recorded lookup, no view: the table the page showed"
                assert vc["data"]["rows"] and vc["data"]["tool"] == "get_spending"
                assert await pool.fetchval("SELECT evidence FROM ask_artifact_version WHERE artifact_id = $1", copied["id"]) is None
                with pytest.raises(Exception) as e:
                    await sh.copy_shared(_Req(), sh.TokenIn(token="Z" * 43))
                assert e.value.status_code == 404
                # E2: embedding only for anyone-with-the-link; signed-in-only and Stop clear its sites
                emb = _body(await sh.share_embed(_Req(), sh.EmbedIn(origins=["https://Example.org/"]), aid))
                assert emb["embed_origins"] == ["https://example.org"]
                assert _body(await sh.read_shared(_Req(), sh.TokenIn(token=new)))["embed_origins"] == ["https://example.org"]
                with pytest.raises(Exception) as e:
                    await sh.share_embed(_Req(), sh.EmbedIn(origins=["http://example.org"]), aid)
                assert e.value.status_code == 422
                await sh.share(_Req(), sh.ShareIn(level="link"), aid)
                assert await pool.fetchval("SELECT embed_origins FROM ask_artifact WHERE id = $1", aid) is None
                with pytest.raises(Exception) as e:
                    await sh.share_embed(_Req(), sh.EmbedIn(origins=["https://example.org"]), aid)
                assert e.value.status_code == 409
                await sh.share(_Req(), sh.ShareIn(level="public"), aid)
                await sh.share_embed(_Req(), sh.EmbedIn(origins=["https://example.org"]), aid)
                # someone else cannot share, update or stop it
                _as(a, 8)
                for call in (lambda: sh.share(_Req(), sh.ShareIn(level="public"), aid),
                             lambda: sh.share_update(_Req(), aid), lambda: sh.share_stop(_Req(), aid)):
                    with pytest.raises(Exception) as e:
                        await call()
                    assert e.value.status_code == 404
            finally:
                a.gate, sh._app_key, sh._viewer = orig
        return await _with_pm(pool, go)
    run(body)


def test_restricted_never_gets_a_link_five_links_a_day_and_a_takedown_is_for_good():
    async def body(pool):
        async def go(a):
            import types
            from routers import artifact_share as sh
            from routers import ask_artifacts as art
            orig = (a.gate, sh._app_key, sh._viewer, sh._admin)
            try:
                cid = "r" * 22
                await a._save_turn(7, _art_conv(a, cid, sources=[{"n": 1, "kind": "document", "title": "Site page"}]), None)
                _as(a, 7)
                _shares(sh)
                doc = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="answer")))["artifact"]["id"]
                assert await pool.fetchval("SELECT restricted_to FROM ask_artifact WHERE id = $1", doc) is not None
                for level in ("link", "public"):
                    with pytest.raises(Exception) as e:
                        await sh.share(_Req(), sh.ShareIn(level=level), doc)
                    assert e.value.status_code == 422 and "never get a link" in e.value.detail
                assert await pool.fetchval("SELECT share FROM ask_artifact WHERE id = $1", doc) == "private"
                # even a row forced to "shared" is never served while restricted
                await pool.execute("UPDATE ask_artifact SET share = 'public', share_token_hash = $2, shared_version = 1 "
                                   "WHERE id = $1", doc, hashlib.sha256(b"F" * 43).hexdigest())
                with pytest.raises(Exception) as e:
                    await sh.read_shared(_Req(), sh.TokenIn(token="F" * 43))
                assert e.value.status_code == 404
                await pool.execute("UPDATE ask_artifact SET share = 'private', share_token_hash = NULL WHERE id = $1", doc)

                # five new links a day
                cid2 = "q" * 22
                await a._save_turn(7, _art_conv(a, cid2), None)
                aid = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid2, turn=1, item="sp1")))["artifact"]["id"]
                await pool.execute("DELETE FROM ask_artifact_share_day")
                tokens = [_body(await sh.share(_Req(), sh.ShareIn(level="public", new_link=True), aid))["token"] for _ in range(5)]
                assert len(set(tokens)) == 5
                with pytest.raises(Exception) as e:
                    await sh.share(_Req(), sh.ShareIn(level="public", new_link=True), aid)
                assert e.value.status_code == 429 and "5 new links" in e.value.detail
                assert _body(await sh.read_shared(_Req(), sh.TokenIn(token=tokens[-1])))["artifact_id"] == aid
                assert await pool.fetchval("SELECT shares FROM ask_artifact_share_day") == 5

                # takedown: gone for viewers and for its owner, for good
                async def admin(request):
                    return types.SimpleNamespace(id=1)
                sh._admin = admin
                listed = _body(await sh.admin_list(_Req()))["artifacts"]
                assert [x["id"] for x in listed] == [aid] and "owner_person_id" in listed[0]
                assert _body(await sh.admin_read(_Req(), aid))["page"]["kind"] == "table"
                # U13: Stop the link first: dead for viewers, still its owner's, as private.
                assert _body(await sh.admin_stop(_Req(), aid))["stopped"] is True
                with pytest.raises(Exception) as e:
                    await sh.read_shared(_Req(), sh.TokenIn(token=tokens[-1]))
                assert e.value.status_code == 404
                stopped = _body(await art.read(_Req(), aid, None))["artifact"]
                assert stopped["share"] == "private" and stopped["link_stopped_at"], "U8: its owner is told"
                with pytest.raises(Exception) as e:
                    await sh.admin_stop(_Req(), aid)               # nothing left to stop
                assert e.value.status_code == 404
                await sh.takedown(_Req(), sh.TakedownIn(reason="Sample reason"), aid)
                with pytest.raises(Exception) as e:
                    await sh.read_shared(_Req(), sh.TokenIn(token=tokens[-1]))
                assert e.value.status_code == 404
                with pytest.raises(Exception) as e:
                    await art.read(_Req(), aid, None)
                assert e.value.status_code == 404
                with pytest.raises(Exception) as e:
                    await sh.takedown(_Req(), sh.TakedownIn(reason="again"), aid)
                assert e.value.status_code == 404
                down = _body(await sh.admin_list(_Req()))["artifacts"][0]
                assert down["taken_down_reason"] == "Sample reason" and down["share"] == "private"
                # C4: its owner's list says so and why, and the owner may delete it.
                mine = [x for x in _body(await art.list_artifacts(_Req(), None))["artifacts"] if x["id"] == aid]
                assert mine and mine[0]["taken_down"] is True and mine[0]["taken_down_reason"] == "Sample reason"
                assert _body(await art.delete(_Req(), aid))["deleted"] is True
                assert not [x for x in _body(await art.list_artifacts(_Req(), None))["artifacts"] if x["id"] == aid]
            finally:
                a.gate, sh._app_key, sh._viewer, sh._admin = orig
        return await _with_pm(pool, go)
    run(body)


def test_a_preview_link_is_a_frozen_copy_that_expires_is_revoked_and_needs_membership_when_restricted():
    """C3 end to end: a preview pins the version it was made at; it counts its opens; revoke and
    expiry kill it (the same 404); a restricted artifact's link shows nothing to a signed-out
    or non-member viewer and the page (with the project's sources) to a member; an artifact
    restricted with no project gets no preview link; only the hash is stored."""
    async def body(pool):
        async def go(a):
            import types
            from routers import artifact_share as sh
            from routers import ask_artifacts as art
            orig = (a.gate, sh._app_key, sh._viewer, sh._member, sh._project_access)
            try:
                cid = "u" * 22
                await a._save_turn(7, _art_conv(a, cid), None)
                _as(a, 7)
                _shares(sh)
                aid = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="sp1")))["artifact"]["id"]
                made = _body(await sh.create_preview(_Req(), sh.PreviewIn(days=7, label="For  the editor"), aid))
                token, pid = made["token"], made["preview"]["id"]
                assert made["preview"]["label"] == "For the editor" and made["preview"]["audience"] == "public"
                assert await pool.fetchval("SELECT token_hash FROM preview_link WHERE id = $1", pid) == \
                    hashlib.sha256(token.encode()).hexdigest()
                await art.set_view(_Req(), art.ViewIn(base_version=1, view={"caption": "A later edit"}), aid)
                page = _body(await sh.read_preview(_Req(), sh.TokenIn(token=token)))
                assert page["page"]["version"] == 1 and page["page"]["caption"] is None, "frozen at the version it was made at"
                await sh.read_preview(_Req(), sh.TokenIn(token=token))
                listed = _body(await sh.list_previews(_Req(), aid))["previews"]
                assert listed[0]["opens"] == 2 and listed[0]["last_opened_at"] and "token" not in json.dumps(listed)
                with pytest.raises(Exception) as e:
                    await sh.create_preview(_Req(), sh.PreviewIn(days=3), aid)
                assert e.value.status_code == 422

                # revoked, expired: the same 404
                await sh.revoke_preview(_Req(), aid, pid)
                with pytest.raises(Exception) as e:
                    await sh.read_preview(_Req(), sh.TokenIn(token=token))
                assert e.value.status_code == 404 and e.value.detail == "not found"
                t2 = _body(await sh.create_preview(_Req(), sh.PreviewIn(days=1), aid))["token"]
                await pool.execute("UPDATE preview_link SET expires_at = now() - interval '1 minute' WHERE revoked_at IS NULL")
                with pytest.raises(Exception) as e:
                    await sh.read_preview(_Req(), sh.TokenIn(token=t2))
                assert e.value.status_code == 404

                # someone else can neither make, list nor revoke one
                _as(a, 8)
                for call in (lambda: sh.create_preview(_Req(), sh.PreviewIn(days=7), aid),
                             lambda: sh.list_previews(_Req(), aid), lambda: sh.revoke_preview(_Req(), aid, pid)):
                    with pytest.raises(Exception) as e:
                        await call()
                    assert e.value.status_code == 404
                _as(a, 7)

                # a restricted artifact: members only, and its project's sources show to them
                cid2 = "t" * 22
                await a._save_turn(7, _art_conv(a, cid2, sources=[{"n": 1, "kind": "document", "title": "Site page"}]), None)
                doc = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid2, turn=1, item="answer")))["artifact"]["id"]
                with pytest.raises(Exception) as e:          # restricted with no project: no one else can be a member
                    await sh.create_preview(_Req(), sh.PreviewIn(days=7), doc)
                assert e.value.status_code == 422
                await pool.execute("UPDATE ask_artifact SET restricted_to = 'sample-project' WHERE id = $1", doc)
                t3 = _body(await sh.create_preview(_Req(), sh.PreviewIn(days=7), doc))["token"]
                assert await pool.fetchval("SELECT project FROM preview_link WHERE artifact_id = $1", doc) == "sample-project"
                with pytest.raises(Exception) as e:
                    await sh.read_preview(_Req(), sh.TokenIn(token=t3))
                assert e.value.status_code == 401, "signed out: asked to sign in"

                # THE membership rule itself (projectsites.project_access), not a stand-in (review T1):
                # grants on other projects, a scope-less volunteer and Pro make no member.
                sh._project_access = _real("projectsites").project_access
                for grants in ([], [{"role": "volunteer", "scope": None}], [{"role": "reviewer", "scope": "project:other"}],
                               [{"role": "pro", "scope": "project:sample-project"}]):
                    _shares(sh, types.SimpleNamespace(id=51, grants=grants))
                    with pytest.raises(Exception) as e:
                        await sh.read_preview(_Req(), sh.TokenIn(token=t3))
                    assert e.value.status_code == 404, f"a non-member sees the same 404: {grants}"
                _shares(sh, types.SimpleNamespace(id=50, grants=[{"role": "volunteer", "scope": "project:sample-project"}]))
                got = _body(await sh.read_preview(_Req(), sh.TokenIn(token=t3)))
                assert got["audience"] == "members" and got["page"]["sources"][0]["title"] == "Site page"

                # a PUBLIC preview whose pinned content could not be shared shows nothing (review L2)
                t4 = _body(await sh.create_preview(_Req(), sh.PreviewIn(days=7), aid))["token"]
                assert _body(await sh.read_preview(_Req(), sh.TokenIn(token=t4)))["audience"] == "public"
                head = await pool.fetchval("SELECT head_version FROM ask_artifact WHERE id = $1", aid)
                await pool.execute("UPDATE ask_artifact_version SET content = jsonb_set(content, '{data,tool}', '\"read_site_document\"') "
                                   "WHERE artifact_id = $1 AND n = $2", aid, head)
                with pytest.raises(Exception) as e:
                    await sh.read_preview(_Req(), sh.TokenIn(token=t4))
                assert e.value.status_code == 404

                # deleting the artifact deletes its preview links
                await art.delete(_Req(), doc)
                assert await pool.fetchval("SELECT count(*) FROM preview_link WHERE artifact_id = $1", doc) == 0
            finally:
                a.gate, sh._app_key, sh._viewer, sh._member, sh._project_access = orig
        return await _with_pm(pool, go)
    run(body)


# ── ratings (docs/ASK-FEEDBACK-PLAN.md F1) ──────────────────────────────────────

def test_a_rating_copies_the_turn_from_the_persons_own_chat_replaces_itself_and_survives_the_chat():
    """Owner decisions 1 and 7: a rating carries its own copy of the turn, taken from the api's
    stored transcript; one per answer (a second replaces it); clearing the chat keeps it;
    deleting the account and Withdraw remove it. Someone else's answer is the same 404."""
    async def body(pool):
        async def go(a):
            from routers import ask_feedback as fb
            orig_gate = a.gate
            try:
                cid = "f" * 22
                await a._save_turn(7, _art_conv(a, cid), None)
                _as(a, 8)                                   # someone else names 7's answer
                with pytest.raises(Exception) as e:
                    await fb.send(_Req(), fb.FeedbackIn(kind="turn", conversation_id=cid, turn=1, rating="up"))
                assert e.value.status_code == 404
                _as(a, 7)
                with pytest.raises(Exception) as e:
                    await fb.send(_Req(), fb.FeedbackIn(kind="turn", conversation_id=cid, turn=1, rating="down",
                                                        reasons=["not_a_reason"]))
                assert e.value.status_code == 422
                r = await fb.send(_Req(), fb.FeedbackIn(kind="turn", conversation_id=cid, turn=1, rating="down",
                                                        reasons=["too_slow", "wrong_figure"], comment="  The total looks off.  "))
                first = _body(r)["feedback"]
                assert r.status_code == 201 and r.headers["cache-control"] == "no-store, private"
                assert first["reasons"] == ["wrong_figure", "too_slow"], "in the list's order"
                assert first["comment"] == "The total looks off." and first["about"] == "Who did Sanitation pay?"
                snap = json.loads(await pool.fetchval("SELECT snapshot FROM ask_feedback WHERE id = $1", first["id"]))
                assert snap["answer"] == "Sample Carting was paid $100." and snap["tools"] == ["get_spending"]
                assert snap["tables"][0]["title"] == "Sample: paid by vendor", "the tables the turn showed"
                again = _body(await fb.send(_Req(), fb.FeedbackIn(kind="turn", conversation_id=cid, turn=1, rating="up",
                                                                  reasons=["too_slow"])))["feedback"]
                assert again["id"] == first["id"] and again["rating"] == "up" and again["reasons"] == [], \
                    "a second rating replaces the first; a 👍 carries no reasons"
                # clearing the chat history keeps the rating and its copy (decision 7)
                await a.forget_person(7, account=False)
                mine = _body(await fb.mine(_Req()))["feedback"]
                assert [m["id"] for m in mine] == [first["id"]]
                assert await pool.fetchval("SELECT count(*) FROM ask_conversation WHERE person_id = 7") == 0
                # Withdraw is the person's own; someone else's id is the same 404
                _as(a, 8)
                with pytest.raises(Exception) as e:
                    await fb.withdraw(_Req(), first["id"])
                assert e.value.status_code == 404
                _as(a, 7)
                assert _body(await fb.withdraw(_Req(), first["id"]))["withdrawn"] is True
                assert _body(await fb.mine(_Req()))["feedback"] == []
                # deleting the account deletes the person's ratings
                await a._save_turn(7, _art_conv(a, cid), None)
                await fb.send(_Req(), fb.FeedbackIn(kind="turn", conversation_id=cid, turn=1, rating="up"))
                out = await a.forget_person(7, account=True)
                assert out["feedback_deleted"] == 1
                assert await pool.fetchval("SELECT count(*) FROM ask_feedback WHERE person_id = 7") == 0
            finally:
                a.gate = orig_gate
        return await _with_pm(pool, go)
    run(body)


def test_an_artifact_version_is_rated_from_its_owners_store_and_the_mcp_cannot_read_ratings():
    async def body(pool):
        async def go(a):
            from routers import ask_artifacts as art
            from routers import ask_feedback as fb
            orig_gate = a.gate
            try:
                cid = "g" * 22
                await a._save_turn(7, _art_conv(a, cid), None)
                _as(a, 7)
                aid = _body(await art.save(_Req(), art.SaveIn(conversation_id=cid, turn=1, item="sp1")))["artifact"]["id"]
                with pytest.raises(Exception) as e:
                    await fb.send(_Req(), fb.FeedbackIn(kind="artifact", artifact_id=aid, artifact_version=9, rating="up"))
                assert e.value.status_code == 404, "no such version"
                got = _body(await fb.send(_Req(), fb.FeedbackIn(kind="artifact", artifact_id=aid, artifact_version=1,
                                                                rating="down", reasons=["hard_to_read"])))["feedback"]
                assert got["kind"] == "artifact" and got["about"] == "Sample: paid by vendor"
                snap = json.loads(await pool.fetchval("SELECT snapshot FROM ask_feedback WHERE id = $1", got["id"]))
                assert snap["table"]["rows"] and "call" not in json.dumps(snap) and "evidence" not in snap
                _as(a, 8)
                with pytest.raises(Exception) as e:
                    await fb.send(_Req(), fb.FeedbackIn(kind="artifact", artifact_id=aid, artifact_version=1, rating="up"))
                assert e.value.status_code == 404, "someone else's artifact"
                async with pool.acquire() as c:
                    await c.execute("DO $$ BEGIN CREATE ROLE databook_mcp; EXCEPTION WHEN duplicate_object THEN NULL; END $$")
                    await c.execute("GRANT SELECT ON ask_feedback TO databook_mcp")      # as a careless grant would
                    assert await _real("askfeedback").ensure(c) is True
                    assert not await c.fetchval("SELECT has_table_privilege('databook_mcp', 'ask_feedback', 'SELECT')")
            finally:
                a.gate = orig_gate
        return await _with_pm(pool, go)
    run(body)


def test_the_ops_summary_counts_ratings_and_shows_only_accepted_theme_titles():
    """F5 (owner decision 3): counts by week with the count beside the share, the reasons, and
    ACCEPTED themes by title; never a comment, a question, a name or an AI draft."""
    async def body(pool):
        async def go(a):
            from routers import ask_feedback as fb
            orig_gate = a.gate
            try:
                cid = "h" * 22
                await a._save_turn(7, _art_conv(a, cid), None)
                _as(a, 7)
                await fb.send(_Req(), fb.FeedbackIn(kind="turn", conversation_id=cid, turn=1, rating="down",
                                                    reasons=["wrong_figure"], comment="Sample private words"))
                await a._save_turn(8, _art_conv(a, "i" * 22), None)
                _as(a, 8)
                await fb.send(_Req(), fb.FeedbackIn(kind="turn", conversation_id="i" * 22, turn=1, rating="up"))
                af = _real("askfeedback")
                import datetime
                await pool.execute(af.THEME_SQL, datetime.date(2026, 11, 23), "Draft theme title", "S.", "[]", "down",
                                   None, "{}", "ai")
                acc = await pool.fetchval(af.THEME_SQL, datetime.date(2026, 11, 23), "Totals look wrong", "S.", "[]",
                                          "down", None, "{}", "ai")
                await pool.execute("UPDATE ask_feedback_theme SET status = 'accepted', tier = 'reviewed', tasks = '{3}', "
                                   "decided_at = now() WHERE id = $1", acc)
                out = await fb.summary()
                assert out["total"] == {"ratings": 2, "up": 1, "share_up": 0.5}
                assert out["weeks"][-1]["ratings"] == 2 and out["weeks"][-1]["up"] == 1
                assert out["reasons"] == [{"reason": "wrong_figure", "label": "Wrong figure", "n": 1}]
                assert [t["title"] for t in out["themes"]] == ["Totals look wrong"] and out["themes"][0]["tasks"] == [3]
                text = json.dumps(out)
                for never in ("Sample private words", "Who did Sanitation pay", "Draft theme title", "person"):
                    assert never not in text, never
            finally:
                a.gate = orig_gate
        return await _with_pm(pool, go)
    run(body)
