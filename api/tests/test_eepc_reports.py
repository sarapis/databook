"""The EEPC's audits from its own index, read by pdf-ocr, on the agency Workforce tab
(modules/eepcreports, build_eepc_reports.py, read_pdf_text.py eepc; owner 2026-10-29)."""
import csv
import datetime as dt
import importlib.util
import os
import re

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(API)
_spec = importlib.util.spec_from_file_location("eepcreports", os.path.join(API, "modules", "eepcreports.py"))
er = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(er)


def _read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


INDEX = [
    {"agencyName": "Administration for Children's Services", "agencyCode": "67", "reportType": "Audit Report",
     "reportYear": "2015", "reportName": "Audit/Compliance Monitoring ending July 30, 2015",
     "reportDownloadLink": "https://www.nyc.gov/assets/eepc/downloads/pdf/067_ACS_2015.pdf"},
    {"agencyName": "Department of Transportation", "agencyCode": "841", "reportType": "Audit Report", "reportYear": "2019",
     "reportName": "Audit Rev, Eval and Monitoring of Dept. of Transportation's Employment Prac. & Proc. from 1.1.2014 to 12.31.2017",
     "reportDownloadLink": "https://a860-gpp.nyc.gov/concern/nyc_government_publications/7w62f964k?locale=en"},
    {"agencyName": "Staten Island Community Board # 1", "agencyCode": "491", "reportType": "Audit Report", "reportYear": "2013",
     "reportName": "Audit/Compliance Monitoring ending May 9, 2013", "reportDownloadLink": "https://www.nyc.gov/assets/eepc/downloads/pdf/491_493_SICB_2013.pdf"},
    {"agencyName": "Staten Island Community Board # 3", "agencyCode": "493", "reportType": "Audit Report", "reportYear": "2013",
     "reportName": "Audit/Compliance Monitoring ending May 9, 2013", "reportDownloadLink": "https://www.nyc.gov/assets/eepc/downloads/pdf/491_493_SICB_2013.pdf"},
    {"agencyName": "Staten Island Community Board # 3", "agencyCode": "493", "reportType": "Audit Report", "reportYear": "2013",
     "reportName": "Audit/Compliance Monitoring ending May 9, 2013", "reportDownloadLink": "https://www.nyc.gov/assets/eepc/downloads/pdf/491_493_SICB_2013.pdf"},
    {"agencyName": "Office of the Mayor", "agencyCode": "2", "reportType": "Annual Report", "reportYear": "2024",
     "reportName": "Annual Report 2024", "reportDownloadLink": "https://www.nyc.gov/assets/eepc/downloads/pdf/AR2024.pdf"},
    {"agencyName": "", "agencyCode": "", "reportType": "Audit Report", "reportYear": "", "reportName": "", "reportDownloadLink": ""},
]


def test_one_row_per_agency_and_link_and_a_shared_pdf_is_listed_for_each_board():
    rows = er.parse(INDEX)
    assert len(rows) == 5, "the repeated (board 3, link) is one row; the empty entry is dropped"
    shared = [r for r in rows if r["link"].endswith("491_493_SICB_2013.pdf")]
    assert {r["agency_code"] for r in shared} == {"491", "493"}
    assert len({r["report_key"] for r in rows}) == 5


def test_each_report_is_typed_hosted_and_dated_as_its_name_says():
    by = {r["agency_code"]: r for r in er.parse(INDEX)}
    assert (by["67"]["report_type"], by["67"]["subject"], by["67"]["host"]) == ("audit", "eeo", "nyc.gov")
    assert by["67"]["period_start"] is None, '"Monitoring ending <date>" is when monitoring ended, never a period'
    assert by["841"]["host"] == "publications-portal"
    assert (by["841"]["period_start"], by["841"]["period_end"]) == (dt.date(2014, 1, 1), dt.date(2017, 12, 31))
    assert (by["2"]["report_type"], by["2"]["subject"]) == ("annual", None)
    assert er.subject("2020 Sexual Harassment Prevention and Response Practices", "audit") == "sexual-harassment"
    assert er.period("Practices January 1, 2016 to December 31, 2017.") == (dt.date(2016, 1, 1), dt.date(2017, 12, 31))


def test_codes_are_personnel_codes_without_leading_zeros():
    assert er.code("067") == er.code("67") == "67"
    assert er.code("0") == "0" and er.code("") == ""


def test_the_register_name_comes_before_the_civil_list_code():
    # 2026-10-29: the Civil List puts code 343 (Manhattan CB 3) on Bronx CB 3's id.
    rows = [{"agency_code": "343", "agency_name": "Manhattan Community Board # 3"},
            {"agency_code": "67", "agency_name": "Admin. for Children Svcs"},
            {"agency_code": "907", "agency_name": "New York City Housing Development Corporation"},
            {"agency_code": "999", "agency_name": "Nobody"}]
    counts = er.resolve(rows, by_code={"343": "BRONX-CB3", "67": "ACS"},
                        by_name={"manhattan community board # 3": "MANHATTAN-CB3"}, hand={"907": "HDC"})
    assert [r["org_id"] for r in rows] == ["MANHATTAN-CB3", "ACS", "HDC", None]
    assert [r["resolved_by"] for r in rows] == ["register-name", "civil-list-code", "hand-list", None]
    assert counts == {"register-name": 1, "civil-list-code": 1, "hand-list": 1, "unresolved": 1}


