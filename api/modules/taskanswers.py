"""Volunteers' answers to DATA tasks (docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.2-3.3).

A data queue (reviewqueue.Queue.kind == "data") that is `open_to_volunteers`
takes answers from volunteers. An answer is NOT a decision: it waits, `pending`,
in the Data answers moderation queue (reviewqueue.DataAnswersQueue), where a
moderator accepts one answer (which then becomes the queue's decision, credited
to the volunteer) or rejects them all. Trusted volunteers' answers counting
directly is PR 4; this module already keeps the columns it needs.

⚠ The rules, each enforced here or in routers/review.py, never in a form:
  - a newer answer from the same person on the same item SUPERSEDES their older
    pending one (one live answer per person per item);
  - an answer is refused once the item is settled (decided, or in the seed);
  - 30 answers an hour per person, like contributions (annotate.RATE_PER_HOUR);
  - nobody moderates an item they answered (Queue.submitted_by);
  - the decision and what it changes land in ONE transaction.
"""
from __future__ import annotations

import os
import random
import typing

RATE_PER_HOUR = 30
# A trusted volunteer's answer counts at once; this share of them is ALSO sent to
# moderation as a spot check (docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.4, decision
# 8: 1 in 10). A setting, read per answer, so a deploy can change it.
DEFAULT_SPOT_CHECK_RATE = 0.1


def spot_check_rate() -> float:
    try:
        rate = float(os.environ.get("SPOT_CHECK_RATE", DEFAULT_SPOT_CHECK_RATE))
    except ValueError:
        rate = DEFAULT_SPOT_CHECK_RATE
    return min(1.0, max(0.0, rate))
STATUSES = ("pending", "counted", "accepted", "rejected", "superseded")

SCHEMA = """
CREATE TABLE IF NOT EXISTS task_answer (
    id          BIGSERIAL   PRIMARY KEY,
    queue       TEXT        NOT NULL,
    item_id     TEXT        NOT NULL,
    person_id   BIGINT      NOT NULL,
    verb        TEXT        NOT NULL,
    value       TEXT,
    note        TEXT        NOT NULL DEFAULT '',
    source_url  TEXT        NOT NULL DEFAULT '',
    status      TEXT        NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'counted', 'accepted', 'rejected', 'superseded')),
    spot_check  BOOLEAN     NOT NULL DEFAULT false,
    decided_by  TEXT,
    decided_at  TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS task_answer_pending ON task_answer (queue, item_id) WHERE status = 'pending';
CREATE INDEX IF NOT EXISTS task_answer_person ON task_answer (person_id, created_at);
ALTER TABLE task_answer ADD COLUMN IF NOT EXISTS check_result TEXT
    CHECK (check_result IN ('passed', 'failed'));
ALTER TABLE task_answer ADD COLUMN IF NOT EXISTS checked_by TEXT;
ALTER TABLE task_answer ADD COLUMN IF NOT EXISTS checked_at TIMESTAMPTZ;
ALTER TABLE task_answer ADD COLUMN IF NOT EXISTS proposal_sig TEXT
"""


class Invalid(ValueError):
    """An answer or a moderation the rules refuse (the router says 400)."""


class Stale(Invalid):
    """The answer was given on a proposal the item no longer makes (review 2026-11-14
    M8): accepting it would apply the volunteer's answer to something they never saw.
    The router says 409."""
    http_status = 409


# ⚠ ONCE PER PROCESS (review 2026-11-14 L23). SCHEMA's `ALTER TABLE ... ADD COLUMN IF
# NOT EXISTS` takes an ACCESS EXCLUSIVE lock on task_answer every time it runs, even when
# the column exists, and this ran on every answer, every queue page and every decision.
# Set only after every statement succeeded, so a failed run is retried by the next call.
_SCHEMA_READY = False


async def ensure_schema(conn):
    global _SCHEMA_READY
    if _SCHEMA_READY:
        return
    for stmt in [s.strip() for s in SCHEMA.split(";") if s.strip()]:
        await conn.execute(stmt)
    _SCHEMA_READY = True


def item_key(queue: str, item_id: str) -> str:
    """The Data answers queue's item id for one data-queue item."""
    return f"{queue}:{item_id}"


