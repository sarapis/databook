"""Full civil-service title names (modules/titlenames, 2026-10-27).

The titles dataset cuts every name at 30 characters ("POLICE OFFICER (RECURRING NIGH");
on 2026-10-27, 1,392 of 2,629 codes had a name of exactly that length. A cut name is
completed only from a LONGER name that BEGINS with it, so it can never become another
title's name; payroll, which has no code, only when exactly one of its names fits.
"""
import importlib.util
import os
import re

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("titlenames", os.path.join(API, "modules", "titlenames.py"))
tn = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tn)

CUT = "CITY RESEARCH SCIENTIST (ALL C"           # 30 characters, as published


def test_only_a_name_of_exactly_thirty_characters_is_completed():
    assert len(CUT) == tn.CUT
    assert tn.complete("STAFF ANALYST", {"positionschedule": ["STAFF ANALYST (SOMETHING LONGER)"]}) == ("STAFF ANALYST", "titles")


def test_a_candidate_must_continue_the_cut_name_and_be_longer():
    assert tn.complete(CUT, {"provisionals": ["CITY RESEARCH SCIENTIST (ALL CITY AGENCIES)"]}) == \
        ("CITY RESEARCH SCIENTIST (ALL CITY AGENCIES)", "provisionals")
    # another title's name, or one no longer than the cut, never replaces it
    assert tn.complete(CUT, {"provisionals": ["CITY PLANNER (ALL CITY AGENCIES AND MORE)", CUT]}) == (CUT, "titles")


def test_sources_in_order_and_the_exam_schedules_capitals_are_normalised():
    coded = {"examschedule": ["City Research Scientist (All City Agencies) (Prom)"],
             "positionschedule": ["CITY RESEARCH SCIENTIST (ALL CITY AGENCIES)"]}
    assert tn.complete(CUT, coded)[1] == "positionschedule"
    assert tn.complete(CUT, {"examschedule": coded["examschedule"]}) == \
        ("CITY RESEARCH SCIENTIST (ALL CITY AGENCIES) (PROM)", "examschedule")


def test_payroll_has_no_code_so_only_a_single_fit_counts():
    one = ["CITY RESEARCH SCIENTIST (ALL CITY AGENCIES)", "SOMETHING ELSE ENTIRELY, LONGER THAN THIRTY"]
    assert tn.complete(CUT, {}, one) == ("CITY RESEARCH SCIENTIST (ALL CITY AGENCIES)", "payroll")
    two = one + ["CITY RESEARCH SCIENTIST (ALL CITY HOSPITALS)"]
    assert tn.complete(CUT, {}, two) == (CUT, "titles"), "ambiguous: left as published"


def test_build_writes_one_row_per_published_code():
    rows = tn.build({"21744": CUT, "12626": "STAFF ANALYST"},
                    {"21744": {"provisionals": ["CITY RESEARCH SCIENTIST (ALL CITY AGENCIES)"]}}, [])
    assert rows == [("12626", "STAFF ANALYST", "STAFF ANALYST", "titles"),
                    ("21744", CUT, "CITY RESEARCH SCIENTIST (ALL CITY AGENCIES)", "provisionals")]


def _src(*p):
    return open(os.path.join(API, *p), encoding="utf-8").read()


def test_every_reader_of_the_published_name_maps_it_through_the_one_module():
    """The title endpoints, search and MCP read nyccivilservicetitles directly; each maps the
    name through titlenames.full_names, and the rollup writes title_name and uses it."""
    main = _src("main.py")
    for ep in ("get_all_civil_titles", "get_civil_title_profile"):
        body = main[main.index(f"async def {ep}"):][:400]
        assert "_full_title_names(" in body, ep
    assert "titlenames.full_names(" in _src("routers", "search.py")
    assert _src("mcp_server.py").count("titlenames.full_names(query)") == 2
    roll = _src("build_title_rollups.py")
    assert '"title_name"' in roll and "titlenames.build(" in roll
    assert '"title": (full_names or {}).get(code)' in roll
    dash = _src("generate_dashboard.py")                 # the /titles explorer's data file
    assert "FROM title_name WHERE source <> 'titles'" in dash and 'titles[r["c"]]["d"] = r["full_name"]' in dash


def test_the_lookup_falls_back_to_the_published_name_when_the_table_is_missing():
    import asyncio

    async def broken(sql):
        raise RuntimeError('relation "title_name" does not exist')

    tn._cache.update(at=0.0, names={})
    assert asyncio.run(tn.full_names(broken)) == {}


def test_a_spec_title_may_carry_its_header_in_front_but_must_still_continue_the_cut_name():
    # 2026-10-28: the extracted specs put the agency or occupational group before the title.
    cut = "CONFIDENTIAL STENOGRAPHER (FIR"
    assert tn.complete(cut, {"spec": ["FIRE DEPARTMENT (057) CONFIDENTIAL STENOGRAPHER (FIRE DEPARTMENT)"]}) == \
        ("CONFIDENTIAL STENOGRAPHER (FIRE DEPARTMENT)", "spec")
    assert tn.complete(CUT, {"spec": ["COMPUTERÂ SERVICE GROUP [317] CITY RESEARCH SCIENTIST (ALL CITY AGENCIES)"]})[1] == "spec"
    # mid-word, twice, or not at all: left as published
    assert tn.complete(cut, {"spec": ["XCONFIDENTIAL STENOGRAPHER (FIRE DEPARTMENT)"]}) == (cut, "titles")
    assert tn.complete(cut, {"spec": [cut + "E) " + cut + "E)"]}) == (cut, "titles")
    # only the specs may carry a header: a coded source must begin with the name
    assert tn.complete(cut, {"positionschedule": ["FIRE DEPARTMENT (057) CONFIDENTIAL STENOGRAPHER (FIRE DEPARTMENT)"]}) == (cut, "titles")


