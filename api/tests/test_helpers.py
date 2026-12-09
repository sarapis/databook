"""AI helpers (docs/AI-HELPERS-PLAN.md): the registry, the job finder's title cards, and the rules
the plan sets for every helper.

- The model never builds a card: it names codes; modules/titlecards builds each card from the
  record, and a code with no record is dropped.
- Both halves of the registry (api/modules/helpers.py, agent/helpers.py) name the same helpers
  with the same limits and refusal.
- A reader's words reach the full-text query only as letters (no tsquery syntax).
- Helper runs are private (revoked from the MCP role) and no helper code saves a follow or a
  wanted title: those are the reader's own clicks on the site's forms.
"""
import datetime as dt
import importlib.util
import os
import re
import sys

import pytest

API = os.path.join(os.path.dirname(__file__), "..")
ROOT = os.path.join(API, "..")


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(*path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod          # a dataclass looks its module up while it is built
    spec.loader.exec_module(mod)
    return mod


tc = _load("_titlecards_t", API, "modules", "titlecards.py")
hm = _load("_helpers_api_t", API, "modules", "helpers.py")
ah = _load("_helpers_agent_t", ROOT, "agent", "helpers.py")


def _src(*p):
    return open(os.path.join(*p), encoding="utf-8").read()


# ── the plain search (H0) ──────────────────────────────────────────────────

def test_words_keep_letters_drop_stop_words_and_cap():
    assert tc.words("I studied Accounting and want a steady office job!") == \
        ["studied", "accounting", "steady", "office"]
    assert tc.words("") == [] and tc.words(None) == []
    assert len(tc.words(" ".join(f"word{c}" for c in "abcdefghijklmnopqrstuvwxyz") + " " +
                        " ".join(["nursing", "parks", "engineer", "planner", "lawyer", "electrician",
                                  "inspector", "clerk", "social", "worker", "recreation", "auditor",
                                  "fireman", "driver"]))) <= tc.MAX_WORDS


@pytest.mark.parametrize("text", ["nurse') | !(x", "a:*&b", "<-> nursing & !!", "'; DROP TABLE title_summary; --"])
def test_no_reader_text_reaches_the_tsquery_as_syntax(text):
    q = tc.tsquery(tc.words(text))
    assert re.fullmatch(r"([a-z]+:\*)( \| [a-z]+:\*)*|", q), q


def test_by_work_binds_every_value_and_caps_the_limit():
    sql, params = tc.by_work_sql(["nurse"], min_pay=90000, has_postings=True, limit=500)
    assert params == ["nurse:*", tc.MIN_PEOPLE, 90000, tc.MAX_CARDS]
    assert "90000" not in sql and "nurse" not in sql, "values are bound, never formatted in"
    assert "s.in_titles_dataset" in sql and "coalesce(s.people, 0) >= $2" in sql
    assert "coalesce(s.salaried_max_pay, s.band_max) >= $3" in sql and "open_postings, 0) > 0" in sql
    assert sql.rstrip().endswith("LIMIT $4")
    sql, params = tc.by_work_sql(["clerk"])
    assert params == ["clerk:*", tc.MIN_PEOPLE, tc.MAX_CARDS] and ">= $3" not in sql


def test_a_card_carries_only_the_records_figures_each_named():
    r = {"title_code": "40510", "title": "Accountant", "people": 812.0, "salaried_min_pay": 61000,
         "salaried_max_pay": 92000.4, "duties": "Under supervision, performs accounting work. More.",
         "qualifications": "A baccalaureate degree " + "x " * 200, "next_exam_open": dt.date(2026, 12, 1),
         "next_exam_close": dt.date(2026, 12, 20), "open_postings": 4, "lists": 1, "agencies": 30,
         "cl_year": 2025, "jobs_as_of": dt.date(2026, 12, 1)}
    c = tc.card(r, today=dt.date(2026, 12, 2))
    assert c["href"] == "/t/40510/overview" and c["jobs_href"] == "/t/40510/jobs"
    assert c["pay"] == {"min": 61000, "max": 92000, "of": "paid"}
    assert c["duties"] == "Under supervision, performs accounting work."
    assert c["takes"].endswith("…") and len(c["takes"]) <= tc.QUAL_CHARS + 1
    assert c["exam"] == {"state": "open", "opens": "2026-12-01", "closes": "2026-12-20"}
    assert c["as_of"] == {"civil_list": 2025, "jobs": "2026-12-01"}
    band = tc.card({"title_code": "13632", "band_min": 80000, "band_max": 120000})
    assert band["pay"] == {"min": 80000, "max": 120000, "of": "band"} and band["open_postings"] == 0
    assert tc.card({"title_code": "10251"})["pay"] is None


def test_exam_states():
    today = dt.date(2026, 12, 2)
    assert tc.exam_state({"next_exam_open": "2027-01-05", "next_exam_close": "2027-01-25"}, today)["state"] == "scheduled"
    assert tc.exam_state({"last_exam_close": "2025-03-01"}, today) == {"state": "last", "closed": "2025-03-01"}
    assert tc.exam_state({"next_exam_close": "2026-11-01", "last_exam_close": "2026-11-01"}, today)["state"] == "last"
    assert tc.exam_state({}, today) == {"state": "none"}


def test_ordered_keeps_the_models_order_and_drops_codes_with_no_record():
    rows = [{"title_code": "13632"}, {"title_code": "40510"}]
    assert [c["code"] for c in tc.ordered(rows, ["40510", "99999", "13632"])] == ["40510", "13632"]


@pytest.mark.parametrize("raw,want", [("40510", "40510"), ("6070", "06070"), ("1000b", "1000B"), (" 10-001 ", "10001"),
                                      ("", None), ("123456", None), (None, None)])
def test_clean_code(raw, want):
    assert tc.clean_code(raw) == want


# ── the registry (§2) ──────────────────────────────────────────────────────

def test_both_halves_of_the_registry_agree():
    assert set(hm.HELPERS) == set(ah.HELPERS)
    for key, api in hm.HELPERS.items():
        agent = ah.HELPERS[key]
        assert re.match(hm.KEY, key)
        assert api["max_refinements"] == agent.max_refinements, key
        assert api["max_cards"] == agent.max_suggestions, key
        assert api["refusal"] == agent.refusal, key
        assert api["cards"] == agent.cards, key
        assert hm.REQUEST_CHARS == ah.REQUEST_CHARS
        assert os.path.exists(os.path.join(ROOT, "agent", "helper_prompts", agent.prompt)), agent.prompt
        assert agent.eval_suite and os.path.exists(os.path.join(ROOT, "agent", "helper_evals", agent.eval_suite + ".csv"))


def test_caps_come_from_the_registry_and_an_env_override(monkeypatch):
    assert hm.cap("job-finder", "person") == hm.HELPERS["job-finder"]["caps"]["person"]
    monkeypatch.setenv("HELPER_JOB_FINDER_DEVICE", "2")
    assert hm.cap("job-finder", "device") == 2


def test_both_switches_default_off_and_the_ceiling_share_is_bounded(monkeypatch):
    for v in ("HELPERS", "HELPERS_PUBLIC", "HELPERS_CEILING_SHARE"):
        monkeypatch.delenv(v, raising=False)
    assert not hm.signed_in_on() and not hm.public_on()
    assert hm.ceiling_share() == hm.CEILING_SHARE_DEFAULT
    monkeypatch.setenv("HELPERS_CEILING_SHARE", "7")
    assert 0 < hm.ceiling_share() <= 1


def test_clean_inputs():
    assert hm.clean_inputs("job-finder", None) == {}
    assert hm.clean_inputs("job-finder", {"min_pay": "$85,000", "education": "bachelor", "exam_ok": "1"}) == \
        {"min_pay": 85000, "education": "bachelor", "exam_ok": True}
    assert hm.clean_inputs("job-finder", {"exam_ok": "0"}) == {"exam_ok": False}
    for bad in ({"min_pay": "lots"}, {"min_pay": 9_000_000}, {"education": "phd-ish"}, "text"):
        with pytest.raises(ValueError):
            hm.clean_inputs("job-finder", bad)


def test_clean_request():
    assert hm.clean_request("  parks   and\nkids ") == "parks and kids"
    for bad in ("", "   ", "x" * (hm.REQUEST_CHARS + 1)):
        with pytest.raises(ValueError):
            hm.clean_request(bad)


def test_signed_out_runs_expire_unless_rated():
    assert "person_id IS NULL" in hm.EXPIRE_SQL and "{rated}" in hm.EXPIRE_SQL
    assert "helper_run_id = h.id" in hm.EXPIRE_RATED_CLAUSE
    assert hm.RETENTION_DAYS == 30
    assert "person_id IS NULL" in hm.EXPIRE_RECORDS_SQL and "visibility = 'private'" in hm.EXPIRE_RECORDS_SQL


# ── the rules every helper keeps ───────────────────────────────────────────

def test_helper_runs_are_private_from_the_mcp():
    src = _src(API, "routers", "helpers.py")
    assert "REVOKE ALL ON" in src and "hm.TABLES" in src and "can still read" in src
    made = set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", hm.DDL))
    assert made == set(hm.TABLES)
    mcp = _src(API, "mcp_server.py")
    assert not [t for t in hm.TABLES if t in mcp]


def test_no_helper_code_saves_a_follow_or_a_wanted_title():
    """The plan's one hard rule on actions: the reader clicks the site's own forms."""
    for path in ((API, "routers", "helpers.py"), (API, "modules", "helpers.py"),
                 (ROOT, "agent", "helper_run.py"), (ROOT, "agent", "helpers.py")):
        src = _src(*path).lower()
        for table in ("person_follow", "follow_", "wanted_title", "person_title"):
            assert not re.search(r"(insert into|update|delete from)\s+" + table, src), (path, table)


def test_the_ticket_reads_the_helper_columns_and_redeem_routes_by_mode():
    ask = _src(API, "routers", "ask.py")
    live = re.search(r'LIVE_TICKET_SQL = (?:"""|\()(.*?)(?:"""|\)\n)', ask, re.S).group(1)
    for col in ("helper", "helper_input", "helper_refine"):
        assert col in live, col
    assert "ADD COLUMN IF NOT EXISTS helper " in ask, "ask's DDL adds the ticket's helper columns (redeem reads them)"
    assert "helpers.redeem(" in ask and "helpers.settle(" in ask


def test_the_cards_routes_sit_before_the_title_route():
    main = _src(API, "main.py")
    assert main.index("app.include_router(title_cards_router)") < main.index("@app.get('/get/titles/{id}'")
    assert main.index("app.include_router(helpers_router)") > 0


def test_the_plain_search_takes_a_body_never_a_query_string():
    """What a reader types (and their pay floor) never sits in a URL, so never in an access log."""
    src = _src(API, "routers", "title_cards.py")
    assert '@router.post("/get/titles/by-work"' in src and '@router.get("/get/titles/by-work"' not in src
    web = _src(ROOT, "app", "routes", "web.php")
    assert "Route::post('/titles/by-work'" in web and "Route::get('/titles/by-work'" not in web
    js = _src(ROOT, "app", "public", "js", "ai-helper.js")
    assert "URLSearchParams" not in js and "method: 'POST'" in js


def test_a_card_shows_its_title_title_cased_and_a_cut_name_says_so():
    """The card names a title as the Work tab does (Str::title), never the dataset's capitals;
    a name the City cut at 30 characters and no source completes ends in "…"."""
    import shutil
    import subprocess
    js = _src(ROOT, "app", "public", "js", "ai-helper.js")
    assert "el('a', 'db-helper-card-title', titleName(c.title))" in js
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    fn = re.search(r"var CUT = 30;.*?\n    }\n", js, re.S).group(0)
    names = ["ACCOUNTANT", "COMPUTER SPECIALIST (SOFTWARE)", "CASE - MANAGEMENT NURSE (FIRE", "TRACTOR-TRAILER OPERATOR"]
    out = subprocess.run([node, "-e", fn + f"console.log(JSON.stringify({names!r}.map(titleName)))"],
                         capture_output=True, text=True, check=True).stdout
    import json
    assert json.loads(out) == ["Accountant", "Computer Specialist (Software)", "Case - Management Nurse (Fire…",
                               "Tractor-Trailer Operator"]
