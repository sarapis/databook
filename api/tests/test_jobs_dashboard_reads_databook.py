"""/jobs-dashboard reads Databook's copy of NYC Jobs, never Socrata live.

Until 2026-10-19 an empty or failed /get/jobs/all answer fell back to NYC Open Data
kpav-sd4t in the browser, around Databook's copy and its provenance, and a failed
call read the same as "no postings". The exam pages stopped reading Socrata live the
same day (test_exam_schedule.py).
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_no_page_reads_nyc_jobs_from_socrata():
    views = os.path.join(ROOT, "app", "resources", "views")
    hits = []
    for base, _, files in os.walk(views):
        for fn in files:
            if fn.endswith(".blade.php") and "kpav-sd4t.json" in open(os.path.join(base, fn), encoding="utf-8").read():
                hits.append(fn)
    assert not hits, f"pages reading NYC Jobs live from Socrata: {hits}"


def test_a_failed_call_and_no_postings_say_different_things():
    src = open(os.path.join(ROOT, "app", "resources", "views", "titles_overview.blade.php"), encoding="utf-8").read()
    block = src[src.index("fapireq({{ Js::from($jobsUrl) }}"):]
    block = block[:block.index("\n\t});") + 5]
    assert "resp.error || resp.unexpected" in block and "could not be loaded" in block
    assert "No job postings in Databook" in block
