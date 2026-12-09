"""Answering a question by replying to the suggestion email (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §10; PR 5;
modules/sitereplies).

Pins: the reply address names one suggestion; an auto-reply is never answered; the answer is the
text above the quote, without the signature, from Gmail, Apple Mail and Outlook alike (and from an
HTML-only reply); every §10.3 check holds, in order, with the receipt going only where it may (never
to a sender whose domain failed DMARC); a forwarded answer is held, at most five per address; a
reply is held once however often the webhook arrives; "Take it down" works with its key alone; and
nothing but the one path writes an answer from mail. Against a throwaway Postgres where it needs one.
"""
import asyncio
import importlib.util
import os
import re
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
rp = _load("sitereplies")
sr = _load("siterecommend")
for _n in ("sitecomments", "sitereplies", "siterecommend"):
    sys.modules.pop(_n, None)

ROUTER = open(os.path.join(API, "routers", "site_questions.py")).read()
PASS = {"Authentication-Results": "mx.resend.com; spf=pass smtp.mailfrom=example.org; dkim=pass header.d=example.org; "
                                  "dmarc=pass (p=REJECT) header.from=example.org"}
FAIL = {"Authentication-Results": "mx.resend.com; spf=fail; dmarc=fail (p=NONE) header.from=example.org"}
TOK = "0123456789abcdef0123456789abcdef"
REC = {"id": 7, "project": "p", "slug": "open", "number": 24, "email": "jordan@example.org", "state": "sent", "live": True}

GMAIL = """Yes: two deployments count, if both are in production.

Jordan

On Mon, Nov 16, 2026 at 9:02 AM Databook <noreply@databook.nyc> wrote:
> Sam Ortiz suggested you for this question
> What is the least evidence?
"""
APPLE = """Two deployments.

Sent from my iPhone

> On Nov 16, 2026, at 09:02, Databook <noreply@databook.nyc> wrote:
>
> Sam Ortiz suggested you
"""
OUTLOOK = """Two deployments, in production.
________________________________
From: Databook <noreply@databook.nyc>
Sent: Monday, November 16, 2026 9:02 AM
To: Jordan
Subject: Sam Ortiz thinks you could answer
"""
SIGNED = """Two deployments.

--
Jordan R.
Deputy Commissioner
"""
HTML_ONLY = ('<div dir="ltr">Two <b>deployments</b>, see https://example.org/x<br>Thanks</div><br>'
             '<div class="gmail_quote"><div dir="ltr">On Mon wrote:</div><blockquote>quoted</blockquote></div>')


@pytest.mark.parametrize("text,html,want", [
    (GMAIL, None, "Yes: two deployments count, if both are in production.\n\nJordan"),
    (APPLE, None, "Two deployments."),
    (OUTLOOK, None, "Two deployments, in production."),
    (SIGNED, None, "Two deployments."),
    ("", HTML_ONLY, "Two deployments, see https://example.org/x\nThanks"),
    ("> only the quote\n> again\n", None, ""),
])
def test_the_answer_is_the_text_above_the_quote_without_the_signature(text, html, want):
    assert rp.clean(text, html) == want


def test_the_reply_address_names_one_suggestion():
    assert rp.address(24, TOK) == f"q24.{TOK}@reply.databook.nyc"
    assert rp.parse_address(["Someone <x@example.org>", f"Databook CSR <q24.{TOK}@reply.databook.nyc>"]) == (24, TOK)
    assert rp.parse_address([f"q24.{TOK}@reply.databook.nyc.evil.example"]) is None
    assert rp.parse_address(["q24.short@reply.databook.nyc"]) is None
    assert rp.bare_email("Jordan R <Jordan@Example.org>") == "jordan@example.org"


@pytest.mark.parametrize("headers,sender,auto", [
    ({"Auto-Submitted": "auto-replied"}, "jordan@example.org", True),
    ({"Auto-Submitted": "no"}, "jordan@example.org", False),
    ({"X-Autoreply": "yes"}, "jordan@example.org", True),
    ({"Precedence": "bulk"}, "jordan@example.org", True),
    ({}, "mailer-daemon@example.org", True),
    ({}, "jordan@example.org", False),
])
def test_an_auto_reply_or_a_bounce_is_never_an_answer(headers, sender, auto):
    assert rp.is_auto(headers, sender) is auto


def test_dmarc_must_pass_for_the_senders_own_domain():
    assert rp.dmarc_pass(PASS, "jordan@example.org")
    assert rp.dmarc_pass(PASS, "jordan@mail.example.org"), "a subdomain of the aligned domain"
    assert not rp.dmarc_pass(FAIL, "jordan@example.org")
    assert not rp.dmarc_pass(PASS, "jordan@other.example"), "a pass for another domain is not this one's"
    assert not rp.dmarc_pass({}, "jordan@example.org"), "no result is a fail"


