"""The Digital Services tab on an agency profile renders each section's OWN band.

⚠⚠ One computation per band. `agencyBands` must call each builder the Overview
and its page call, once, and compute nothing itself; the org controller must get
its bands only through it, from payloads asked for with `org=`.
"""

import os
import re

import importlib.util as _ilu  # noqa: E402
_ab_spec = _ilu.spec_from_file_location(  # tests/ is a package: load the helper by path
    'agencybands', __import__('os').path.join(__import__('os').path.dirname(__import__('os').path.abspath(__file__)), 'agencybands.py'))
_ab = _ilu.module_from_spec(_ab_spec); _ab_spec.loader.exec_module(_ab)
agency_bands_body = _ab.agency_bands_body

ROOT = os.path.join(os.path.dirname(__file__), '..', '..')
CTRL = open(os.path.join(ROOT, 'app/app/Http/Controllers/ProcurementController.php')).read()
ORG = open(os.path.join(ROOT, 'app/app/Http/Controllers/Organizations.php')).read()

BUILDERS = ('_vendorsBookBlocks', '_contractsBookSlices', '_productsBookBlocks',
            '_dataBookBlocks', '_agreementsBookBlocks')


def test_agency_bands_calls_each_builder_once_and_computes_nothing():
    body = agency_bands_body(CTRL)
    for b in BUILDERS:
        assert body.count(f'self::{b}(') == 1, f'agencyBands calls {b} {body.count(f"self::{b}(")} times'
    # no arithmetic or aggregation of its own
    assert not re.search(r'array_sum|array_reduce|\+=|foreach', body), 'agencyBands computes a figure'


def test_the_builders_stay_private():
    for b in BUILDERS:
        assert f'private static function {b}(' in CTRL, f'{b} was made public: callers must go through agencyBands'


def test_the_org_tab_gets_its_bands_only_through_agency_bands_from_org_scoped_payloads():
    i = ORG.index('protected function orgDigitalServices(')
    fn = ORG[i:ORG.index('\n\t}\n', i)]
    assert 'ProcurementController::agencyBands(' in fn
    for b in BUILDERS:
        assert b not in fn, f'the org tab calls {b} directly'
    for ep in ('/oce/licenses?org=', '/oce/licenses/data?org=', '/oce/digital-reform/masters?org='):
        assert ep in fn, f'the tab asks {ep.split("?")[0]} for the city, not the agency'
    assert 'digitalReformViewData(request(), (int) $id)' in fn


def test_the_city_query_string_is_unchanged_when_no_org_is_given():
    # the city's /all cache key must be byte-identical to before the tab existed
    assert "] + ($org ? ['org' => $org] : []));" in CTRL


OCE = open(os.path.join(ROOT, 'api/routers/oce.py')).read()
VIEW = open(os.path.join(ROOT, 'app/resources/views/org_digital_services.blade.php')).read()


def test_every_row_is_only_for_an_agency_slice_and_only_as_zero():
    # the city clamp stays at 100; `0` lifts it only with an org, so a crawler
    # cannot mint a cache entry per limit value
    assert "vendor_limit = 5000 if (org and vendor_limit == 0) else min(max(1, vendor_limit), 100)" in OCE
    assert "contract_limit = 5000 if (org and contract_limit == 0) else min(max(1, contract_limit), 100)" in OCE
    # resolved BEFORE the cache key is built
    i = OCE.index('contract_limit = 5000 if (org')
    assert i < OCE.index('cache_key = (', i)


def test_the_tab_links_families_by_their_served_slug_never_a_derived_one():
    # Str::slug("SANS/GIAC") is "sansgiac", which is not the family's slug: a 404
    assert 'Str::slug($f[' not in VIEW
    assert "collect($allFamilies)->pluck('slug', 'key')" in VIEW


PARTIALS = os.path.join(ROOT, 'app/resources/views/procurement/partials')


def test_an_agency_slice_draws_no_chart_bucketed_by_agency():
    """One agency is one slice: the agency pie and the data-by-agency chart are
    gated off on the tab (and stay on the city pages)."""
    cb = open(os.path.join(PARTIALS, 'contracts-book.blade.php')).read()
    db = open(os.path.join(PARTIALS, 'data-book.blade.php')).read()
    i = cb.index("@if(!empty($agencySlice))")
    assert i < cb.index('id="ovExpiringYearChart"') < cb.index('@else', i) < cb.index('id="ovAgencyChart"')
    assert db.index("@if(empty($agencySlice))") < db.index('id="ovDataAgencyChart"')
    for inc in ("contracts-book', ['agencySlice' => true", "data-book', ['agencySlice' => true"):
        assert inc in VIEW, f'the tab no longer marks {inc.split("'")[0]} as an agency slice'


