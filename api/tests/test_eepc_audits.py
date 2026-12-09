"""EEPC audit history on each audited agency's Workforce tab (handoff §7 A4).

Measured 2026-10-19 over all 717 EEPC "Audit Report" rows of govpublist (2000 to
March 2020): the audited agency is read for 717 of them and resolves to an org for
717 (138 orgs; 59 community boards by the register's own names, the rest through
api/seed/eepc_audited_agencies.csv). The session that first measured these found
328 (46%) by name matching alone. Fixtures below are real rows, one per pattern.
"""
import csv
import importlib.util
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")
_spec = importlib.util.spec_from_file_location("eepcaudits", os.path.join(API, "modules", "eepcaudits.py"))
ea = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ea)
SEED = os.path.join(API, "seed", "eepc_audited_agencies.csv")

# (title, description) -> (kind, value)
ROWS = [
    # 1. a short description names the agency (565 of 717 rows)
    ("March 1, 2007 NYCPA Audit Resolution", "NY COUNTY PUBLIC ADMINISTRATOR'S OFFICE",
     ("name", "NY COUNTY PUBLIC ADMINISTRATOR'S OFFICE")),
    ("June 19, 2008 PA Preliminary Determination", "PUBLIC ADVOCATE", ("name", "PUBLIC ADVOCATE")),
    # ...and a generic one ("BROOKLYN COMMUNITY BOARDS") defers to the board the title names
    ("Bk Cb No. 5 - May 22, 2014 Preliminary Determination", "BROOKLYN COMMUNITY BOARDS",
     ("cb", "Brooklyn Community Board # 5")),
    ("July 9, 2013 M Cb 1 Response to Preliminary", "MANHATTAN COMMUNITY BOARD #1",
     ("cb", "Manhattan Community Board # 1")),
    # 2. a long description: "'s" required, so a plural possessive does not cut the name
    ("EEPC Audit Rev...", "Audit, analysis and evaluation of NYC Employees' Retirement System's employment practices",
     ("name", "NYC EMPLOYEES' RETIREMENT SYSTEM")),
    ("x", "Audit, analysis and evaluation of Staten Island Community Board No. 2's Sexual Harassment Prevention",
     ("cb", "Staten Island Community Board # 2")),
    # 3. the title: newer rows' "Monitoring of X's", older rows' acronym after a date
    ("EEPC Audit Rev, Eval and Monitoring of Dept. of Investigation's Emp. Prac. & Proc. from 1.1.2014 to 12.31.2016", "",
     ("name", "DEPT. OF INVESTIGATION")),
    ("September 13, 2012 BERS Preliminary Determination & Resolution", "", ("name", "BERS")),
    ("REPLACEMENT October 29, 2009 FISA Preliminary Determination", "", ("name", "FISA")),
    ("Octobeer_29,_2009_FISA_Audit_Resolution", "", ("name", "FISA")),
    ("Department of Cultural Affairs - Letter of Preliminary Determination, Agency Response", "",
     ("name", "DEPARTMENT OF CULTURAL AFFAIRS")),
]


def test_each_pattern_reads_the_audited_agency():
    for title, desc, want in ROWS:
        assert ea.audited(title, desc) == want, (title, desc)


def test_nothing_found_is_none_never_a_guess():
    assert ea.audited("EEPC", "")[0] == "none"


def test_the_seed_is_unique_and_names_org_ids():
    rows = list(csv.DictReader(open(SEED, encoding="utf-8")))
    keys = [ea.norm(r["name"]) for r in rows]
    assert len(keys) == len(set(keys)), "a name listed twice could point at two orgs"
    assert all(re.fullmatch(r"170\d{6,7}", r["org_id"]) for r in rows), "every row names a register org id"
    by = {ea.norm(r["name"]): r["org_id"] for r in rows}
    # The pairs a wrong guess would swap: the county Public Administrators and the Public Advocate.
    assert by["PUBLIC ADVOCATE"] == "170010101"
    assert by["NY COUNTY PUBLIC ADMINISTRATOR'S OFFICE"] == "170010941"
    assert by["RICHMOND COUNTY PUBLIC ADMINISTRATOR"] == "170010945"
    assert by["DEPARTMENT OF INFORMATION TECHNOLOGY AND TELECOMMUNICATIONS"] == "170010858"


def test_the_index_resolves_through_the_seed_and_the_registers_board_names_and_counts_misses():
    main = open(os.path.join(API, "main.py"), encoding="utf-8").read()
    body = main[main.index("async def _eepc_audit_index("):main.index("async def _org_eepc_audits(")]
    assert "\"Report Type\" = \\'Audit Report\\'" in body and "(_EEPC_ORG,)" in body
    assert "name LIKE '% Community Board # %'" in body
    assert "oid = boards.get(value) if kind == 'cb' else seed.get(value) if kind == 'name' else None" in body
    assert "unresolved += 1" in body, "a document that does not resolve is counted, never dropped silently"
    tab = main[main.index("async def organization_workforce("):]
    assert "'eepc_audits': await _org_eepc_audits(id)," in tab[:tab.index("\n\n\n")]


def test_the_tab_says_the_match_is_databooks_and_links_the_documents():
    view = open(os.path.join(ROOT, "app", "resources", "views", "org_workforce.blade.php"), encoding="utf-8").read()
    sec = view[view.index('id="eepc-audits"'):view.index('id="demographics"')]
    assert 'tier="derived" label="Matched by Databook"' in sec
    assert "'section' => 'publications'" in sec and "The listing ends in March 2020." in sec


def test_a_document_step_reads_the_specific_word_first():
    assert ea.step("April 9, 2007 NYCPA Response to Preliminary") == "Agency response"
    assert ea.step("March 1, 2007 NYCPA Preliminary Determination") == "Preliminary determination"
    assert ea.step("May 22, 2014 BERS Compliance Certificate") == "Compliance certificate"
    assert ea.step("EEPC Audit Rev ...", "Preliminary Determination, Final, Resolution, Response") == "Audit file"
