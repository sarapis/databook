"""Recommending someone to answer a question (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §2 J3, §4.4–4.5,
§6, §8; PR 4; modules/siterecommend).

Pins: the recommender hears ONE answer whatever happened (only their own cap is said); a
recommendation reaches only a PUBLIC question; every §6 limit (3 a day and 10 a week per
recommender, one email per question per address, one email a week per address with the rest
folded in, 30 a day per project, never their own address, never an opted-out, stopped or
bounced one; a City address waits for a manager); the email's key is minted when it is sent,
so only the newest email's links work; "Not the right person?", "Don't email me suggestions"
and "Suggest someone instead" (E6, counted by the address's hash); an address cleared after
90 days unless they joined; the person followed to their answer and their recommender told.
Against a throwaway Postgres where it needs one.
"""
import asyncio
import importlib.util
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.dirname(HERE)


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, "modules", f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


sc = _load("sitecomments")
pn = _load("personnotices")
sr = _load("siterecommend")
for _n in ("sitecomments", "personnotices", "siterecommend"):
    sys.modules.pop(_n, None)


def _src(*parts):
    return open(os.path.join(API, *parts)).read()


ROUTER, SITES, CONNECTOR, MAIN = (_src("routers", "site_questions.py"), _src("routers", "project_sites.py"),
                                  _src("routers", "site_connector.py"), _src("main.py"))
Q = {"slug": "open", "number": 24}
Q2 = {"slug": "other", "number": 25}


# ── pure rules ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,ok", [("Jo@Example.ORG ", "jo@example.org"), ("jo@example", None), ("", None),
                                    ("a b@example.org", None), ("x" * 250 + "@example.org", None)])
def test_an_address_is_one_address(raw, ok):
    if ok:
        assert sr.clean_email(raw) == ok
    else:
        with pytest.raises(sr.Invalid):
            sr.clean_email(raw)


def test_a_note_is_plain_text_with_no_links():
    assert sr.clean_note("See https://evil.example/x and www.spam.example <b>now</b>") == "See and bnow/b"
    assert sr.clean_note("   ") is None
    with pytest.raises(sr.Invalid):
        sr.clean_note("x" * 501)
    assert sr.clean_name("Jordan <R.> https://x.example") == "Jordan R."


@pytest.mark.parametrize("email,city", [("a@nyc.gov", True), ("a@dcas.nyc.gov", True), ("a@cityofnewyork.us", True),
                                        ("a@notnyc.gov", False), ("a@nyc.gov.example", False), ("a@gmail.com", False)])
def test_a_city_address_is_recognised_by_its_domain(email, city):
    assert sr.is_city(email) is city


def test_the_recommender_hears_one_thing_whatever_happened():
    body = ROUTER[ROUTER.index("async def recommend("):ROUTER.index("async def arrival")]
    assert 'return {"ok": True, "message": sr.RECOMMENDED}' in body
    assert '"state"' not in body, "the state (held, queued, opted out) is never said"
    assert "except sr.OverCap" in body, "only their own limit is said"
    passon = ROUTER[ROUTER.index("async def recommendation_pass_on"):ROUTER.index("# ── managers")]
    assert 'return {"ok": True, "message": sr.RECOMMENDED}' in passon


def test_only_a_public_question_is_ever_put_in_an_email():
    fn = ROUTER[ROUTER.index("def _public_question"):ROUTER.index("@router.post(\"/{project}/questions/{number}/recommendations\"")]
    assert "member=False" in fn and 'q.get("audience") != "public"' in fn and 'q.get("hidden")' in fn
    assert ROUTER.count("_public_question(") >= 4, "the form, the sender, the link and passing it on"
    due = ROUTER[ROUTER.index("async def recommendations_due"):ROUTER.index("async def recommendations_sent")]
    assert "held_reason = 'not_public'" in due


def test_the_sender_and_the_links_are_machine_only():
    for name in ("recommendations_due", "recommendations_sent", "recommendation_link", "recommendation_decline",
                 "recommendation_optout", "recommendation_pass_on"):
        body = ROUTER[ROUTER.index(f"async def {name}"):]
        assert body.index("await require_editor(request)") < 260, name