def test_the_expiry_bar_reads_the_queues_own_figures():
    js = open(os.path.join(PARTIALS, 'contracts-book-js.blade.php')).read()
    assert "@json($charts['expiring'] ?? null)" in js


def test_the_tab_merges_data_into_products_without_the_ranked_lists():
    view = open(os.path.join(ROOT, 'app/resources/views/org_digital_services.blade.php')).read()
    db = open(os.path.join(PARTIALS, 'data-book.blade.php')).read()
    # one row: both books bare, Products with its kind pie instead of the families list
    assert "products-book', ['prodMiddle' => 'kind', 'bookBare' => true" in view
    assert "data-book', ['agencySlice' => true, 'bookBare' => true" in view
    assert "products-book-js', ['prodMiddle' => 'kind']" in view, 'the kind pie would not draw'
    # the data band's ranked list is gated off in a slice (its table lists every family)
    assert db.index("@if(empty($agencySlice))") < db.index('Largest data products')
    # the queue is a subsection of Contracts, not a band of its own
    i = view.index('id="s-contracts"')
    assert i < view.index('id="s-queue"') < view.index('id="s-products"')
    assert '<section class="ds-band" id="s-queue">' not in view and 'id="s-data"' not in view


def test_the_start_year_chart_is_shorter_only_on_the_tab():
    cb = open(os.path.join(PARTIALS, 'contracts-book.blade.php')).read()
    assert "height: {{ empty($agencySlice) ? 340 : 220 }}px;\"><canvas id=\"digitalStartYearChart\">" in cb


# ── the design pass (2026-09-24) ─────────────────────────────────────────────

VIEWS = os.path.join(ROOT, 'app/resources/views')


def _v(rel):
    return open(os.path.join(VIEWS, rel)).read()


def test_the_year_card_has_one_owner_and_both_placements_use_it():
    card = _v('procurement/partials/agreements-year-card.blade.php')
    book = _v('procurement/partials/agreements-book.blade.php')
    assert card.count('id="ovAgrYearChart"') == 1
    assert 'id="ovAgrYearChart"' not in book, 'the year chart markup was copied back into the book'
    assert book.count("@include('procurement.partials.agreements-year-card'") == 2
    # an @include renders in its own scope: the card gets the band's payload explicitly
    assert book.count("['ab' => $ab, 'fmtM' => $fmtM") == 2


def test_on_the_tab_no_card_repeats_a_table():
    agr = _v('procurement/partials/agreements-book.blade.php')
    ven = _v('procurement/partials/vendors-book.blade.php')
    assert agr.index('@if(empty($agencySlice))') < agr.index('Running out soonest')
    assert ven.index('@if(empty($agencySlice))') < ven.index('Largest by committed value')
    view = _v('org_digital_services.blade.php')
    assert "agreements-book', ['agencySlice' => true])" in view
    assert "vendors-book', ['agencySlice' => true, 'bookBare' => true" in view


def test_the_city_pages_never_set_the_agency_flag():
    for rel in ('procurement/digital-reform.blade.php', 'procurement/digital-reform-agreements.blade.php',
                'procurement/digital-reform-vendors.blade.php', 'procurement/digital-reform-licenses.blade.php',
                'procurement/digital-reform-data.blade.php', 'procurement/digital-reform-expiring.blade.php'):
        if os.path.exists(os.path.join(VIEWS, rel)):
            assert 'agencySlice' not in _v(rel), f'{rel} renders a band in agency mode'


def test_every_item_table_on_the_tab_pages_by_five():
    view = _v('org_digital_services.blade.php')
    for tid in ('ds-t-contracts', 'ds-t-families', 'ds-t-data', 'ds-t-agreements', 'ds-t-vendors', 'ds-t-software'):
        assert f'id="{tid}" data-db-page="5"' in view, tid
    assert view.count('db-dt" data-db-page="5"') == 2, 'the web hosts and allowed-or-mentioned tables'


def test_a_table_that_does_not_ask_keeps_the_house_page_and_threshold():
    js = open(os.path.join(ROOT, 'app/public/js/db-tables.js')).read()
    assert "var len = asked || window.DB_TABLE_PAGE;" in js
    assert "var paged = rows > (asked || 10);" in js