def split_key(key: str) -> tuple:
    queue, sep, item_id = (key or "").partition(":")
    if not sep or not queue or not item_id:
        raise Invalid(f"not a data-answers item: {key!r}")
    return queue, item_id


async def submit(conn, queue: str, item_id: str, person_id: int, verb: str,
                 value, note: str, source_url: str, proposal_sig: str = "") -> dict:
    """Record a volunteer's answer, superseding their earlier pending one.
    The CALLER has already checked the queue is open, the item exists and is
    unsettled, and the verb/value are valid for the queue. `proposal_sig` is the
    proposal the volunteer was shown (reviewqueue.proposal_sig): a moderator cannot
    accept the answer once the item proposes something else (decide)."""
    await ensure_schema(conn)
    await _rate_limit(conn, person_id)
    async with conn.transaction():
        await conn.execute(
            "UPDATE task_answer SET status = 'superseded' WHERE queue = $1 AND item_id = $2 "
            "AND person_id = $3 AND status = 'pending'", queue, item_id, person_id)
        row = await conn.fetchrow(
            """INSERT INTO task_answer (queue, item_id, person_id, verb, value, note, source_url,
                                        proposal_sig)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
               RETURNING id, status, created_at""",
            queue, item_id, person_id, verb,
            None if value is None else str(value), note or "", source_url or "",
            proposal_sig or None)
    return {"id": row["id"], "status": row["status"],
            "created_at": row["created_at"].isoformat()}


async def _rate_limit(conn, person_id: int):
    recent = await conn.fetchval(
        "SELECT count(*) FROM task_answer WHERE person_id = $1 "
        "AND created_at > now() - interval '1 hour'", person_id)
    if recent >= RATE_PER_HOUR:
        raise Invalid(f"that is {RATE_PER_HOUR} answers in an hour; try again later")


def _with_source(note: str, source_url: str) -> str:
    note = note or ""
    if source_url:
        note = (note + " Source: " + source_url).strip()
    return note


async def count_directly(conn, queue: str, item_id: str, person_id: int, verb: str,
                         value, note: str, source_url: str,
                         record: typing.Callable, make_decision: typing.Callable,
                         rng: typing.Callable = random.random,
                         proposal_sig: str = "", seen=None) -> dict:
    """A TRUSTED volunteer's answer (trusted for this queue): it becomes the
    queue's decision at once, credited to them (actor person:{id}), in ONE
    transaction with the answer row (status `counted`). A share of them
    (spot_check_rate) is flagged for a spot check, which Data answers lists.
    Any other volunteers' answers still pending on the item are closed
    (`superseded`): the item now has a decision. The caller has validated the
    answer exactly as for an untrusted one."""
    await ensure_schema(conn)
    await _rate_limit(conn, person_id)
    sampled = rng() < spot_check_rate()
    async with conn.transaction():
        await conn.execute(
            "UPDATE task_answer SET status = 'superseded' WHERE queue = $1 AND item_id = $2 "
            "AND status = 'pending'", queue, item_id)
        row = await conn.fetchrow(
            """INSERT INTO task_answer
                    (queue, item_id, person_id, verb, value, note, source_url, status, spot_check,
                     proposal_sig)
               VALUES ($1, $2, $3, $4, $5, $6, $7, 'counted', $8, $9)
               RETURNING id, status, spot_check, created_at""",
            queue, item_id, person_id, verb, None if value is None else str(value),
            note or "", source_url or "", sampled, proposal_sig or None)
        await record(conn, queue, make_decision(
            item_id=item_id, verb=verb, value=None if value is None else str(value),
            note=_with_source(note, source_url), actor=f"person:{person_id}",
            proposal_sig=proposal_sig or "", seen=seen))
    return {"id": row["id"], "status": row["status"], "spot_check": row["spot_check"],
            "created_at": row["created_at"].isoformat()}


async def close_pending(conn, queue: str, item_id: str) -> int:
    """A decision landed on a data-queue item: answers still waiting on it no
    longer need moderating. Returns how many were closed."""
    await ensure_schema(conn)
    res = await conn.execute(
        "UPDATE task_answer SET status = 'superseded' WHERE queue = $1 AND item_id = $2 "
        "AND status = 'pending'", queue, item_id)
    return int(res.split()[-1]) if res else 0