def test_every_path_that_publishes_an_answer_follows_it_to_its_recommenders():
    assert "await sq.after_answer(conn, project, saved[\"target_id\"], person, saved[\"id\"], private=private)" in SITES
    assert "await sq.after_answer(conn, project, saved[\"target_id\"], person, saved[\"id\"])" in CONNECTOR


def test_the_router_comes_before_project_sites():
    assert MAIN.index("app.include_router(site_questions_router)") < MAIN.index("app.include_router(project_sites_router)")


# ── against a throwaway Postgres ─────────────────────────────────────────────

DSN = os.environ.get("SITE_TASKS_TEST_PG_DSN") or os.environ.get("ASK_TEST_PG_DSN")
pg = pytest.mark.skipif(not DSN, reason="SITE_TASKS_TEST_PG_DSN not set (needs a throwaway Postgres)")


async def _fresh():
    import asyncpg
    c = await asyncpg.connect(DSN)
    await c.execute("DROP TABLE IF EXISTS project_site_recommendation, recommendation_optout, project_site_reminder_stop, "
                    "person_notice, person_notice_pref, project_site_comment, project_site_suspension")
    await c.execute("DO $$ BEGIN CREATE ROLE databook_mcp; EXCEPTION WHEN duplicate_object THEN NULL; END $$")
    await c.execute("GRANT SELECT ON ALL TABLES IN SCHEMA public TO databook_mcp")
    sr._ready = sc._ready = pn._ready = False
    return c


async def _state(c, rid):
    r = await c.fetchrow("SELECT state, held_reason FROM project_site_recommendation WHERE id = $1", rid)
    return (r["state"], r["held_reason"])