def test_the_hand_list_names_register_orgs_and_says_why():
    rows = list(csv.DictReader(open(os.path.join(API, "seed", "eepc_agency_codes.csv"), encoding="utf-8")))
    assert rows and all(re.fullmatch(r"170\d{6,7}", r["org_id"]) and r["why"].strip() for r in rows)
    assert len({r["agency_code"] for r in rows}) == len(rows)


def test_a_link_compares_with_symbiosis_labs_source_url():
    assert er.source_key("http://www1.nyc.gov/assets/eepc/downloads/pdf/468-%20HOSTOS_2003.pdf") == \
        er.source_key("https://www.nyc.gov/assets/eepc/downloads/pdf/468- HOSTOS_2003.pdf")


def test_the_summary_lists_audits_newest_first_and_counts_what_has_text():
    s = er.summary([{"report_type": "audit", "report_year": 2009, "name": "a", "has_text": True, "status": "ok"},
                    {"report_type": "annual", "report_year": 2024, "name": "b"},
                    {"report_type": "audit", "report_year": 2020, "name": "c", "has_text": False, "status": "portal"}])
    assert [a["name"] for a in s["audits"]] == ["c", "a"]
    assert (s["count"], s["first_year"], s["with_text"], s["on_portal"]) == (2, 2009, 1, 1)


def test_the_loader_writes_nothing_on_a_dry_run_and_fails_loudly():
    src = _read("api", "build_eepc_reports.py")
    body = src[src.index("async def build("):src.index("async def main(")]
    assert body.index("if apply:\n        await conn.execute(eepcreports.DDL)") > body.index("stats[\"with_pdf\"]"), \
        "CLAUDE.md: no DDL before the --apply check"
    assert 'archive=apply' in body, "a dry run archives nothing"
    assert '"the EEPC index parsed to no report"' in body and '"no report has its PDF"' in body
    assert "headers={\"User-Agent\": eepcreports.UA}" in src and "await log.record(conn, \"eepc_report\"" in body
    assert 'r["host"] != "nyc.gov"' in body, "the Publications Portal answers 403 to scripts: never fetched"


def test_the_pdf_ocr_job_reads_the_reports_with_an_org_and_a_pdf():
    src = _read("api", "read_pdf_text.py")
    assert re.search(r'choices=\[[^]]*"eepc"', src)
    sql = src[src.index("EEPC_SQL"):src.index("def _read(")]
    assert "status = 'ok'" in sql and "org_id IS NOT NULL" in sql


def test_the_text_endpoint_serves_only_the_eepcs_own_reports():
    main = _read("api", "main.py")
    fn = main[main.index("async def get_eepc_report_text("):]
    fn = fn[:fn.index("\n@app.")]
    assert 're.fullmatch(r"[0-9a-f]{64}", sha256' in fn
    assert "EXISTS (SELECT 1 FROM eepc_report e WHERE e.sha256 = t.sha256 AND e.status = 'ok')" in fn
    assert "'tier': 'derived'" in fn


def test_the_workforce_payload_carries_the_reports_and_degrades():
    main = _read("api", "main.py")
    fn = main[main.index("async def _org_eepc_reports("):main.index("async def _org_eepc_audits(")]
    assert "UndefinedTableError" in fn and "return None" in fn
    assert "WHERE r.org_id = $1" in main[main.index("_EEPC_REPORTS_SQL"):]


def test_the_tab_marks_the_match_and_the_machine_read_text_and_escapes_it():
    view = _read("app", "resources", "views", "org_workforce.blade.php")
    sec = view[view.index('id="eepc-audits"'):view.index('id="demographics"')]
    assert "The audit’s own words" in sec and "Read by machine from the PDF" in sec
    assert sec.count('tier="derived"') >= 3, "the match, the text, and the filing history's match"
    assert "Government Publications Portal, which Databook can’t read yet" in sec
    js = view[view.index("TEXT_API"):]
    assert "esc(para" in js and "res.ok ? res.json() : null" in js, "the text is escaped, a failed fetch says so"
    ctrl = _read("app", "app", "Http", "Controllers", "Organizations.php")
    assert "'eepcTextUrl' => DatabookAPI::url('/get/eepc/report-text/')" in ctrl


def test_every_row_carries_every_column_the_write_names():
    src = _read("api", "build_eepc_reports.py")
    write = src[src.index("INSERT INTO eepc_report ("):]
    cols = re.findall(r"\w+", write[write.index("(") + 1:write.index(")")])
    for r in er.parse(INDEX):
        missing = [c for c in cols if c not in r and c != "last_seen"]
        assert not missing, (r["host"], missing)
