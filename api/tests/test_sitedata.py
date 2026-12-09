"""A project site's assistant reads live City data with its pages (modules/sitedata,
owner 2026-10-28): Civil Service Reform gets the exam schedule, so "When is the next
police officer exam?" is answered from the schedule instead of "the site does not say"."""
import asyncio
import datetime
import importlib.util
import os
import sys

_API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(_API, "modules", f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


es = _load("examschedule")
sd = _load("sitedata")
assert sd.examschedule is es

TODAY = datetime.date(2026, 10, 28)


def row(num, title, start, end, code="70210", kind="OC", asof="10/20/2026"):
    return {"title_code": code, "exam_title": title, "exam_number": num, "application_period_start": start,
            "application_period_end_date": end, "open_competitive_promotion": kind, "data_current_as_of": asof}


ROWS = [row("7315", "Police Officer", "11/02/2026", "11/16/2026"),
        row("6011", "Clerical Associate", "10/07/2026", "10/30/2026", code="10251"),
        row("5001", "Long Closed", "01/02/2026", "01/20/2026", code="")]


def test_the_exam_part_names_the_next_police_exam_with_its_dates_and_title_page():
    p = sd.exam_part(es.windows(ROWS), es.latest_as_of(ROWS), TODAY)
    t = p["text"]
    assert "Exam 7315: Police Officer (oc); applications November 2, 2026 to November 16, 2026; title page https://databook.nyc/t/70210" in t
    # Open today, under its own heading; a closed window is left out.
    head, ahead = t.split("Opening next", 1)
    assert "Clerical Associate" in head and "Police Officer" in ahead
    assert "Long Closed" not in t
    assert "as of October 20, 2026" in t and "Today is October 28, 2026" in t
    assert p["source"] == {"kind": "city", "title": "Civil service exam schedule (open and opening next)",
                           "link": "https://databook.nyc/jobs-exams", "version": None, "mark": None}


def test_only_named_sites_read_live_data_and_an_empty_schedule_adds_nothing():
    async def fetch(sql):
        assert sql == es.SQL
        return ROWS
    assert asyncio.run(sd.parts("digital-services", fetch, TODAY)) == []
    assert len(asyncio.run(sd.parts("civil-service-reform", fetch, TODAY))) == 1

    async def none(sql):
        return [ROWS[2]]
    assert asyncio.run(sd.parts("civil-service-reform", none, TODAY)) == []


def test_public_parts_adds_the_live_data_and_a_failed_read_never_breaks_the_site():
    src = open(os.path.join(_API, "routers", "site_connector.py"), encoding="utf-8").read()
    body = src.split("async def public_parts(", 1)[1].split("\n\n\n", 1)[0]
    assert "await _live_data(project)" in body
    # Before the size cap, so the cap still holds with the data in.
    assert body.index("_live_data") < body.index("size > PUBLIC_SITE_CHARS")
    live = src.split("async def _live_data(", 1)[1].split("\n\n\n", 1)[0]
    assert "except Exception" in live and "return []" in live and "logger.error" in live