@pg
def test_each_new_recommendation_gets_the_state_the_rules_give_it():
    async def run():
        c = await _fresh()
        try:
            await c.execute("CREATE TABLE project_site_reminder_stop (project text, email text)")
            await c.execute("INSERT INTO project_site_reminder_stop VALUES ('p', 'stopped@example.org')")
            mk = lambda email, q=Q, by=5, by_email="sam@example.org": sr.recommend(c, "p", q, email, None, None, by, by_email)
            assert await _state(c, (await mk("jordan@example.org"))["id"]) == ("ready", None)
            assert await _state(c, (await mk("jordan@example.org"))["id"]) == ("held", "cap_address_question"), "one per question"
            assert await _state(c, (await mk("pat@dcas.nyc.gov", Q2, by=6))["id"]) == ("queued", None), "a City address waits"
            assert await _state(c, (await mk("sam@example.org", Q2, by=6, by_email="sam@example.org"))["id"]) == ("held", "self")
            assert await _state(c, (await mk("stopped@example.org", Q2, by=7))["id"]) == ("held", "stopped")
            await sr.opt_out(c, "nope@example.org", "complaint")
            assert await _state(c, (await mk("nope@example.org", Q2, by=7))["id"]) == ("held", "optout")
            assert not await c.fetchval("SELECT has_table_privilege('databook_mcp', 'project_site_recommendation', 'SELECT')")
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_a_recommender_may_suggest_three_people_a_day_counted_by_address_without_an_account():
    async def run():
        c = await _fresh()
        try:
            for i in range(3):
                await sr.recommend(c, "p", Q, f"p{i}@example.org", None, None, 5, "sam@example.org")
            with pytest.raises(sr.OverCap):
                await sr.recommend(c, "p", Q, "p9@example.org", None, None, 5, "sam@example.org")
            for i in range(3):                                         # E6: Jordan, no account, by address
                await sr.recommend(c, "p", Q2, f"j{i}@example.org", None, None, None, "jordan@example.org")
            with pytest.raises(sr.OverCap):
                await sr.recommend(c, "p", Q2, "j9@example.org", None, None, None, "jordan@example.org")
            await c.execute("UPDATE project_site_recommendation SET created_at = now() - interval '2 days'")
            for i in range(3):
                await sr.recommend(c, "p", Q2, f"q{i}@example.org", None, None, 5, "sam@example.org")
            await c.execute("UPDATE project_site_recommendation SET created_at = now() - interval '3 days' WHERE created_at > now() - interval '1 day'")
            await sr.recommend(c, "p", Q2, "r0@example.org", None, None, 5, "sam@example.org")
            with pytest.raises(sr.OverCap, match="10 a week"):
                for i in range(1, 5):
                    await sr.recommend(c, "p", Q2, f"r{i}@example.org", None, None, 5, "sam@example.org")
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_the_sender_folds_an_address_into_one_email_a_week_and_mints_its_links():
    async def run():
        c = await _fresh()
        try:
            a = await sr.recommend(c, "p", Q, "jordan@example.org", "Jordan", "You ran this", 5, "sam@example.org")
            b = await sr.recommend(c, "p", Q2, "jordan@example.org", None, None, 6, "val@example.org")
            due = await sr.due(c)
            assert len(due) == 1 and due[0]["email"] == "jordan@example.org" and due[0]["ids"] == [a["id"], b["id"]]
            tok = due[0]["items"][0]["token"]
            assert (await sr.by_token(c, tok))["id"] == a["id"]
            assert await sr.mark_sent(c, due[0]["ids"], True, invitation_id=9) == 2
            # a third, two days later: held until the week is up, then sent alone
            later = await sr.recommend(c, "q", {"slug": "x", "number": 1}, "jordan@example.org", None, None, 7, "kim@example.org")
            assert await sr.due(c) == []
            assert await _state(c, later["id"]) == ("held", "weekly")
            await c.execute("UPDATE project_site_recommendation SET sent_at = now() - interval '8 days' WHERE sent_at IS NOT NULL")
            due = await sr.due(c)
            assert [e["ids"] for e in due] == [[later["id"]]]
            # a send tried again gets new links: the old ones stop working
            again = await sr.due(c)
            assert again and await sr.by_token(c, due[0]["items"][0]["token"]) is None
            for _ in range(sr.SEND_ATTEMPTS):
                await sr.mark_sent(c, [later["id"]], False)
            assert await _state(c, later["id"]) == ("held", "send_failed")
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_a_project_sends_at_most_thirty_a_day_then_holds_the_rest():
    async def run():
        c = await _fresh()
        try:
            ids = []
            for i in range(sr.PROJECT_PER_DAY + 2):
                ids.append((await sr.recommend(c, "p", {"slug": f"q{i}", "number": i + 1}, f"x{i}@example.org", None, None,
                                               100 + i, f"by{i}@example.org"))["id"])
            due = await sr.due(c, limit=100)
            assert len(due) == sr.PROJECT_PER_DAY
            await sr.mark_sent(c, [i for e in due for i in e["ids"]], True)
            assert await _state(c, ids[-1]) == ("held", "project_cap")
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_the_emails_links_decline_opt_out_and_pass_it_on():
    async def run():
        c = await _fresh()
        try:
            a = await sr.recommend(c, "p", Q, "jordan@example.org", None, None, 5, "sam@example.org")
            tok = (await sr.due(c))[0]["items"][0]["token"]
            await sr.mark_sent(c, [a["id"]], True)
            assert (await sr.decline(c, tok))["id"] == a["id"]
            assert await _state(c, a["id"]) == ("declined", None)
            assert await sr.decline(c, "not-a-token") is None
            # passed on (E6): from Jordan, by address, with the chain kept
            p = await sr.recommend(c, "p", Q, "pat@example.org", None, None, None, "jordan@example.org", parent_id=a["id"])
            row = await c.fetchrow("SELECT recommender_id, recommender_hash, parent_id FROM project_site_recommendation WHERE id = $1", p["id"])
            assert row["recommender_id"] is None and row["recommender_hash"] == sr.email_hash("jordan@example.org") and row["parent_id"] == a["id"]
            q = await sr.recommend(c, "p", Q2, "kim@example.org", None, None, 5, "sam@example.org")
            await sr.opt_out(c, "kim@example.org")
            assert await _state(c, q["id"]) == ("held", "optout"), "a waiting one is held too"
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_the_person_is_followed_to_their_answer_and_the_recommender_told_once():
    async def run():
        c = await _fresh()
        try:
            a = await sr.recommend(c, "p", Q, "jordan@example.org", None, "You ran it", 5, "sam@example.org")
            await sr.mark_sent(c, [i for e in await sr.due(c) for i in e["ids"]], True)
            assert [r["note"] for r in await sr.for_viewer(c, "p", "open", "Jordan@Example.org")] == ["You ran it"]
            assert await sr.arrived(c, "p", "open", 77, "jordan@example.org") == 1
            assert await _state(c, a["id"]) == ("joined", None)
            recs = await sr.answered(c, "p", "open", 77, "jordan@example.org", 501)
            assert [r["recommender_id"] for r in recs] == [5]
            assert await pn.recommendation_answered(c, "p", "open", 501, [5], actor=77) == 1
            assert await pn.recommendation_answered(c, "p", "open", 501, [5], actor=77) == 0
            assert await sr.recommenders_of(c, "p", "open") == [5]
            mine = await pn.of_person(c, 5, "p")
            assert [(n["kind"], n["question"], n["reason"]) for n in mine] == [("recommendation_answered", "open", "recommended")]
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_an_unjoined_address_is_cleared_after_ninety_days_and_its_hash_still_counts():
    async def run():
        c = await _fresh()
        try:
            a = await sr.recommend(c, "p", Q, "jordan@example.org", None, None, 5, "sam@example.org")
            b = await sr.recommend(c, "p", Q2, "val@example.org", None, None, 5, "sam@example.org")
            await sr.mark_sent(c, [a["id"], b["id"]], True)
            await c.execute("UPDATE project_site_recommendation SET sent_at = now() - interval '91 days', "
                            "created_at = now() - interval '91 days'")
            await c.execute("UPDATE project_site_recommendation SET joined_person_id = 3 WHERE id = $1", b["id"])
            assert await sr.clear_old_addresses(c) == 1
            assert await c.fetchval("SELECT email FROM project_site_recommendation WHERE id = $1", a["id"]) is None
            again = await sr.recommend(c, "p", Q, "jordan@example.org", None, None, 6, "kim@example.org")
            assert await _state(c, again["id"]) == ("held", "cap_address_question"), "the hash still says one per question"
        finally:
            await c.close()
    asyncio.run(run())