async def settle_checks(conn, queue: str, item_id: str, verb: str, value, actor: str) -> int:
    """A reviewer decided a data-queue item that carries an OPEN spot check:
    the check is settled by what they decided. The same answer confirms it
    (passed); a different one overturns it (failed). Returns how many settled."""
    await ensure_schema(conn)
    rows = await conn.fetch(
        "SELECT id, verb, value, person_id FROM task_answer WHERE queue = $1 AND item_id = $2 "
        "AND status = 'counted' AND spot_check AND check_result IS NULL FOR UPDATE",
        queue, item_id)
    for r in rows:
        if actor == f"person:{r['person_id']}":
            continue                 # their own re-decision is not a check of it
        # ⚠ Only an AMEND carries its value into the comparison (review 2026-11-14 M9). A volunteer's
        # answer stores a value only for an amend (routers/review.py), while the reviewer's form always
        # posts its amend <select>, so a reviewer's "accept" arrives with a value and read as "failed".
        same = r["verb"] == verb and (
            verb != "amend" or (r["value"] or None) == (None if value is None else str(value)))
        await conn.execute(
            "UPDATE task_answer SET check_result = $2, checked_by = $3, checked_at = now() "
            "WHERE id = $1", r["id"], "passed" if same else "failed", actor)
    return len(rows)


async def open_checks(conn) -> list:
    """Trusted answers sampled for a spot check and not yet checked."""
    await ensure_schema(conn)
    return await conn.fetch(
        """SELECT id, queue, item_id, person_id, verb, value, note, source_url, created_at
             FROM task_answer
            WHERE status = 'counted' AND spot_check AND check_result IS NULL
            ORDER BY created_at, id""")


async def mine(conn, queue: str, person_id: int) -> dict:
    """{item_id: {id, verb, value, status, created_at}}: this person's LATEST
    live answer per item in a queue (superseded ones are history)."""
    await ensure_schema(conn)
    rows = await conn.fetch(
        """SELECT DISTINCT ON (item_id) id, item_id, verb, value, status, created_at
             FROM task_answer
            WHERE queue = $1 AND person_id = $2 AND status <> 'superseded'
            ORDER BY item_id, created_at DESC, id DESC""", queue, person_id)
    return {r["item_id"]: {"id": r["id"], "verb": r["verb"], "value": r["value"],
                           "status": r["status"],
                           "created_at": r["created_at"].isoformat()} for r in rows}


async def answered_by(conn, queue: str, item_id: str) -> set:
    """Person ids with a PENDING answer on one data-queue item."""
    await ensure_schema(conn)
    rows = await conn.fetch(
        "SELECT DISTINCT person_id FROM task_answer WHERE queue = $1 AND item_id = $2 "
        "AND status = 'pending'", queue, item_id)
    return {int(r["person_id"]) for r in rows}


async def pending(conn) -> list:
    """Every pending answer, oldest first, for the Data answers queue."""
    await ensure_schema(conn)
    return await conn.fetch(
        """SELECT id, queue, item_id, person_id, verb, value, note, source_url, created_at
             FROM task_answer WHERE status = 'pending'
            ORDER BY created_at, id""")