@pytest.mark.parametrize("raw,want", [
    ('"jordan@agency.gov" <colleague@agency.gov>', "colleague@agency.gov"),        # review 2026-11-20 M2: the display name is not the sender
    ('"Smith, Sam (sam.smith@agency.gov)" <jordan@agency.gov>', "jordan@agency.gov"),
    ("jordan@agency.gov", "jordan@agency.gov"),
    ("Jordan <jordan@agency.gov>, Pat <pat@agency.gov>", ""),                     # two mailboxes name nobody
    ("Jordan R", ""),
    ("", ""),
])
def test_the_sender_is_the_mailbox_never_text_that_looks_like_one(raw, want):
    assert rp.bare_email(raw) == want


@pytest.mark.parametrize("headers", [
    # review 2026-11-20 M2, Alix's probe: the receiver's fail, then a planted pass in the same text
    {"Authentication-Results": "mx.resend.com; dmarc=fail header.from=example.org; dmarc=pass header.from=example.org"},
    # the receiver's fail first, a sender's own header below it (the app keeps both, top first)
    {"Authentication-Results": ["mx.resend.com; dmarc=fail header.from=example.org",
                                "evil.example; dmarc=pass header.from=example.org"]},
    # a pass hidden in a comment of some other result
    {"Authentication-Results": "mx.resend.com; spf=pass (dmarc=pass header.from=example.org) smtp.mailfrom=example.org"},
    # no authserv-id part at all
    {"Authentication-Results": "dmarc=pass header.from=example.org"},
])
def test_only_the_receiving_servers_own_dmarc_result_counts(headers):
    assert not rp.dmarc_pass(headers, "jordan@example.org")
    assert rp.decide(_msg(headers=headers), REC, True, 0)["action"] == "hold"


def test_the_receivers_pass_on_top_still_passes_and_its_name_can_be_pinned(monkeypatch):
    two = {"Authentication-Results": [PASS["Authentication-Results"], "evil.example; dmarc=fail header.from=example.org"]}
    assert rp.dmarc_pass(two, "jordan@example.org")
    monkeypatch.setenv("REPLY_AUTHSERV_ID", "mx.resend.com")
    assert rp.dmarc_pass(PASS, "jordan@example.org")
    monkeypatch.setenv("REPLY_AUTHSERV_ID", "inbound.example")
    assert not rp.dmarc_pass(PASS, "jordan@example.org")


def test_a_spoofed_display_name_is_a_forwarded_answer_never_posted():
    # review 2026-11-20 M2: a colleague at the same domain (DMARC passes for agency.gov) wrote
    # "jordan@…" as their display name; before the fix this posted under jordan's account.
    rec = {**REC, "email": "jordan@agency.gov"}
    hdr = {"Authentication-Results": "mx.resend.com; dmarc=pass header.from=agency.gov"}
    d = rp.decide({**_msg(headers=hdr), "from": '"jordan@agency.gov" <colleague@agency.gov>'}, rec, True, 0)
    assert (d["action"], d["reason"], d["sender"]) == ("hold", "forwarded", "colleague@agency.gov")
    d = rp.decide({**_msg(headers=hdr), "from": '"Smith, Sam (sam.smith@agency.gov)" <jordan@agency.gov>'}, rec, True, 0)
    assert (d["action"], d["receipt_to"]) == ("post", "jordan@agency.gov")


def _msg(sender="jordan@example.org", headers=PASS, text="Two deployments."):
    return {"from": sender, "to": [rp.address(24, TOK)], "headers": headers, "text": text}


@pytest.mark.parametrize("msg,rec,public,fwd,want", [
    (_msg(headers={**PASS, "Auto-Submitted": "auto-replied"}), REC, True, 0, ("ignore", "auto", None, None)),
    (_msg(), None, True, 0, ("hold", "unknown", None, None)),
    (_msg(), {**REC, "state": "declined"}, True, 0, ("hold", "revoked", "jordan@example.org", "held")),
    (_msg(), REC, False, 0, ("hold", "not_public", "jordan@example.org", "not_public")),
    (_msg(), {**REC, "live": False}, True, 0, ("hold", "expired", "jordan@example.org", "expired")),
    (_msg("pat@example.org"), REC, True, 0, ("hold", "forwarded", "pat@example.org", "forwarded")),
    (_msg("pat@example.org", FAIL), REC, True, 0, ("hold", "forwarded", None, None)),
    (_msg("pat@example.org"), REC, True, 5, ("drop", "forwarded", None, None)),
    (_msg(headers=FAIL), REC, True, 0, ("hold", "dmarc", "jordan@example.org", "held")),
    (_msg(text="> quoted only"), REC, True, 0, ("ignore", "empty", "jordan@example.org", "empty")),
    (_msg(), REC, True, 0, ("post", None, "jordan@example.org", "posted")),
])
def test_each_check_decides_what_happens_and_who_hears(msg, rec, public, fwd, want):
    d = rp.decide(msg, rec, public, fwd)
    assert (d["action"], d["reason"], d["receipt_to"], d["receipt"]) == want


