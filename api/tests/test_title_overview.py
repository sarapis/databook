"""The title page's Overview tab and the compare page (docs/TITLE-EXPLORER-PLAN.md steps 3
and 7): they print the rollups' figures (/get/titles/{id}/profile, build_title_rollups),
never compute their own, and say so when the call fails.

Rendered on 2026-10-21 against prod's api: /t/10251/overview showed 2,763 people
(Civil List 2025, 54 agencies), 2,249 positions (48 agencies), 108 provisionals, 30
open postings, 3 lists, 673 days; /titles/compare?codes=10251,10252,56058 showed 56
agencies using more than one of the three.
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


DS = _read("app/app/Custom/TitlesDatasets.php")
CTRL = _read("app/app/Http/Controllers/Titles.php")
WEB = _read("app/routes/web.php")
OV = _read("app/resources/views/titleoverview.blade.php")
CMP = _read("app/resources/views/titles_compare.blade.php")


def test_the_overview_is_the_first_tab_and_where_a_title_link_lands():
    menu = DS[DS.index("public $menu = ["):]
    assert re.match(r"public \$menu = \[\s*'overview',", menu), "Overview is not the first tab"
    assert "'overview' => 'Overview'" in DS
    for name in ("titleLong", "title"):
        i = WEB.index(f"->name('{name}');")
        assert "'section' => 'overview'" in WEB[WEB.rfind("Route::get", 0, i):i], f"/t/{{id}} ({name}) lands elsewhere"


def test_the_specification_tab_is_called_that_and_keeps_its_address():
    """Owner, 2026-10-26: the tab that shows DCAS's title specification says so ("About" did not).
    Its slug stays `description`, so the Overview's and Civil Service Reform's links still land."""
    assert "'description' => 'Specification'," in DS and "'About'" not in DS
    assert "'section' => 'description'" in _read("app/resources/views/titleoverview.blade.php")


def test_the_page_reads_the_profile_once_for_the_overview_and_every_tabs_count():
    """2026-10-26 (the title page redesign): every tab shows its count from the rollup
    (App\\Custom\\TitleTabCounts), so the profile is read once per page, not only on the
    Overview; never after a failed titles call, whose page is a 404."""
    assert "'overview' => 'titleoverview'" in CTRL
    assert "DatabookAPI::reqOCE('/get/titles/' . rawurlencode((string)$id) . '/profile', 5)" in CTRL
    assert "$profile = $titles === false ? false" in CTRL and "'profile' => $profile," in CTRL
    # A failed call (false) is said, never rendered as an empty title.
    assert "@if ($p === false)" in OV and "could not be loaded" in OV
    for key in ("people", "positions", "provisionals", "open_postings", "lists", "ttl_median_days",
                "cl_year", "ps_publication", "prov_date", "jobs_as_of"):
        assert f"$s['{key}']" in OV, f"the Overview no longer prints {key} from the payload"
    assert '<x-db.provenance-mark tier="derived">' in OV and "Time to hire" in OV, \
        "time to list is Databook's calculation: mark it and say how"


def test_the_overview_adds_no_name_level_data():
    for view in (OV, CMP):
        assert "EMPLOYEE NAME" not in view and "civillist" not in view.lower()


def test_compare_validates_pads_and_caps_its_codes():
    fn = CTRL[CTRL.index("public function compare()"):CTRL.index("public function section(")]
    assert "preg_match('/^[0-9A-Z]{1,5}$/', $c)" in fn, "an unvalidated code reaches the api's path"
    assert "str_pad($c, 5, '0', STR_PAD_LEFT)" in fn
    assert "array_slice(array_keys($codes), 0, 4)" in fn, "more than four titles side by side"
    assert "DatabookAPI::reqOCEMany(" in fn and '"/get/titles/{$c}/profile"' in fn
    assert "Route::get('/titles/compare', [Titles::class, 'compare'])->name('titlesCompare');" in WEB


def test_compare_names_the_period_of_each_figure_from_the_payload():
    for key in ("cl_year", "ps_publication", "prov_date", "jobs_as_of"):
        assert f"$first['{key}']" in CMP
    assert "@if ($titles[$c]['profile'] === false)" in CMP