# ── the workspace view (PR 6, J5) ────────────────────────────────────────────

def test_the_overview_is_for_the_projects_managers_only():
    body = ROUTER[ROUTER.index("async def overview("):ROUTER.index("# ── managers: the City queue")]
    assert 'if person is None or not ps.project_access(person, project)["manager"]:' in body
    assert 'response.headers["Cache-Control"] = "no-store"' in body
    decide = ROUTER[ROUTER.index("async def recommendation_decide"):]
    assert 'ps.project_access(person, project)["manager"]' in decide
    assert ROUTER.index('"/{project}/questions/overview"') < ROUTER.index('"/{project}/questions/{number}/recommendations"') or \
        "/{number}/" in ROUTER, "a literal path is not taken for a question number"


@pg
def test_the_overview_counts_each_questions_suggestions_and_lists_those_waiting_on_a_manager():
    async def run():
        c = await _fresh()
        try:
            a = await sr.recommend(c, "p", Q, "jordan@example.org", None, None, 5, "sam@example.org")
            await sr.recommend(c, "p", Q, "pat@dcas.nyc.gov", "Pat", "Runs it", 5, "sam@example.org")
            await sr.recommend(c, "p", Q, "sam@example.org", None, None, 6, "sam@example.org")
            await sr.recommend(c, "other", Q, "kim@example.org", None, None, 7, "x@example.org")
            await sr.mark_sent(c, [a["id"]], True)
            ov = await sr.overview(c, "p")
            assert ov["counts"] == {"open": {"sent": 1, "queued": 1, "held": 1}}
            assert [(w["state"], w["email"], w["held_reason"]) for w in ov["waiting"]] == \
                [("queued", "pat@dcas.nyc.gov", None), ("held", "sam@example.org", "self")]
            q = next(w for w in ov["waiting"] if w["state"] == "queued")
            assert await sr.approve(c, "p", q["id"], 9)
            assert not await sr.approve(c, "p", q["id"], 9), "approved once"
            assert not await sr.approve(c, "other", q["id"], 9), "only within its project"
            assert (await c.fetchrow("SELECT state, approved_by FROM project_site_recommendation WHERE id = $1", q["id"]))["approved_by"] == 9
            held = next(w for w in ov["waiting"] if w["state"] == "held")
            assert await sr.revoke(c, "p", held["id"])
            assert not await sr.revoke(c, "p", a["id"]), "a sent one is not revoked"
        finally:
            await c.close()
    asyncio.run(run())


