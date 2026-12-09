"""Following, one whole run (2026-11-25 walkthrough: no test went from a detected change all the
way to a sent email, and no Right-away email had ever been rendered).

Against a real Postgres (ASK_TEST_PG_DSN, as test_follows_review_lows.py; CI sets it), with the
REAL handlers and the REAL detector job:

  follow by email -> confirm (the welcome email's payload, sent once) -> the detector's baseline
  and then a change -> /restricted/follows/due, for a digest reader and a Right-away reader.

What `due` answers is written to app/tests/fixtures/follow-journey/, and the app's FollowTest
feeds those very files to `follows:send` and renders the emails, HTML and plain text. The two
suites meet at those files: change what `due` says and this test fails until the fixture is
regenerated (FOLLOW_JOURNEY_WRITE=1), which then shows in the diff the app is tested against.
"""
import asyncio
import datetime as dt
import importlib.util
import json
import os

import pytest

import routers.follows as r

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIXTURES = os.path.join(ROOT, "app", "tests", "fixtures", "follow-journey")
SECRET = "f" * 40
DSN = os.environ.get("ASK_TEST_PG_DSN")
DB = "follow_journey_test"
pg = pytest.mark.skipif(not DSN, reason="ASK_TEST_PG_DSN not set (needs a throwaway Postgres)")


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, "api", *path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


fl = _load("_follows_journey", "modules", "follows.py")

EMT, FITTER = "53053", "91232"
TODAY = dt.date.today()


class _Keep:
    def __init__(self, conn):
        self._c = conn

    def __getattr__(self, name):
        return getattr(self._c, name)

    async def close(self):
        pass


async def _db():
    import asyncpg
    admin = await asyncpg.connect(DSN)
    try:
        await admin.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
        await admin.execute(f"CREATE DATABASE {DB}")
    finally:
        await admin.close()
    conn = await asyncpg.connect(f"{DSN.rsplit('/', 1)[0]}/{DB}")
    await conn.execute("CREATE TABLE title_summary (title_code text PRIMARY KEY, title text, next_exam_open date, "
                       "next_exam_close date, open_postings int)")
    await conn.execute("CREATE TABLE wegov_orgs (id int PRIMARY KEY, name text, display_name text)")
    await conn.execute("CREATE TABLE list_certification (cert_issue_no text, exam_key text, title_code text, agency_code text, "
                       "certified date, reached numeric, org_id text)")
    await conn.execute("CREATE TABLE title_list (title_code text, exam_no text, established date, latest_expiry date, names int)")
    # The City's spellings, upper case, an acronym and an apostrophe among them.
    await conn.execute("INSERT INTO title_summary VALUES ($1, 'EMERGENCY MEDICAL SPECIALIST-EMT', '2026-06-01', '2026-06-21', 0), "
                       "($2, 'STEAM FITTER''S HELPER', NULL, NULL, 0)", EMT, FITTER)
    await conn.execute("INSERT INTO wegov_orgs VALUES (57, 'FIRE DEPARTMENT', 'Fire Department (FDNY)'), "
                       "(56, 'POLICE DEPARTMENT', 'Police Department (NYPD)')")
    # Already there before anyone follows: the baseline, context for the welcome email, never news.
    await conn.execute("INSERT INTO list_certification VALUES ('C-100', '4009', $1, '57', $3, 212, '57'), "
                       "('C-200', '3044', $2, '56', $3, 18, '56')", EMT, FITTER, TODAY - dt.timedelta(days=30))
    await fl.ensure(conn)
    return conn


async def _drop():
    import asyncpg
    admin = await asyncpg.connect(DSN)
    try:
        await admin.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
    finally:
        await admin.close()


def _detector(monkeypatch):
    d = _load("_bfe_journey", "build_follow_events.py")
    monkeypatch.setattr(d, "fl", fl)                  # conftest's `modules` is a MagicMock
    monkeypatch.setattr(d, "examschedule", _load("_es_journey", "modules", "examschedule.py"))
    monkeypatch.setattr(d, "contractgrain", _load("_cg_journey", "modules", "contractgrain.py"))
    return d


