"""The Civil Service Reform Titles page's coverage curve (modules/titlecoverage): how few
titles hold how much of the salaried workforce (an agency user's suggestion, 2026-11-14)."""
import importlib.util
import os

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("_titlecoverage", os.path.join(API, "modules", "titlecoverage.py"))
tc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tc)


def test_the_thresholds_are_the_fewest_largest_titles_that_reach_each_share():
    rows = [{"salaried": n, "in_titles_dataset": True} for n in (50, 25, 15, 10)] + \
           [{"salaried": 100, "in_titles_dataset": False}, {"salaried": 0, "in_titles_dataset": True},
            {"salaried": None, "in_titles_dataset": True}]
    c = tc.coverage(rows)
    assert (c["listed"]["titles"], c["listed"]["staff"]) == (4, 100)       # titles without salaried staff don't count
    assert c["listed"]["thresholds"] == {"25": 1, "50": 1, "75": 2, "90": 3}
    assert (c["all"]["titles"], c["all"]["staff"]) == (5, 200)             # the codes outside the list join "all" only
    assert c["all"]["thresholds"] == {"25": 1, "50": 1, "75": 2, "90": 4}


def test_the_curve_rises_to_all_of_them_and_keeps_every_threshold_point():
    rows = [{"salaried": 1000 // (i + 1), "in_titles_dataset": True} for i in range(800)]
    b = tc.coverage(rows)["listed"]
    xs = [p[0] for p in b["curve"]]
    assert xs == sorted(xs) and xs[0] == 1 and xs[-1] == b["titles"] and b["curve"][-1][1] == 100.0
    assert all(b["thresholds"][s] in xs for s in b["thresholds"])
    assert len(xs) < 120, "the curve should stay light on the page"


def test_no_salaried_staff_is_an_empty_curve_not_an_error():
    assert tc.coverage([]) == {"listed": {"titles": 0, "staff": 0, "thresholds": {}, "curve": []},
                               "all": {"titles": 0, "staff": 0, "thresholds": {}, "curve": []}}


def test_the_dashboard_generator_publishes_it_from_the_rollup():
    src = open(os.path.join(API, "generate_dashboard.py"), encoding="utf-8").read()
    assert 'a["coverage"] = titlecoverage.coverage(summ)' in src
    assert "salaried, in_titles_dataset" in src