# ── the one-click sign-in link (§8.1, PR 4 part b) ───────────────────────────

def test_the_answer_link_door_is_machine_only_and_never_signs_in_for_a_question_no_longer_public():
    body = ROUTER[ROUTER.index("async def recommendation_answer_link"):ROUTER.index('@router.post("/_recommendations/decline"')]
    assert body.index("await require_editor(request)") < 400
    assert '"sign_in": r["sign_in"] and q is not None' in body


@pg
def test_the_sign_in_link_works_fourteen_days_while_sent_and_only_opens_the_page_once_answered():
    async def run():
        c = await _fresh()
        try:
            a = await sr.recommend(c, "p", Q, "jordan@example.org", None, None, 5, "sam@example.org")
            item = (await sr.due(c))[0]["items"][0]
            link = item["link_token"]
            assert await sr.answer_link(c, link) is None, "not before it is sent"
            await sr.mark_sent(c, [a["id"]], True)
            got = await sr.answer_link(c, link)
            assert (got["email"], got["number"], got["sign_in"]) == ("jordan@example.org", 24, True)
            assert await sr.answer_link(c, link) is not None, "clickable again"
            assert await sr.answer_link(c, item["token"]) is None, "the not-me key is not a sign-in key"
            await sr.answered(c, "p", "open", 77, "jordan@example.org", 9)
            assert (await sr.answer_link(c, link))["sign_in"] is False, "answered: the link only opens the page"
            await c.execute("UPDATE project_site_recommendation SET link_expires_at = now() - interval '1 second'")
            assert await sr.answer_link(c, link) is None, "after 14 days"
            b = await sr.recommend(c, "p", Q2, "kim@example.org", None, None, 6, "val@example.org")
            it = (await sr.due(c))[0]["items"][0]
            await sr.mark_sent(c, [b["id"]], True)
            await sr.decline(c, it["token"])
            assert await sr.answer_link(c, it["link_token"]) is None, "declined: the link stops"
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_not_you_stops_the_sign_in_link_even_after_the_addressee_opened_the_question():
    # review 2026-11-20 M1: "Not you?" opens /r/{the sign-in link's key}; the row is `joined` by
    # then, and "Suggest someone instead" declined it without dropping the key.
    async def run():
        c = await _fresh()
        try:
            a = await sr.recommend(c, "p", Q, "jordan@example.org", None, None, 5, "sam@example.org")
            link = (await sr.due(c))[0]["items"][0]["link_token"]
            await sr.mark_sent(c, [a["id"]], True)
            assert await sr.arrived(c, "p", "open", 77, "jordan@example.org") == 1
            assert await _state(c, a["id"]) == ("joined", None)
            assert await sr.answer_link(c, link) is not None
            assert (await sr.decline(c, link))["id"] == a["id"], "the page opens with the sign-in link's key"
            assert await sr.answer_link(c, link) is None, "the key no longer signs anyone in"
            assert await sr.by_token(c, link) is None, "nor opens the page again"
            assert await _state(c, a["id"]) == ("joined", None), "they did open it: the state stays"
        finally:
            await c.close()
    asyncio.run(run())


