"""What can be followed is data (docs/FOLLOWING-EXPANSION-PLAN.md §3: G1–G3, G5–G7).

Pinned, each a class of mistake:
  - G1: a kind is an entry in api/seed/follow_kinds.json (byte-copied to the app) PLUS a target rule
    and a match rule in modules/follows.py; one without the other cannot be followed or never hears
    anything. The follow.kind CHECK is rebuilt from the file by ensure(), never hand-written;
  - G2: a busy target's week is ONE line naming its records, deduped per target and week;
  - G3: one follow gets at most MAX_LINES lines in an email, and the rest are counted, not dropped;
  - G5: every kind says whether its detector reads every target or only followed ones;
  - G6: only titles are ever counted publicly (the most-followed list).
"""
import asyncio
import datetime as dt
import importlib.util
import json
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")
SEED = os.path.join(API, "seed", "follow_kinds.json")
APP_COPY = os.path.join(ROOT, "app", "resources", "data", "follow_kinds.json")


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, *path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


fl = _load("_follows_kinds", "modules", "follows.py")


def _read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


def test_the_app_reads_a_byte_identical_copy_of_the_kinds():
    assert open(SEED, "rb").read() == open(APP_COPY, "rb").read(), (
        "edit api/seed/follow_kinds.json and copy it to app/resources/data/ (the app image cannot read api/)")


def test_every_kind_has_a_target_rule_a_match_rule_and_its_words():
    data = json.load(open(SEED, encoding="utf-8"))
    groups = {g["key"] for g in data["groups"]}
    for k in data["kinds"]:
        name = k["kind"]
        assert name in fl.TARGETS, f"{name}: no target rule (modules/follows.TARGETS)"
        assert name in fl.MATCH, f"{name}: no match rule (modules/follows.MATCH)"
        assert k["group"] in groups, f"{name}: group {k['group']!r} is not a Feed group"
        assert k["detect"] in ("all", "followed"), f"{name}: say whether its detector reads every target (G5)"
        for field in ("noun", "button", "lead", "how_often"):
            assert k.get(field, "").strip(), f"{name}: no {field} (the panel prints it)"
        assert len({o["key"] for o in k["options"]}) == len(k["options"]), f"{name}: an option twice"
    assert set(fl.TARGETS) == set(fl.KINDS) == set(fl.MATCH), "a rule for a kind the file does not list"


def test_the_kinds_are_what_they_were_before_the_file():
    # The four kinds and their options, in order (title's postings option is J2's "posting_new").
    assert fl.KINDS == ("title", "list_position", "job_search", "saved_posting", "org", "vendor", "capital_project",
                        "place_district", "place_building", "near", "school", "facility", "council_bill", "council_committee", "council_member",
                        "council_topic", "notices", "contract", "project", "search")
    assert [k for k, _ in fl.OPTIONS["title"]] == ["exam_window", "list_established", "certified", "posting_new"]
    assert [k for k, _ in fl.OPTIONS["contract"]] == ["amount_changed", "end_changed", "ending_soon", "paid"]
    assert fl.clean("title", "70210")["options"] == dict.fromkeys(["exam_window", "list_established", "certified", "posting_new"], True)


def test_an_option_offered_unticked_stays_off_for_a_follow_that_never_saved_it():
    old = fl.OPTION_ON["title"]["posting_new"]
    try:
        fl.OPTION_ON["title"]["posting_new"] = False
        assert not fl.opted("title", {}, "posting_new"), "a default-off option is off when not saved"
        assert fl.opted("title", {"posting_new": True}, "posting_new")
        assert fl.clean("title", "70210")["options"]["posting_new"] is False
        assert not fl.wants({"kind": "title", "options": {}, "params": {"postings": "each"}}, {"event": "posting_new"})
    finally:
        fl.OPTION_ON["title"]["posting_new"] = old


def test_an_unknown_kind_is_refused_with_a_sentence():
    with pytest.raises(fl.Invalid, match="cannot be followed"):
        fl.clean("agency_head", "Jane Doe")


def test_a_kind_name_that_is_not_a_plain_word_is_refused(tmp_path):
    bad = json.load(open(SEED, encoding="utf-8"))
    bad["kinds"][0]["kind"] = "title'); DROP TABLE follow; --"
    p = tmp_path / "k.json"
    p.write_text(json.dumps(bad))
    with pytest.raises(ValueError):
        fl.load_kinds(str(p))
    with pytest.raises(ValueError):
        fl.kind_check_sql(["title", "x y"])