def test_the_section_nav_points_at_every_section_and_sticks_under_the_chrome():
    view = _v('org_digital_services.blade.php')
    for anchor in ('#s-contracts', '#s-products', '#s-agreements', '#s-vendors', '#web-estate'):
        assert f'href="{anchor}"' in view
        assert f'id="{anchor[1:]}"' in view, f'{anchor} points at nothing'
    assert 'top: calc(var(--db-header-h) + var(--db-submenu-h))' in view


def test_band_list_tables_scroll_on_a_phone_instead_of_clipping():
    for rel, n in (('procurement/partials/agreements-book.blade.php', 2), ('procurement/partials/vendors-book.blade.php', 1)):
        s = _v(rel)
        assert s.count('<div class="ds-scroll-x"><table class="db-table">') == n, rel
    assert '.ds-scroll-x { overflow-x: auto;' in _v('procurement/partials/ds-styles.blade.php')


# ── the Agencies index and agency links (2026-09-24) ────────────────────────

def _fn(src, start):
    i = src.index(start)
    j = src.find('\n@router.', i)
    k = src.find('\nasync def ', i + 10)
    ends = [x for x in (j, k) if x > 0]
    return src[i:min(ends) if ends else len(src)]


def test_an_index_row_reads_the_fields_its_tab_shows():
    """⚠⚠ A row and the tab it links to cannot disagree: each figure is the same
    payload field the tab's summary tiles render, from the org's own slice."""
    build = _fn(OCE, 'async def _build_agency_index(')
    assert 'await get_digital_reform_all(org=oid)' in build and 'await _licenses(org=oid)' in build
    # ⚠ Committed keys, never `total`/`active_total`: those sum master CEILINGS
    # into committed money (#294), so the row and the tile both moved together.
    for field in ('st.get("count")', 'st.get("committed_total")', 'st.get("active_count")',
                  'st.get("committed_active_total")', 'st.get("ceiling_total")',
                  'qs.get("count")', 'qs.get("committed_value")', '.get("vendors") or {}).get("total")',
                  '.get("families") or []',
                  # Audit H7: the counts printed beside committed money, same set.
                  'st.get("committed_active_count")', 'qs.get("committed_count")'):
        assert field in build, f'the index no longer reads {field}'
    tab = open(os.path.join(ROOT, 'app/resources/views/org_digital_services.blade.php')).read()
    for tile in ("$stats['committed_active_total']", "$stats['committed_active_count']",
                 "$expiring['summary']['count']", "CommittedCount::split($expiring['summary']",
                 '$vendTotal', '$familyCount'):
        assert tile in tab, f'the tab no longer shows {tile}'
    org = open(os.path.join(ROOT, 'app/app/Http/Controllers/Organizations.php')).read()
    assert "'familyCount' => is_array($lic) ? count($lic['families'] ?? []) : 0" in org


def test_the_index_builds_off_the_request_path_and_never_caches_pending():
    ep = _fn(OCE, 'async def get_digital_reform_agencies(')
    assert 'asyncio.create_task(_build_agency_index(key))' in ep
    assert 'asyncio.wait_for(asyncio.shield(' in ep and '"pending": True' in ep
    assert '_dr_cache_set' not in ep, 'the endpoint caches; only a finished build may'
    assert '_dr_cache_set(key, result)' in _fn(OCE, 'async def _build_agency_index(')
    # sequential: ~43 cold slices in parallel would pin the api at 100% CPU
    assert 'asyncio.gather' not in _fn(OCE, 'async def _build_agency_index(')


def test_no_digital_services_page_links_an_agency_around_the_helper():
    """Every agency name in the section links through DigitalServicesScope
    (tab when in scope, else the old target)."""
    import glob
    offenders = []
    for p in glob.glob(os.path.join(VIEWS, 'procurement', 'digital-reform*.blade.php')) + \
             [os.path.join(PARTIALS, 'contracts-book.blade.php'), os.path.join(PARTIALS, 'data-book.blade.php')]:
        s = open(p).read()
        for m in re.finditer(r"route\('(orgProfile|agency\.procurement)'", s):
            line = s[s.rfind('\n', 0, m.start()) + 1:s.find('\n', m.start())]
            if 'DigitalServicesScope::' not in line:
                offenders.append(f"{os.path.basename(p)}: {line.strip()[:90]}")
    assert offenders == [], offenders


def test_the_index_is_in_the_section_nav_before_vendors():
    nav = open(os.path.join(ROOT, 'app/app/Custom/SiteNav.php'), encoding='utf-8').read()  # the header's nav config lives in App\Custom\SiteNav since C1 (sub/menubar reads it)
    assert nav.index("route('research.digital-reform.agencies')") < nav.index("route('research.digital-reform.vendors')")
