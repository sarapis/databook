"""List certifications and terminated lists as aggregates (build_list_outcomes,
docs/TITLE-EXPLORER-PLAN.md step 10).

Known answer, dry run on prod 2026-10-21: list_certification 38,846 rows over 27,149
certifications, list_terminated 2,145 rows; their `names` sum to 6,787,744 and
714,948, exactly each dataset's row count at source; orgs resolved for 36,642 and
1,238 rows.
"""
import importlib.util
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")
sys.path.insert(0, API)
_spec = importlib.util.spec_from_file_location("build_list_outcomes", os.path.join(API, "build_list_outcomes.py"))
b = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(b)
_es = importlib.util.spec_from_file_location("examschedule_real", os.path.join(API, "modules", "examschedule.py"))
b.examschedule = importlib.util.module_from_spec(_es)
_es.loader.exec_module(b.examschedule)


def test_no_candidate_name_is_ever_fetched():
    """The datasets are one row per NAMED candidate; Databook stores only counts."""
    for table, (_dataset, q) in b.QUERIES.items():
        sel = q["$select"].lower()
        # The one aggregate of a list number allowed (2026-10-27): max(list_no), how far a
        # certification reached. Never list_no itself, nor a group by it. The ranks are public
        # already, beside each name, in the active lists the Candidates tab publishes.
        sel_ = sel.replace("max(list_no) as reached", "")
        idents = set(re.findall(r"[a-z_]+", sel_)) | set(q["$group"].lower().split(","))
        for col in ("first_name", "last_name", "mi", "list_no", "adj_fa", "salary"):
            assert col not in idents, f"{table} fetches {col}"
        assert "count(*) as names" in sel and q["$group"], f"{table} is not a summary"


def test_rows_are_shaped_with_padded_keys_and_typed_values():
    c = b.certification_rows([{"cert_issue_no": "92389", "exam_no": "300", "list_title_code": "4905",
                               "list_agency_code": "072", "requested": "2026-10-20T00:00:00.000",
                               "certified": "2026-10-21T00:00:00.000", "expires": None, "no_certified": "679",
                               "no_requested": "50", "no_vacancies": "1", "provisional_replacement": "Y",
                               "names": "679"}])[0]
    assert (c["exam_key"], c["title_code"], c["agency_code"]) == ("0300", "04905", "72")
    assert c["provisional_replacement"] is True and c["no_certified"] == 679 and c["expires"] is None
    t = b.terminated_rows([{"exam_no": "06003", "list_title_code": "10062", "list_agency_code": "000",
                            "established_date": "2019-01-02T00:00:00.000", "termination_date": "2023-01-02T00:00:00.000",
                            "names": "12"}])[0]
    assert t["agency_code"] == "0" and t["established"].year == 2019 and t["names"] == 12


def test_a_summary_at_the_page_limit_is_refused(monkeypatch):
    class R:
        def __init__(self, body):
            self.body = body

        def read(self):
            return self.body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    import json
    monkeypatch.setattr(b.urllib.request, "urlopen", lambda req, timeout: R(json.dumps([{}] * b.LIMIT).encode()))
    monkeypatch.setattr(b.provenance, "digest", lambda body, url: {"url": url, "sha256": "x"})
    with pytest.raises(RuntimeError, match="cut at the page limit"):
        b.fetch("list_terminated")


def test_the_url_is_encoded_and_names_its_dataset():
    u = b.url_for("list_certification")
    assert u.startswith("https://data.cityofnewyork.us/resource/a9md-ynri.json?") and " " not in u
    assert "%24limit=50000" in u or "$limit=50000" in u


def test_one_transaction_a_dry_run_rolls_back_and_every_fetch_is_recorded_on_apply():
    src = open(os.path.join(API, "build_list_outcomes.py"), encoding="utf-8").read()
    fn = src[src.index("async def build("):src.index("async def main(")]
    assert "async with conn.transaction():" in fn
    assert fn.index("if not apply:") < fn.index("RENAME TO"), "a dry run reaches the swap"
    assert "refusing swap" in fn and "built 0 rows" in fn
    after = fn[fn.index("except _Rollback"):]
    assert "rawarchive.archive_async(" in after and "provenance.record(" in after
    assert after.index("if not apply:") < after.index("provenance.record("), "a dry run records a fetch"