def _body(resp):
    return json.loads(resp.body)


def _fixture(name: str, data: dict) -> None:
    path = os.path.join(FIXTURES, name)
    text = json.dumps(data, indent=2, sort_keys=True) + "\n"
    if os.environ.get("FOLLOW_JOURNEY_WRITE"):
        os.makedirs(FIXTURES, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    with open(path, encoding="utf-8") as f:
        assert json.load(f) == data, f"{name}: what /restricted/follows/due says changed; regenerate with FOLLOW_JOURNEY_WRITE=1"


@pg
def test_a_detected_change_reaches_due_for_a_digest_and_a_right_away_reader(monkeypatch):
    monkeypatch.setenv("FOLLOW_SECRET", SECRET)
    monkeypatch.setattr(r, "fl", fl)

    async def editor(request):
        return None

    async def turnstile(token, ip, action=None):
        return token == "tt"

    async def never_stops(conn, email, kind):
        return False
    monkeypatch.setattr(r, "require_editor", editor)
    monkeypatch.setattr(r.cmr, "_secret", lambda: "turnstile-secret")
    monkeypatch.setattr(r.cmr, "verify_turnstile", turnstile)
    monkeypatch.setattr(r.sr, "stops", never_stops)
    det = _detector(monkeypatch)
    key = fl.hash_key(SECRET)

    async def go():
        conn = await _db()
        try:
            async def keep():
                return _Keep(conn)
            monkeypatch.setattr(r, "_conn", keep)

            # 1. The detectors' first run: what is already there, never news.
            res = await det.build(conn, apply=True, which=("titles", "lists"), today=TODAY)
            assert res["status"] == "ok" and res["titles_baseline"] and res["lists_baseline"], res

            # 2. Two readers follow by email: one in their email, one from an old form that still says
            #    "right away" (read as in my email since one email a day, §3b), without certifications.
            #    A new reader's email is daily (the default since §3b).
            asked = {}
            for email, code, delivery, options in (("digest@example.org", EMT, "digest", {}),
                                                   ("now@example.org", FITTER, "immediate", {"certified": False})):
                b = _body(await r.follow_by_email(None, r.EmailFollowIn(kind="title", target=code, email=email, ip="203.0.113.9",
                                                                       turnstile="tt", delivery=delivery, options=options)))
                assert b["ok"] and b["delivery"] == "digest" and b["cadence"] == "daily", b
                asked[email] = b
            assert asked["digest@example.org"]["label"] == "Emergency Medical Specialist-EMT"
            assert asked["now@example.org"]["label"] == "Steam Fitter's Helper", "never Fitter'S"
            assert asked["now@example.org"]["chosen"] == [l for k, l in fl.OPTIONS["title"] if k != "certified"], \
                "the confirmation email lists what they ticked"
            await conn.execute("INSERT INTO follow_reader (email_hash, cadence) VALUES ($1, 'daily')",
                               fl.email_hash(key, "digest@example.org"))

            # 3. Confirming: the first press carries the welcome email's payload, a second none.
            welcome = _body(await r.confirm(None, r.TokenIn(token=asked["digest@example.org"]["token"])))
            assert welcome["first"] is True and welcome["email"] == "digest@example.org"
            assert set(welcome) == {"ok", "first", "kind", "target", "label", "url", "manage", "chosen", "delivery", "cadence",
                                    "email", "stop", "lately"}, "the app's Follow::welcome reads exactly these"
            assert welcome["cadence"] == "daily" and welcome["delivery"] == "digest"
            assert welcome["stop"] == {"id": welcome["stop"]["id"], "sig": fl.unsub_sig(key, welcome["stop"]["id"])}
            [late] = welcome["lately"]
            assert late["news"] is False and late["on"] == (TODAY - dt.timedelta(days=30)).isoformat(), \
                "the baseline certification is dated context in the welcome"
            assert "names were certified to Fire Department (FDNY)" in late["sentence"]
            again = _body(await r.confirm(None, r.TokenIn(token=asked["digest@example.org"]["token"])))
            assert again["first"] is False and "email" not in again and "lately" not in again, "one welcome, never two"
            now = _body(await r.confirm(None, r.TokenIn(token=asked["now@example.org"]["token"])))
            assert now["first"] is True and now["delivery"] == "digest", "no right away (§3b)"

            # The stop page names the follow, and reading it stops nothing.
            fid = now["stop"]["id"]
            peek = _body(await r.peek(None, r.UnsubIn(id=fid, sig=now["stop"]["sig"])))
            assert peek == {"ok": True, "label": "Steam Fitter's Helper", "url": f"https://databook.nyc/t/{FITTER}", "stopped": False}

            # 4. The next detector run sees a change on each title.
            await conn.execute("UPDATE title_summary SET next_exam_open = '2027-01-05', next_exam_close = '2027-01-26'")
            await conn.execute("INSERT INTO list_certification VALUES ('C-101', '4009', $1, '57', '2026-11-20', 240, '57'), "
                               "('C-201', '3044', $2, '56', '2026-11-20', 25, '56')", EMT, FITTER)
            res = await det.build(conn, apply=True, which=("titles", "lists"), today=TODAY)
            assert res["title_events"] == 2 and res["certified_events"] == 2, res

            # The feed shows the news, never the baseline (2026-11-25).
            feed = await r.feed(key=f"title:{EMT}", limit=50)
            assert [e["event"] for e in feed["events"]] == ["exam_window", "certified"], feed

            # 5. What is due, for each delivery: the fixtures the app's FollowTest sends and renders.
            digest = _body(await r.due(None, mode="digest"))
            immediate = _body(await r.due(None, mode="immediate"))
            # One email a day (§3b): both readers are in the daily run; the right-away run finds no one.
            dr, nr = digest["readers"]
            assert dr["email"] == "digest@example.org" and [e["event"] for e in dr["follows"][0]["events"]] == ["exam_window", "certified"]
            assert nr["email"] == "now@example.org"
            assert [e["event"] for e in nr["follows"][0]["events"]] == ["exam_window"], "a certification was unticked"
            assert immediate["readers"] == [], "no right away"
            _fixture("due-digest.json", digest)
            _fixture("due-immediate.json", immediate)
        finally:
            await conn.close()
            await _drop()
    asyncio.run(go())


@pg
def test_the_one_time_relabel_respells_stored_labels_and_sentences_once(monkeypatch):
    """Labels and sentences written before 2026-11-25 carry str.title()'s casing ("Plumber'S
    Helper", "Specialist-Emt"); `build_follow_events.py --relabel` respells them, a dry run writes
    nothing, and a second run finds nothing left."""
    det = _detector(monkeypatch)
    key = fl.hash_key(SECRET)

    async def go():
        conn = await _db()
        try:
            await conn.execute("INSERT INTO title_summary VALUES ('90698', 'PLUMBER''S HELPER', NULL, NULL, 0)")
            for kind, target, label in (("title", EMT, "Emergency Medical Specialist-Emt"),
                                        ("list_position", f"5105|90698|*", "Plumber'S Helper, exam 5105 list"),
                                        ("contract", "CT1-858-20268800001", "Cloud hosting (CT1-858-20268800001)")):
                await conn.execute("INSERT INTO follow (kind, target, label, email, email_hash, confirmed_at) "
                                   "VALUES ($1, $2, $3, 'a@example.org', $4, now())", kind, target, label, fl.email_hash(key, "a@example.org"))
            await conn.execute(fl.INSERT_EVENT_SQL, *fl.event_args(fl.certified_event(
                {"exam_key": "5105", "title_code": "90698", "agency_code": "56", "cert_issue_no": "C-9", "certified": dt.date(2026, 11, 2),
                 "reached": 40}, "PLUMBER'S HELPER", "Police Department (NYPD)"), True))
            # What the old casing wrote, as prod holds it.
            await conn.execute("UPDATE follow_event SET sentence = replace(sentence, 'Plumber''s Helper', 'Plumber''S Helper'), "
                               "facts = jsonb_set(facts, '{title}', '\"Plumber''S Helper\"')")

            dry = await det.relabel(conn, apply=False)
            assert (dry["status"], dry["follow_labels"], dry["event_sentences"]) == ("dry-run", 2, 1), dry
            assert await conn.fetchval("SELECT label FROM follow WHERE kind = 'title'") == "Emergency Medical Specialist-Emt", \
                "a dry run writes nothing"

            done = await det.relabel(conn, apply=True)
            assert (done["status"], done["follow_labels"], done["event_sentences"]) == ("ok", 2, 1), done
            labels = {r["kind"]: r["label"] for r in await conn.fetch("SELECT kind, label FROM follow")}
            assert labels == {"title": "Emergency Medical Specialist-EMT", "list_position": "Plumber's Helper, exam 5105 list",
                              "contract": "Cloud hosting (CT1-858-20268800001)"}
            ev = await conn.fetchrow("SELECT sentence, facts->>'title' AS title FROM follow_event")
            assert ev["sentence"].startswith("Plumber's Helper, exam 5105: names were certified") and ev["title"] == "Plumber's Helper"

            again = await det.relabel(conn, apply=True)
            assert (again["follow_labels"], again["event_sentences"]) == (0, 0), "once: nothing is left to respell"
        finally:
            await conn.close()
            await _drop()
    asyncio.run(go())


@pg
def test_the_one_time_recase_fixes_stored_addresses_and_never_a_typed_label(monkeypatch):
    """Before #1622 a building follow's label and its events' addresses were str.title()'d ("W 72Nd St");
    `build_follow_events.py --recase-addresses` recases them. A dry run writes nothing; a place's name a person
    typed (a `near` follow, "Within ½ mile of Home") and another kind's label are never touched; a second run
    finds nothing left."""
    det = _detector(monkeypatch)
    key = fl.hash_key(SECRET)

    async def go():
        conn = await _db()
        try:
            for kind, target, label in (("place_building", "1011250025", "1 W 72Nd St, Manhattan"),
                                        ("place_building", "3024790028", "433 Mcguinness Boulevard, Brooklyn"),
                                        ("place_building", "1001260001", "250 Broadway, Manhattan"),
                                        ("near", "17", "Within ½ mile of Mcdonald'S House"),
                                        ("vendor", "123", "Mcdonald Inc")):
                await conn.execute("INSERT INTO follow (kind, target, label, email, email_hash, confirmed_at) "
                                   "VALUES ($1, $2, $3, 'a@example.org', $4, now())", kind, target, label, fl.email_hash(key, "a@example.org"))
            for ev, sentence, facts in (
                    ("hpd_violation", "1 W 72Nd St, Manhattan: an HPD violation, class A (non-hazardous) (inspected 11/30/2026).", {}),
                    ("hpd_violation", "433 Mcguinness Boulevard, Brooklyn: 7 new HPD violations (class A, B or I).",
                     {"records": [{"sentence": "433 Mcguinness Boulevard, Brooklyn: an HPD violation (inspected 11/30/2026)."}]}),
                    ("dob_permit", "DOB issued the first permit for a new building at 12 West 72Nd Street, adding 4 homes (11/30/2026; job B00123).", {}),
                    ("vendor_contract_new", "Mcdonald Inc: a contract was registered.", {})):
                await conn.execute(fl.INSERT_EVENT_SQL, ev, ["x:1"], json.dumps(facts), sentence, None, None, None, True, sentence[:40])

            dry = await det.recase(conn, apply=False)
            assert (dry["status"], dry["follow_labels"], dry["event_sentences"]) == ("dry-run", 2, 3), dry
            assert len(dry["samples"]) == 5 and "'1 W 72Nd St, Manhattan' -> '1 W 72nd St, Manhattan'" in dry["samples"][0]
            assert await conn.fetchval("SELECT label FROM follow WHERE target = '1011250025'") == "1 W 72Nd St, Manhattan", \
                "a dry run writes nothing"

            done = await det.recase(conn, apply=True)
            assert (done["status"], done["rows_written"]) == ("ok", 5), done
            labels = {r["target"]: r["label"] for r in await conn.fetch("SELECT target, label FROM follow")}
            assert labels == {"1011250025": "1 W 72nd St, Manhattan", "3024790028": "433 McGuinness Boulevard, Brooklyn",
                              "1001260001": "250 Broadway, Manhattan", "17": "Within ½ mile of Mcdonald'S House",
                              "123": "Mcdonald Inc"}, "a typed place name and another kind's label are never touched"
            ev = {r["event"] + str(i): r for i, r in enumerate(await conn.fetch("SELECT event, sentence, facts FROM follow_event ORDER BY id"))}
            assert ev["hpd_violation0"]["sentence"].startswith("1 W 72nd St, Manhattan: an HPD violation")
            assert json.loads(ev["hpd_violation1"]["facts"])["records"][0]["sentence"].startswith("433 McGuinness Boulevard, Brooklyn:")
            assert "at 12 West 72nd Street, adding 4 homes" in ev["dob_permit2"]["sentence"]
            assert ev["vendor_contract_new3"]["sentence"] == "Mcdonald Inc: a contract was registered."

            again = await det.recase(conn, apply=True)
            assert (again["status"], again["follow_labels"], again["event_sentences"]) == ("ok", 0, 0), "once: nothing is left"
        finally:
            await conn.close()
            await _drop()
    asyncio.run(go())


@pg
def test_every_follower_has_an_account_and_a_sign_in_finds_its_follows(monkeypatch):
    """docs/FOLLOW-ACCOUNTS-PLAN.md (owner, 2026-11-25). A follow confirmed by email is on /my the
    moment its address signs in (by address, before any attach), and carries the person the app
    made for it once attached; a follow never moves to another person; a stopped one takes none.
    Signed in, a follow that sends email returns the welcome's payload, "No email" none.
    `without-account` lists what the one-time backfill (follows:make-accounts) makes accounts for."""
    monkeypatch.setenv("FOLLOW_SECRET", SECRET)
    monkeypatch.setattr(r, "fl", fl)

    async def editor(request):
        return None

    async def turnstile(token, ip, action=None):
        return True

    async def never_stops(conn, email, kind):
        return False
    monkeypatch.setattr(r, "require_editor", editor)
    monkeypatch.setattr(r.cmr, "_secret", lambda: "turnstile-secret")
    monkeypatch.setattr(r.cmr, "verify_turnstile", turnstile)
    monkeypatch.setattr(r.sr, "stops", never_stops)
    key = fl.hash_key(SECRET)

    class Person:
        def __init__(self, pid, email):
            self.id, self.email = pid, email

    async def go():
        conn = await _db()
        try:
            async def keep():
                return _Keep(conn)
            monkeypatch.setattr(r, "_conn", keep)

            b = _body(await r.follow_by_email(None, r.EmailFollowIn(kind="title", target=EMT, email="Sam@Example.org",
                                                                   ip="203.0.113.9", turnstile="tt")))
            assert _body(await r.confirm(None, r.TokenIn(token=b["token"])))["first"] is True

            # 0. Before any account, the backfill lists the confirmed address (one spelling, the newest).
            assert _body(await r.without_account(None))["emails"] == ["sam@example.org"]

            # 1. The app made person 42 for the address at the confirm: the follow carries it.
            got = _body(await r.attach(None, r.AttachIn(email=" SAM@example.org ", person_id=42)))
            assert got == {"ok": True, "attached": 1}
            assert await conn.fetchval("SELECT person_id FROM follow") == 42
            assert _body(await r.without_account(None))["emails"] == [], "an attached address is not listed again"
            async def as_(p):
                async def person(request):
                    return p
                monkeypatch.setattr(r, "_person", person)

            # 1b. An EXISTING email-only follower (made before accounts): listed the moment their
            #     address signs in, and theirs (person_id) from that first read.
            b2 = _body(await r.follow_by_email(None, r.EmailFollowIn(kind="title", target=FITTER, email="old@example.org",
                                                                    ip="203.0.113.10", turnstile="tt")))
            await r.confirm(None, r.TokenIn(token=b2["token"]))
            await as_(Person(77, "Old@Example.org"))
            listed = _body(await r.mine(None))
            assert [f["label"] for f in listed["follows"]] == ["Steam Fitter's Helper"], listed
            assert await conn.fetchval("SELECT person_id FROM follow WHERE email_hash = $1", fl.email_hash(key, "old@example.org")) == 77
            await as_(Person(42, "sam@example.org"))
            listed = _body(await r.mine(None))
            assert [f["label"] for f in listed["follows"]] == ["Emergency Medical Specialist-EMT"], listed
            # ... and stays listed after the account's address changes.
            await as_(Person(42, "sam.new@example.org"))
            assert len(_body(await r.mine(None))["follows"]) == 1, "the person, not only the address, finds it"

            # 3. Never moved to another person; a second attach is a no-op.
            assert _body(await r.attach(None, r.AttachIn(email="sam@example.org", person_id=43)))["attached"] == 0
            assert await conn.fetchval("SELECT person_id FROM follow") == 42

            # 4. Signed in: a follow that sends email carries the welcome's payload; "No email" none.
            await as_(Person(42, "sam@example.org"))
            w = _body(await r.follow_mine(None, r.MineIn(kind="title", target=FITTER, delivery="immediate")))
            assert set(w["welcome"]) == {"first", "kind", "target", "label", "url", "manage", "chosen", "delivery", "cadence",
                                         "email", "stop", "lately"}, "the app's Follow::welcome reads exactly these"
            assert w["welcome"]["email"] == "sam@example.org" and w["welcome"]["delivery"] == "digest", \
                "an old right-away request is in my email (§3b)"
            assert w["welcome"]["stop"]["sig"] == fl.unsub_sig(key, w["welcome"]["stop"]["id"])
            assert w["welcome"]["manage"]["h"] == fl.email_hash(key, "sam@example.org")
            await conn.execute("INSERT INTO title_summary VALUES ('90698', 'PLUMBER''S HELPER', NULL, NULL, 0)")
            quiet = _body(await r.follow_mine(None, r.MineIn(kind="title", target="90698", delivery="none")))
            assert "welcome" not in quiet, "No email gets no welcome"

            # 4b. The signed manage link is `yours` only to its own reader, signed in, and only on a read.
            h = fl.email_hash(key, "sam@example.org")
            sig = fl.manage_sig(key, h)

            class Req:
                def __init__(self, token):
                    self.headers = {"X-Databook-User": token} if token else {}
                    self.state = type("S", (), {})()

            async def gate(request, role):
                return None, {"sam-token": Person(42, "Sam@Example.org"), "other-token": Person(9, "x@example.org")}[
                    request.headers["X-Databook-User"]]
            monkeypatch.setattr(r, "gate", gate)
            own = _body(await r.manage(Req("sam-token"), r.ManageIn(h=h, sig=sig)))
            assert own["yours"] is True and own["follows"], own
            assert _body(await r.manage(Req("other-token"), r.ManageIn(h=h, sig=sig)))["yours"] is False
            assert _body(await r.manage(Req(None), r.ManageIn(h=h, sig=sig)))["yours"] is False
            assert _body(await r.manage(Req("sam-token"), r.ManageIn(h=h, sig=sig, cadence="weekly")))["yours"] is False, "a change stays on the page"
            viewing = Req("sam-token")
            viewing.state.viewing_as = True
            assert _body(await r.manage(viewing, r.ManageIn(h=h, sig=sig)))["yours"] is False, "never while an admin views as someone"

            # 5. Stopping everything by the signed link: a stopped follow never takes a person.
            await r.stop_all(None, r.StopAllIn(h=fl.email_hash(key, "sam@example.org"),
                                               sig=fl.manage_sig(key, fl.email_hash(key, "sam@example.org"))))
            assert _body(await r.attach(None, r.AttachIn(email="sam@example.org", person_id=44)))["attached"] == 0

            # 6. The stats still tell a follow by email from a signed-in one (confirm_hash, not person_id).
            st = await conn.fetchrow(fl.STATS_SQL)
            assert st["requested_7d"] == 2, "both email follows, though each carries a person now"
        finally:
            await conn.close()
            await _drop()
    asyncio.run(go())