async def decide(conn, key: str, verb: str, answer_id, actor: str,
                 record: typing.Callable, make_decision: typing.Callable,
                 proposal_sig: str = "", seen=None) -> dict:
    """Apply a moderator's decision on one data-queue item. Runs inside the
    review router's transaction.

    accept + answer_id: that answer becomes the queue's decision, CREDITED to
    the volunteer (actor person:{id}); the other pending answers are rejected.
    reject: every pending answer is rejected; the item stays open.

    `record` is reviewqueue.record and `make_decision` reviewqueue.Decision,
    passed in so this module does not import its caller. `proposal_sig`/`seen` are
    the item's proposal as the MODERATOR was shown it (the router checked it is the
    item's current one): an answer given on another proposal is refused (Stale), and
    the decision recorded carries them (review 2026-11-14 M8)."""
    await ensure_schema(conn)
    if (key or "").startswith(CHECK_PREFIX):
        return await _decide_check(conn, key, verb, actor)
    queue, item_id = split_key(key)
    rows = await conn.fetch(
        "SELECT * FROM task_answer WHERE queue = $1 AND item_id = $2 AND status = 'pending' "
        "ORDER BY id FOR UPDATE", queue, item_id)
    if not rows:
        raise Invalid("no pending answer on that item (already moderated?)")
    already = await conn.fetchval(
        "SELECT 1 FROM review_decision WHERE queue = $1 AND item_id = $2", queue, item_id)
    if already:
        raise Invalid("that item already has a decision; its answers no longer need one")
    if verb == "reject":
        await conn.execute(
            "UPDATE task_answer SET status = 'rejected', decided_by = $3, decided_at = now() "
            "WHERE queue = $1 AND item_id = $2 AND status = 'pending'", queue, item_id, actor)
        return {"rejected": len(rows)}
    if verb != "accept":
        raise Invalid(f"{verb!r} does not apply to volunteers' answers")
    try:
        chosen_id = int(answer_id)
    except (TypeError, ValueError):
        raise Invalid("say which answer to accept")
    chosen = next((r for r in rows if r["id"] == chosen_id), None)
    if chosen is None:
        raise Invalid(f"answer {answer_id} is not a pending answer on this item")
    answered_on = chosen.get("proposal_sig") if hasattr(chosen, "get") else None
    if answered_on and proposal_sig and answered_on != proposal_sig:
        raise Stale("the proposal changed since this volunteer answered: their answer was "
                    "about the earlier one. Reject it, or decide the item on its own queue")
    note = _with_source(chosen["note"], chosen["source_url"])
    await record(conn, queue, make_decision(
        item_id=item_id, verb=chosen["verb"], value=chosen["value"], note=note,
        actor=f"person:{chosen['person_id']}", proposal_sig=proposal_sig or "", seen=seen))
    await conn.execute(
        "UPDATE task_answer SET status = 'accepted', decided_by = $2, decided_at = now() "
        "WHERE id = $1", chosen_id, actor)
    await conn.execute(
        "UPDATE task_answer SET status = 'rejected', decided_by = $3, decided_at = now() "
        "WHERE queue = $1 AND item_id = $2 AND status = 'pending'", queue, item_id, actor)
    return {"accepted": chosen_id, "queue": queue, "item_id": item_id,
            "credited": f"person:{chosen['person_id']}", "rejected": len(rows) - 1}


CHECK_PREFIX = "check:"


def check_key(answer_id: int) -> str:
    """The Data answers item id of one trusted answer's spot check."""
    return f"{CHECK_PREFIX}{answer_id}"


async def check_answer(conn, key: str):
    """The trusted answer a spot-check item is about, or None."""
    try:
        answer_id = int(key[len(CHECK_PREFIX):])
    except ValueError:
        return None
    return await conn.fetchrow("SELECT * FROM task_answer WHERE id = $1", answer_id)


async def _decide_check(conn, key: str, verb: str, actor: str) -> dict:
    """A moderator CONFIRMS a spot-checked trusted answer (accept). Overturning
    is not a verb here: the moderator decides the item on its own queue, and
    settle_checks marks the check failed (the corrected decision is recorded
    once, where every decision is)."""
    a = await check_answer(conn, key)
    if a is None:
        raise Invalid(f"no spot check {key!r}")
    await conn.execute("SELECT 1 FROM task_answer WHERE id = $1 FOR UPDATE", a["id"])
    if not a["spot_check"] or a["status"] != "counted" or a["check_result"] is not None:
        raise Invalid("that spot check is already settled")
    if verb != "accept":
        raise Invalid("to overturn a trusted answer, decide the item on its own queue")
    await conn.execute(
        "UPDATE task_answer SET check_result = 'passed', checked_by = $2, checked_at = now() "
        "WHERE id = $1", a["id"], actor)
    return {"check": a["id"], "result": "passed"}


# ── track record (docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.5) ─────────────────

TRACK_FIELDS = ("answers", "accepted", "rejected", "waiting", "counted",
                "checks_passed", "checks_failed")