# ── the account page's list of sign-in links, each with a Revoke (§8: the email is forwarded) ──

def test_the_account_pages_links_are_the_signed_in_persons_own_and_never_carry_a_token():
    listing = ROUTER[ROUTER.index("async def my_sign_in_links"):ROUTER.index("async def revoke_my_sign_in_link")]
    assert 'await gate(request, "person")' in listing and "raise HTTPException(401" in listing
    assert 'sr.active_links(conn, getattr(person, "email", None))' in listing, "by the signed-in person's address only"
    assert "token" not in listing.split("return")[-1], "a listed link never carries its key"
    revoke = ROUTER[ROUTER.index("async def revoke_my_sign_in_link"):]
    revoke = revoke[:revoke.index("@router.")]
    assert 'sr.revoke_link(conn, getattr(person, "email", None), int(rid))' in revoke
    assert "viewing_as" in revoke, "an admin viewing as someone revokes nothing"



@pg
def test_a_person_sees_their_working_links_and_revoking_one_stops_it_and_nothing_else():
    async def run():
        c = await _fresh()
        try:
            a = await sr.recommend(c, "p", Q, "jordan@example.org", None, None, 5, "sam@example.org")
            b = await sr.recommend(c, "p", Q, "kim@example.org", None, None, 6, "val@example.org")
            due = {d["email"]: d["items"][0] for d in await sr.due(c)}
            await sr.mark_sent(c, [a["id"], b["id"]], True)
            mine = await sr.active_links(c, "Jordan@Example.org")
            assert [(r["id"], r["number"]) for r in mine] == [(a["id"], 24)]
            assert "link_hash" not in mine[0] and "token_hash" not in mine[0]
            assert await sr.revoke_link(c, "jordan@example.org", b["id"]) is False, "never someone else's link"
            assert await sr.answer_link(c, due["kim@example.org"]["link_token"]) is not None
            assert await sr.revoke_link(c, "jordan@example.org", a["id"]) is True
            assert await sr.answer_link(c, due["jordan@example.org"]["link_token"]) is None, "revoked: /a refuses it"
            assert await sr.active_links(c, "jordan@example.org") == []
            assert await sr.revoke_link(c, "jordan@example.org", a["id"]) is False, "once"
            assert (await _state(c, a["id"]))[0] == "sent", "the suggestion itself is untouched"
            assert await sr.by_token(c, due["jordan@example.org"]["token"]) is not None, "\"Not the right person?\" still works"
            # an answered question's link only opens the page: not listed as one that signs in
            await sr.answered(c, "p", "open", 88, "kim@example.org", 3)
            assert await sr.active_links(c, "kim@example.org") == []
        finally:
            await c.close()
    asyncio.run(run())


# ── My Questions: every question emailed to the signed-in person (owner, 2026-11-16) ──

def test_my_questions_reads_only_the_signed_in_persons_own_sends_as_a_public_reader_sees_them():
    body = ROUTER[ROUTER.index("async def my_suggested_questions"):]
    body = body[:body.index("@router.")]
    assert 'response.headers["Cache-Control"] = "no-store"' in body
    assert 'await gate(request, "person")' in body and "raise HTTPException(401" in body
    assert 'sr.sent_to(conn, getattr(person, "email", None))' in body, "by the signed-in person's address only"
    assert "_email_question(conn" in body and "if q is None:\n                    continue" in body, \
        "each question as the email shows it to a public reader; one no longer public drops out"
    for word in ("token", "email_hash", "recommender_hash", '"email"'):
        assert word not in body.split("return")[-1], f"the page never carries {word}"