def test_a_curated_name_comes_first_and_is_held_to_the_same_rule():
    cut = "DEPUTY EXECUTIVE DIRECTOR (HA)"
    assert tn.complete(CUT, {"curated": ["CITY RESEARCH SCIENTIST (ALL CITY AGENCIES)"],
                             "provisionals": ["CITY RESEARCH SCIENTIST (ALL CITY AGENCIES AND MORE)"]}) == \
        ("CITY RESEARCH SCIENTIST (ALL CITY AGENCIES)", "curated")
    assert tn.complete(cut, {"curated": ["SOMEONE ELSE ENTIRELY (HOUSING AUTHORITY)"]}) == (cut, "titles")
    assert tn.CODED[0] == "curated" and "spec" in tn.CODED


def test_the_curated_file_needs_a_source_for_every_row(tmp_path):
    import importlib.util as iu, sys, types
    p = tmp_path / "names.csv"
    p.write_text("title_code,full_name,source_url,note\n"
                 "123,CITY RESEARCH SCIENTIST (ALL CITY AGENCIES),https://www.nyc.gov/x,\n"
                 "456,NO SOURCE GIVEN (AT ALL HERE TODAY),,\n", encoding="utf-8")
    src = open(os.path.join(API, "build_title_rollups.py"), encoding="utf-8").read()
    body = src.split("def curated_names(", 1)[1].split("\n\n\n", 1)[0]
    ns = {"os": os, "CURATED_NAMES_CSV": str(p)}
    exec("def curated_names(" + body, ns)
    assert ns["curated_names"](str(p)) == {"00123": ["CITY RESEARCH SCIENTIST (ALL CITY AGENCIES)"]}
    header = open(os.path.join(API, "seed", "title_full_names.csv"), encoding="utf-8").readline().strip()
    assert header == "title_code,full_name,source_url,note"


def test_punctuation_a_source_lost_still_continues_the_cut_name():
    # 2026-10-30, measured on Open Data: the Position Schedule writes "’" as \x1a and the
    # provisionals report as mojibake, so 06893 and 94584-94588 never completed.
    cut = "DIRECTOR OF THE MAYOR’S OFFICE"
    assert tn.complete(cut, {"positionschedule": ["DIRECTOR OF THE MAYOR\x1aS OFFICE OF APPOINTMENTS"]}) == \
        ("DIRECTOR OF THE MAYOR’S OFFICE OF APPOINTMENTS", "positionschedule"), "the published character stands"
    cut = "EXECUTIVE DIRECTOR, MAYOR’S OF"
    assert tn.complete(cut, {"provisionals": ["EXECUTIVE DIRECTOR, MAYORâ€™S OFFICE TO COMBAT ANTISEMITISM"]})[0] == \
        "EXECUTIVE DIRECTOR, MAYOR’S OFFICE TO COMBAT ANTISEMITISM"
    # mojibake is not "longer": the same 30 characters, spelt in more bytes
    assert tn.complete(cut, {"provisionals": ["EXECUTIVE DIRECTOR, MAYORâ€™S OF"]}) == (cut, "titles")
    # a straight apostrophe in one source and a curly one in another are the same name
    assert tn.complete("DIRECTOR, MAYOR'S RECEPTION CO", {"positionschedule": ["DIRECTOR, MAYOR’S RECEPTION COMMITTEE"]})[1] == \
        "positionschedule"


def test_a_lost_character_after_the_cut_is_read_from_its_context_or_refused():
    # 2026-10-30: past the cut the published name says nothing, so the context must. \x1a
    # between a letter and "S" is an apostrophe; between spaces it is a dash.
    assert tn.complete("EXECUTIVE PROGRAM SPECIALIST(M",
                       {"positionschedule": ["EXECUTIVE PROGRAM SPECIALIST(MAYOR\x1aS OFF, ETHNC & COM MEDIA)"]})[0] == \
        "EXECUTIVE PROGRAM SPECIALIST(MAYOR’S OFF, ETHNC & COM MEDIA)"
    cut = "INVESTIGATOR (EMPLOYEE DISCIPL"
    assert tn.complete(cut, {"positionschedule": ["INVESTIGATOR (EMPLOYEE DISCIPLINE \x1a BUILDINGS)"]})[0] == \
        "INVESTIGATOR (EMPLOYEE DISCIPLINE – BUILDINGS)"
    # the boundary counts: the cut ends on the letter before it
    edge = "DIRECTOR, OFFICES OF THE MAYOR"
    assert len(edge) == tn.CUT
    assert tn.complete(edge, {"positionschedule": [edge + "\x1aS AIDES"]})[0] == edge + "’S AIDES"
    # any other context is unknown: refused, and the next source is still tried
    other = {"positionschedule": ["INVESTIGATOR (EMPLOYEE DISCIPLINE\x1aBUILDINGS)"]}
    assert tn.complete(cut, other) == (cut, "titles")
    assert tn.complete(cut, {**other, "examschedule": ["Investigator (Employee Discipline - Buildings)"]}) == \
        ("INVESTIGATOR (EMPLOYEE DISCIPLINE - BUILDINGS)", "examschedule")
    assert tn.complete("DIRECTOR OF THE OFFICE OF MAYO", {"positionschedule": ["DIRECTOR OF THE OFFICE OF MAYOR\x1aSHIP"]})[1] == "titles"