async def track_record(conn, person_id: typing.Optional[int] = None,
                       since_days: typing.Optional[int] = None) -> dict:
    """{person_id: {queue: {answers, accepted, rejected, waiting, counted,
    checks_passed, checks_failed}}}: what an admin decides trust from (decision
    3). A superseded answer (replaced by the person's newer one, or closed
    because the item got a decision first) is nobody's judgement and is not
    counted. Contract notes (annotation_submission: corrections and notes) are
    added under `contract-annotations`, so one person has ONE record.

    `person_id` limits it to one person (their own dashboard); `since_days` to
    what they SENT in that many days (the dashboard's "this week")."""
    await ensure_schema(conn)
    out: dict = {}
    where, args = [], []
    if person_id is not None:
        args.append(int(person_id))
        where.append(f"person_id = ${len(args)}")
    if since_days is not None:
        args.append(int(since_days))
        where.append(f"created_at > now() - make_interval(days => ${len(args)})")
    extra = "".join(" AND " + w for w in where)

    def bump(pid, queue, field, n):
        q = out.setdefault(int(pid), {}).setdefault(queue, dict.fromkeys(TRACK_FIELDS, 0))
        q[field] += int(n)
        if field in ("accepted", "rejected", "waiting", "counted"):
            q["answers"] += int(n)

    for r in await conn.fetch(
            f"""SELECT person_id, queue, status, check_result, count(*) AS n
                 FROM task_answer WHERE status <> 'superseded'{extra}
                GROUP BY 1, 2, 3, 4""", *args):
        bump(r["person_id"], r["queue"],
             {"pending": "waiting"}.get(r["status"], r["status"]), r["n"])
        if r["check_result"] in ("passed", "failed"):
            out[int(r["person_id"])][r["queue"]][f"checks_{r['check_result']}"] += int(r["n"])
    # Contributions. A TRUSTED one (published at once, annotate.submit) counts as
    # `counted`, like a trusted answer, whatever a spot check later found; the
    # check's result is its own column. ⚠ Read only once those columns exist
    # (annotate.SCHEMA adds them): this runs without annotate's ensure_schema.
    if await conn.fetchval("SELECT to_regclass('annotation_submission') IS NOT NULL"):
        has_checks = await conn.fetchval(
            """SELECT count(*) = 2 FROM information_schema.columns
                WHERE table_name = 'annotation_submission'
                  AND column_name IN ('trusted', 'check_result')""")
        cols = ("trusted, check_result" if has_checks
                else "false AS trusted, NULL::text AS check_result")
        for r in await conn.fetch(
                f"""SELECT person_id, status, {cols}, count(*) AS n FROM annotation_submission
                    WHERE kind IN ('correction', 'note') AND status <> 'superseded'{extra}
                    GROUP BY 1, 2, 3, 4""", *args):
            if r.get("trusted") and r["status"] != "pending":
                field = "counted"
            else:
                field = {"accepted": "accepted", "rejected": "rejected",
                         "dismissed": "rejected", "pending": "waiting"}.get(r["status"])
            if field:
                bump(r["person_id"], "contract-annotations", field, r["n"])
            if r.get("check_result") in ("passed", "failed"):
                bump(r["person_id"], "contract-annotations",
                     f"checks_{r['check_result']}", r["n"])
    return out


async def site_weekly(conn, weeks: int, today) -> dict | None:
    """Answers to data tasks, site-wide, for /admin/usage (routers/usage.py): how many a week (Monday, UTC), from how many
    people, the last `weeks` weeks, and all time. Counts only, never a row. None while the table does not exist."""
    try:
        import usagestats as us
    except ImportError:                                 # pragma: no cover
        from modules import usagestats as us
    if not await conn.fetchval("SELECT to_regclass('task_answer') IS NOT NULL"):
        return None
    weeks_sql, totals_sql = us.weekly_sql("task_answer", "created_at")
    return us.weekly(await conn.fetch(weeks_sql, weeks), await conn.fetchrow(totals_sql), weeks, today)


async def status_counts(conn, person_id: int) -> list:
    """One person's own answers to data tasks, counted by status and spot-check result, all time (the totals /my and
    /my/contributions print: modules/mydashboard.contribution_totals). Reads no row
    of anyone else's; a table not created yet holds none of theirs."""
    if not await conn.fetchval("SELECT to_regclass('task_answer') IS NOT NULL"):
        return []
    return [{"status": r["status"], "check_result": r["check_result"], "n": r["n"]} for r in await conn.fetch(
        "SELECT status, check_result, count(*) AS n FROM task_answer WHERE person_id = $1 GROUP BY 1, 2", person_id)]