def test_the_kind_check_is_rebuilt_from_the_file_only_when_it_differs():
    sql = fl.kind_check_sql()
    for k in fl.KINDS:
        assert f"'{k}'" in sql
    assert "CHECK (kind IN (" not in fl.DDL, "the CHECK comes from the kinds file, never the DDL"

    class Conn:
        def __init__(self, have):
            self.have, self.ran = have, []

        async def fetchval(self, q, *a):
            return self.have

        async def execute(self, q, *a):
            self.ran.append(q)

    same = Conn("CHECK ((kind = ANY (ARRAY['title'::text, 'list_position'::text, 'job_search'::text, 'saved_posting'::text, 'org'::text, 'vendor'::text, 'capital_project'::text, 'place_district'::text, 'place_building'::text, 'near'::text, 'school'::text, 'facility'::text, 'council_bill'::text, 'council_committee'::text, 'council_member'::text, 'council_topic'::text, 'notices'::text, 'contract'::text, 'project'::text, 'search'::text])))")
    assert asyncio.run(fl.ensure_kind_check(same)) is False and same.ran == []
    old = Conn("CHECK ((kind = ANY (ARRAY['title'::text, 'list_position'::text])))")
    assert asyncio.run(fl.ensure_kind_check(old)) is True
    assert "DROP CONSTRAINT IF EXISTS follow_kind_check" in old.ran[0] and old.ran[1] == sql
    assert "await ensure_kind_check(conn)" in _read("api", "modules", "follows.py")


def _single(i):
    return {"event": "posting_new", "scope": ["title:70210"], "facts": {"job_id": str(i)},
            "sentence": f"Posting {i}", "record_url": f"https://databook.nyc/jobs/{i}", "source_url": None,
            "occurred_on": "2026-11-24", "dedupe": f"posting_new|{i}"}


def test_a_busy_week_is_one_line_naming_its_records_and_a_quiet_one_stays_single():
    five = [_single(i) for i in range(fl.ROLLUP_ABOVE)]
    assert fl.roll_up(five, event="posting_new", scope=["title:70210"], key="70210", week="2026-11-26",
                      sentence="x", record_url="u") == five, "at the threshold: single items"
    twelve = [_single(i) for i in range(12)]
    out = fl.roll_up(twelve, event="posting_new", scope=["title:70210"], key="70210", week="2026-11-26",
                     sentence="12 new postings in Sanitation Worker this week.", record_url="https://databook.nyc/t/70210/positions")
    assert len(out) == 1
    e = out[0]
    assert e["event"] == "posting_new", "the reader's option decides a roll-up as it would a single"
    assert e["facts"]["rollup"] is True and e["facts"]["count"] == 12 and len(e["facts"]["records"]) == 12
    assert e["occurred_on"] == "2026-11-23" and e["dedupe"] == "posting_new|rollup|70210|2026-11-23", "Monday of the week"
    assert e["sentence"].startswith("12 new postings")


def test_an_email_shows_five_lines_per_follow_and_counts_the_rest():
    lines, more = fl.capped(list(range(28)))
    assert lines == [0, 1, 2, 3, 4] and more == 23
    assert fl.capped([1, 2]) == ([1, 2], 0)


def test_only_titles_are_counted_publicly_and_the_popular_list_says_so():
    assert fl.COUNTED_PUBLICLY == ("title",)
    src = _read("api", "routers", "follows.py")
    popular = src[src.index('@router.get("/oce/follows/popular"'):]
    popular = popular[:popular.index("@router.", 10)]
    assert "f.kind = 'title'" in popular, "the most-followed list counts titles only (G6)"


def test_a_detector_that_reads_nothing_fails():
    # G7: each detector raises a fail on zero rows (a quiet week is not a detector that looked at nothing).
    src = _read("api", "build_follow_events.py")
    for name in ("titles", "lists", "solicitations", "postings"):
        body = src[src.index(f"async def {name}("):]
        body = body[:body.index("\nasync def ", 10)]
        assert "if not rows" in body or "if not certs" in body or "is missing or empty" in body, name
        assert '"status": "fail"' in body, name
    assert "sys.exit(1)" in src
    assert fl.detects_all("title") and not fl.detects_all("contract")


def test_every_choice_is_one_the_target_rule_keeps():
    for k in json.load(open(SEED, encoding="utf-8"))["kinds"]:
        for ch in k.get("choices", []):
            target = {"title": "70210", "contract": "CT185820261234"}.get(k["kind"], "x")
            if ch.get("multiple"):                    # checkboxes: none ticked is "any", so no default
                assert "default" not in ch and all(v["value"] for v in ch["values"]), k["kind"]
                every = [v["value"] for v in ch["values"]]
                got = fl.clean(k["kind"], target, {ch["key"]: list(reversed(every))})["params"]
                assert got.get(ch["key"]) == every, f"{k['kind']}: {ch['key']} keeps every value, in order"
                continue
            assert ch["default"] in [v["value"] for v in ch["values"]], k["kind"]
            for v in [v for v in ch["values"] if v["value"] != ""]:          # "" is "any": no value stored
                got = fl.clean(k["kind"], target, {ch["key"]: v["value"]})["params"]
                assert got.get(ch["key"]) == v["value"], f"{k['kind']}: {ch['key']}={v['value']} is dropped"