def test_nothing_but_the_one_path_writes_an_answer_from_mail():
    hits = []
    for root in ("modules", "routers"):
        for name in os.listdir(os.path.join(API, root)):
            if name.endswith(".py"):
                src = open(os.path.join(API, root, name)).read()
                if re.search(r"via\s*=\s*[\"']email[\"']", src):
                    hits.append(f"{root}/{name}")
    assert hits == ["routers/site_questions.py"], hits
    assert ROUTER.count('via="email"') == 1, "only _post_answer"


def test_the_reply_doors_are_machine_only_and_the_decision_a_managers():
    for name in ("reply_received", "reply_post", "reply_takedown"):
        body = ROUTER[ROUTER.index(f"async def {name}"):]
        assert body.index("await require_editor(request)") < 600, name
    decide = ROUTER[ROUTER.index("async def reply_decide"):]
    assert 'ps.project_access(person, project)["manager"]' in decide[:1500]
    assert '"to": row["from_email"] if row["dmarc"] else None' in decide, "a decline is said only to a verified sender"


# ── against a throwaway Postgres ─────────────────────────────────────────────

DSN = os.environ.get("SITE_TASKS_TEST_PG_DSN") or os.environ.get("ASK_TEST_PG_DSN")
pg = pytest.mark.skipif(not DSN, reason="SITE_TASKS_TEST_PG_DSN not set (needs a throwaway Postgres)")


async def _fresh():
    import asyncpg
    c = await asyncpg.connect(DSN)
    await c.execute("DROP TABLE IF EXISTS project_site_reply, project_site_recommendation, recommendation_optout, project_site_comment")
    await c.execute("DO $$ BEGIN CREATE ROLE databook_mcp; EXCEPTION WHEN duplicate_object THEN NULL; END $$")
    await c.execute("GRANT SELECT ON ALL TABLES IN SCHEMA public TO databook_mcp")
    rp._ready = sr._ready = sc._ready = False
    return c


@pg
def test_the_reply_address_works_thirty_days_and_a_held_reply_is_kept_once():
    async def run():
        c = await _fresh()
        try:
            a = await sr.recommend(c, "p", {"slug": "open", "number": 24}, "jordan@example.org", None, None, 5, "sam@example.org")
            reply = (await sr.due(c))[0]["items"][0]["reply_token"]
            await sr.mark_sent(c, [a["id"]], True)
            rec = await rp.find(c, 24, reply)
            assert rec["id"] == a["id"] and rec["live"] is True and rec["email"] == "jordan@example.org"
            assert await rp.find(c, 25, reply) is None, "the number is part of the address"
            await c.execute("UPDATE project_site_recommendation SET reply_expires_at = now() - interval '1 second'")
            assert (await rp.find(c, 24, reply))["live"] is False
            msg = {**_msg("pat@example.org"), "message_id": "<m1@example.org>"}
            d = rp.decide(msg, rec, True, 0)
            assert await rp.hold(c, rec, d, msg) is not None
            assert await rp.hold(c, rec, d, msg) is None, "the webhook again: held once"
            assert await rp.forwarded_count(c, a["id"]) == 1
            held = await rp.held(c, "p")
            assert [(h["from_email"], h["reason"], h["dmarc"], h["wrote_to"]) for h in held] == \
                [("pat@example.org", "forwarded", True, "jordan@example.org")]
            assert await rp.decided(c, "p", held[0]["id"], False, 9) is not None
            assert await rp.decided(c, "p", held[0]["id"], True, 9) is None, "decided once"
            assert not await c.fetchval("SELECT has_table_privilege('databook_mcp', 'project_site_reply', 'SELECT')")
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_take_it_down_works_with_its_key_once():
    async def run():
        c = await _fresh()
        try:
            await sc.ensure_schema(c)
            cid = await c.fetchval("INSERT INTO project_site_comment (project, target_kind, target_id, person_id, body, via) "
                                   "VALUES ('p', 'question', 'open', 3, 'Two', 'email') RETURNING id")
            await sr.ensure_schema(c)
            rid = await rp.posted(c, {"id": None, "project": "p", "slug": "open", "number": 24}, "jordan@example.org", "Two",
                                  cid, "<m2@example.org>", "take-it-down-key-0123456789")
            r = await rp.by_takedown(c, "take-it-down-key-0123456789")
            assert r["id"] == rid and r["comment_id"] == cid
            await rp.taken_down(c, rid)
            assert await rp.by_takedown(c, "take-it-down-key-0123456789") is None
            assert await rp.by_takedown(c, "another-key") is None
        finally:
            await c.close()
    asyncio.run(run())