async def answers_of(conn, person_id: int, limit: int = 200) -> list:
    """One person's own answers to data tasks, newest first (for
    /my/contributions; only they see their waiting ones)."""
    await ensure_schema(conn)
    rows = await conn.fetch(
        """SELECT queue, item_id, verb, value, note, source_url, status, check_result, created_at
             FROM task_answer WHERE person_id = $1 AND status <> 'superseded'
            ORDER BY created_at DESC, id DESC LIMIT $2""", person_id, limit)
    return [{"queue": r["queue"], "item_id": r["item_id"], "verb": r["verb"], "value": r["value"],
             "note": r["note"], "source_url": r["source_url"], "status": r["status"],
             "check_result": r["check_result"], "created_at": r["created_at"].isoformat()}
            for r in rows]


# ── site-wide (the dashboard's community band, owner 2026-10-05) ────────────

LEADERBOARD_DAYS = 30


async def community_totals(conn) -> dict:
    """Counts across everyone, all time and the last 30 days: answers given,
    answers that stood (accepted, or counted for a trusted volunteer), contract
    corrections and notes, opinions, and how many people took part. No names."""
    await ensure_schema(conn)
    out = {}
    for span, cond in (("all", ""), ("month", f" AND created_at > now() - interval '{LEADERBOARD_DAYS} days'")):
        a = await conn.fetchrow(
            f"""SELECT count(*) AS answers,
                       count(*) FILTER (WHERE status IN ('accepted', 'counted')) AS stood
                  FROM task_answer WHERE status <> 'superseded'{cond}""")
        people = {int(r["person_id"]) for r in await conn.fetch(
            f"SELECT DISTINCT person_id FROM task_answer WHERE status <> 'superseded'{cond}")}
        notes = opinions = 0
        if await conn.fetchval("SELECT to_regclass('annotation_submission') IS NOT NULL"):
            n = await conn.fetchrow(
                f"""SELECT count(*) FILTER (WHERE kind IN ('correction', 'note')) AS notes,
                           count(*) FILTER (WHERE kind = 'opinion') AS opinions
                      FROM annotation_submission WHERE status <> 'superseded'{cond}""")
            notes, opinions = int(n["notes"]), int(n["opinions"])
            people |= {int(r["person_id"]) for r in await conn.fetch(
                f"SELECT DISTINCT person_id FROM annotation_submission WHERE status <> 'superseded'{cond}")}
        out[span] = {"answers": int(a["answers"]), "stood": int(a["stood"]),
                     "notes": notes, "opinions": opinions, "people": len(people)}
    return out


async def leaderboard(conn, limit: int = 50) -> list:
    """[(person_id, answers that stood)] over the last 30 days, most first
    (owner: settled answers this month, so newcomers can place). Names are the
    caller's to resolve, and only for people who opted in to public credit."""
    await ensure_schema(conn)
    rows = await conn.fetch(
        f"""SELECT person_id, count(*) AS n FROM task_answer
             WHERE status IN ('accepted', 'counted')
               AND coalesce(decided_at, created_at) > now() - interval '{LEADERBOARD_DAYS} days'
             GROUP BY person_id ORDER BY n DESC, person_id LIMIT $1""", int(limit))
    return [(int(r["person_id"]), int(r["n"])) for r in rows]


# ── an account deleted (owner, 2026-12-04) ──────────────────────────────────

# A counted or accepted answer is part of a published decision and stays, credited by id
# ("a former contributor"); a waiting, rejected or superseded one is the person's own and goes.
KEPT_ON_DELETE = ("counted", "accepted")


async def forget_person(conn, person_id: int) -> dict:
    if not await conn.fetchval("SELECT to_regclass('task_answer') IS NOT NULL"):
        return {"deleted": 0}
    rows = await conn.fetch("DELETE FROM task_answer WHERE person_id = $1 AND NOT (status = ANY($2::text[])) RETURNING id",
                            person_id, list(KEPT_ON_DELETE))
    return {"deleted": len(rows)}