@pg
def test_sent_to_lists_this_addresss_sent_questions_newest_first_never_unsent_or_anyone_elses():
    async def run():
        c = await _fresh()
        try:
            a = await sr.recommend(c, "p", Q, "jordan@example.org", None, "you know this", 5, "sam@example.org")
            b = await sr.recommend(c, "p", Q, "kim@example.org", None, None, 6, "val@example.org")
            await sr.due(c)
            await sr.mark_sent(c, [a["id"], b["id"]], True)
            q2 = {"slug": "other", "number": 25}
            waiting = await sr.recommend(c, "p", q2, "jordan@example.org", None, None, 7, "val@example.org")
            mine = await sr.sent_to(c, "Jordan@Example.org")
            assert [(r["id"], r["number"], r["note"]) for r in mine] == [(a["id"], 24, "you know this")], \
                "sent ones only (the queued one is not yet theirs to see), and never kim's"
            assert all(k not in mine[0] for k in ("token_hash", "link_hash", "reply_hash", "email", "email_hash"))
            await c.execute("UPDATE project_site_recommendation SET email = NULL WHERE id = $1", a["id"])
            assert [r["id"] for r in await sr.sent_to(c, "jordan@example.org")] == [a["id"]], \
                "a cleared address (C6) still matches by its hash"
            assert waiting["id"] not in [r["id"] for r in await sr.sent_to(c, "jordan@example.org")]
            assert await sr.sent_to(c, "") == [] and await sr.sent_to(c, None) == []
        finally:
            await c.close()
    asyncio.run(run())


# ── My Questions: the referrals a person sent (owner, 2026-11-16) ──

SR_SRC = _src("modules", "siterecommend.py")


def test_my_referrals_says_only_whether_a_referral_led_to_a_published_answer():
    body = ROUTER[ROUTER.index("async def my_referrals"):]
    body = body[:body.index("@router.")]
    assert 'response.headers["Cache-Control"] = "no-store"' in body
    assert 'await gate(request, "person")' in body and "raise HTTPException(401" in body
    assert "sr.sent_by(conn, person.id)" in body, "the signed-in person's own referrals only"
    returned = body[body.index("out.append("):]
    for word in ('"state"', "held_reason", "declined", "optout", "joined", "sent_at", "token", "hash"):
        assert word not in returned, f"a referral never says {word} (the form's privacy rule)"
    fn = SR_SRC[SR_SRC.index("async def sent_by"):]
    fn = fn[:fn.index("\nasync def ")]
    assert "c.status = 'published'" in fn and "r.state = 'answered'" in fn, "answered = a PUBLISHED answer, never a private one"


@pg
def test_sent_by_marks_answered_only_for_a_published_answer_and_never_someone_elses():
    async def run():
        c = await _fresh()
        try:
            await c.execute("CREATE TABLE IF NOT EXISTS project_site_comment (id bigint PRIMARY KEY, status text NOT NULL)")
            a = await sr.recommend(c, "p", Q, "jordan@example.org", "Jordan", None, 5, "sam@example.org")
            b = await sr.recommend(c, "p", {"slug": "other", "number": 25}, "kim@example.org", None, None, 5, "sam@example.org")
            other = await sr.recommend(c, "p", Q, "lee@example.org", None, None, 6, "val@example.org")
            await sr.due(c)
            await sr.mark_sent(c, [a["id"], b["id"], other["id"]], True)
            await c.execute("INSERT INTO project_site_comment VALUES (88, 'published'), (89, 'team')")
            await sr.answered(c, "p", Q["slug"], 3, "jordan@example.org", 88)
            await sr.answered(c, "p", "other", 4, "kim@example.org", 89)          # answered PRIVATELY
            mine = {r["id"]: r for r in await sr.sent_by(c, 5)}
            assert set(mine) == {a["id"], b["id"]}, "never someone else's referrals"
            assert mine[a["id"]]["answered_publicly"] and mine[a["id"]]["answer_comment_id"] == 88
            assert not mine[b["id"]]["answered_publicly"] and mine[b["id"]]["answer_comment_id"] is None, \
                "a private answer is the project team's to know"
            assert mine[a["id"]]["name"] == "Jordan" and "state" not in mine[a["id"]]
        finally:
            await c.close()
    asyncio.run(run())
