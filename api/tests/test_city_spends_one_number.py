"""ONE comparable "City spends" number per product (owner, 2026-09-30).

The last FULL fiscal year, both routes (own contracts plus orders under master
agreements), shown identically on the product profile and in the Products families
table, which is ranked by it. All-years Paid is not comparable: own-contract
payments come from every lake year, master-agreement orders are traced only since
FY2016. Measured on prod 2026-09-30: Microsoft $384.2M in FY2026 of $880.9M
all-years; WebFOCUS $0.0M of $72.4M.
"""
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views', 'procurement')


def _read(*p):
    return io.open(os.path.join(*p), encoding='utf-8').read()


def _blade_code(src):
    return re.sub(r'\{\{--.*?--\}\}', '', src, flags=re.S)


PRODUCTS = _blade_code(_read(VIEWS, 'digital-reform-licenses.blade.php'))
FAMILY = _blade_code(_read(VIEWS, 'digital-reform-license-family.blade.php'))
PARTIAL = _blade_code(_read(VIEWS, 'partials', 'city-spends.blade.php'))
LIC = '\n'.join(l for l in _read(ROOT, 'api', 'routers', 'licenses.py').split('\n')
                if not l.lstrip().startswith('#'))


def test_both_pages_lead_with_the_same_partial():
    inc = FAMILY.index("@include('procurement.partials.city-spends'")
    assert inc < FAMILY.index("@include('procurement.partials.money-routes'"), \
        'family: the one number must lead, above the two-route breakdown'
    # Products (owner, 2026-09-30): the card sits beside the families count, in the
    # summary grid, and the two-route table is the Products book's middle card.
    grid = PRODUCTS[PRODUCTS.index('<div class="db-stat-grid mt-2 mb-2">'):]
    grid = grid[:grid.index('@include(\'procurement.partials.products-book\'')]
    fam, cs = grid.index('Publishers</div>'), grid.index("partials.city-spends")
    assert fam < cs and grid.count('<div class="db-stat">') and 'Most common route' not in grid
    assert grid[fam:cs].count('<div class="db-stat">') == 0, 'City spends must be the card right after Product families'
    assert "'csBare' => true" in grid
    assert "partials.money-routes" not in PRODUCTS, 'the two-route table now lives in the Products book'
    assert "'bookMoney' => $money" in PRODUCTS
    assert '$csAL::spendsCell($fmtM, $cs)' in PARTIAL and '$csAL::spendsLabel(' in PARTIAL


def test_the_families_table_shows_and_ranks_by_the_one_number():
    table = PRODUCTS[PRODUCTS.index('id="licFamilyTable"'):]
    table = table[:table.index('</table>')]
    assert 'spendsLabel($csFy)' in table, 'the column is labelled by the one owner'
    assert '$fSpend = $spendsCell($f)' in table and 'data-order="{{ $fSpend[\'order\'] }}"' in table, \
        'the families table must show City spends, not all-years Paid'
    assert '$gSpend = $spendsCell($generic)' in table
    # The ranking has one owner, shared with the Overview's largest-families list
    # (test_family_rank.py): FY paid once loaded, committed breaking ties.
    assert "$fams = \\App\\Custom\\FamilyRank::ranked($lic);" in PRODUCTS, 'the table opens ranked by City spends'
    rank = _read(ROOT, 'app', 'app', 'Custom', 'FamilyRank.php')
    assert "$b['paid_last_fy']" in rank and "$a['paid_last_fy']" in rank
    assert "order: []," in PRODUCTS, 'DataTables must keep the ranked order'


def test_the_concentration_strip_measures_what_the_table_is_ranked_by():
    """Owner, 2026-10-16. Committed counts a master agreement as $0, so the strip
    called NICE largest (12.1%) while Microsoft took over half of FY2026's licence
    payments and led the table beneath it."""
    conc = LIC[LIC.index('"concentration_paid":'):]
    conc = conc[:conc.index('"families": real')]
    assert 'key="paid_last_fy"' in conc and 'money["paid_last_fy"]' in conc, \
        'ranked and divided on FY paid, both routes, all licence payments'
    assert 'money.get("paid_last_fy") is None' in conc, 'empty while the scan is cold, never 0%'
    helper = LIC[LIC.index('def _concentration('):]
    helper = helper[:helper.index('\n\n\n')]
    assert 'a.get(key) or 0.0' in helper and 'running += f.get(key) or 0.0' in helper
    # the page: paid strip when the table is paid-ranked, named from the re-sorted
    # first row; the committed strip (named before the re-sort) otherwise
    assert PRODUCTS.index('FamilyRank::ranked($lic)') < PRODUCTS.index("$conc = $lic['concentration_paid']")
    assert PRODUCTS.index('$largestByValue = ') < PRODUCTS.index('FamilyRank::ranked($lic)')
    assert "$largestFamily = $concPaid ? ($fams[0]['key'] ?? '') : $largestByValue;" in PRODUCTS
    strip = PRODUCTS[PRODUCTS.index('<span class="lic-tag">Concentration</span>'):]
    strip = strip[:strip.index('</div>')]
    assert '$concBasis' in strip and 'vendor relationship' not in strip, \
        'a family is a product, not a vendor; the caption states its basis'


def test_the_agencies_figures_are_the_same_number():
    fam = LIC[LIC.index('agency_paid = {}'):LIC.index('vendors = sorted(_agg(rows, "vendor_name")')]
    assert 'fy_by = ((_paid_last_fy() or {}).get("by_id")' in fam, 'the same per-id map as the family figure'
    assert 'fy_by.get(nid' in fam and 'fy_by.get(o' in fam, 'both routes: own contracts and orders'
    assert re.search(r'key=lambda e: \(-\(e\["paid_last_fy"\]', fam), 'agencies ranked by the one number'
    table = FAMILY[FAMILY.index('<i class="bi bi-building"></i> Agencies buying it'):]
    table = table[:table.index('</table>')]
    assert 'spendsLabel($csFy)' in table and "data-order=\"{{ $a['fy'] ?? -1 }}\"" in table


def test_a_warning_icon_has_one_owner_and_its_words_are_not_repeated_below():
    """Owner, 2026-09-30: when the yellow warning shows, its text is the icon's hover
    and is not printed again under the figure."""
    import glob
    views = glob.glob(os.path.join(ROOT, 'app', 'resources', 'views', '**', '*.blade.php'), recursive=True)
    hand = [os.path.relpath(v, ROOT) for v in views
            if 'exclamation-triangle-fill text-warning' in _blade_code(_read(v))]
    assert not hand, f'a warning icon written by hand, not through AuthorizedLimit::flagIcon: {hand}'
    for src in (PRODUCTS, PARTIAL, _blade_code(_read(VIEWS, 'partials', 'money-routes.blade.php'))):
        assert "['note']" not in src.replace("plainNote(", ""), 'a note printed without plainNote()'


def test_the_families_table_is_one_line_per_figure_with_all_years_beside_the_one_number():
    """Owner, 2026-09-30: all-years Paid is back beside City spends; the row's help
    text is behind icons (hover, focus, click), never a second line under a figure."""
    table = PRODUCTS[PRODUCTS.index('id="licFamilyTable"'):]
    table = table[:table.index('</table>')]
    head = table[:table.index('</thead>')]
    assert head.index('spendsLabel($csFy)') < head.index('Paid, all years') < head.index('Committed')
    assert '$fSpend = $spendsCell($f); $fPaid = $paidCell($f)' in table
    body = table[table.index('@foreach($fams as $f)'):]
    money = body[body.index('$fSpend = $spendsCell($f)'):body.index('$shareOf($f)')]
    assert '<div class="small text-muted">' not in money, 'a second line of help text under a figure'
    assert 'HelpIcon::info(' in money
    assert ' title="' not in money, 'a native title doubles the icon popover'


def test_the_share_column_is_a_share_of_what_the_table_is_ranked_by():
    """Owner, 2026-10-16: Share read Microsoft 0.8% (of committed) beside the
    strip's 52.3% (of FY paid). One basis for the strip, the column and the order."""
    table = PRODUCTS[PRODUCTS.index('id="licFamilyTable"'):]
    table = table[:table.index('</table>')]
    assert '$pctOf($f[' not in table and '$pctOf($generic[' not in table, 'Share must not be committed while paid is loaded'
    assert table.count('{{ $shareOf(') == 2 and table.count('data-order="{{ $shareOn(') == 2
    share = PRODUCTS[PRODUCTS.index('$shareOn = function'):PRODUCTS.index('$limitOf = function')]
    assert "$paidRanked ? ($a['paid_last_fy']" in share, 'the same switch as the table order and the strip'
    assert "$sum['money']['paid_last_fy']" in PRODUCTS[PRODUCTS.index('$paidTotal ='):][:80], \
        'denominator: all FY licence payments, unidentified included, as the strip'


def test_the_csv_link_sits_in_the_table_toolbar_not_on_its_own_line():
    """Owner, 2026-10-16: the CSV button took a line of its own under the caption."""
    assert 'id="licFamCsv"' in PRODUCTS
    init = PRODUCTS[PRODUCTS.index("$('#licFamilyTable').DataTable({"):]
    init = init[:init.index('});')]
    assert "$('#licFamCsv').addClass('db-spacer')" in init and ".find('.db-table-toolbar')" in init


def test_help_icons_open_on_click_everywhere_through_one_script():
    layout = _read(ROOT, 'app', 'resources', 'views', 'sub', 'head.blade.php')   # every layout's <head>
    js = _read(ROOT, 'app', 'public', 'js', 'db-help.js')
    assert "asset('js/db-help.js')" in layout
    assert layout.index('bootstrap.bundle.min.js') < layout.index("asset('js/db-help.js')")
    assert "selector: '.db-help'" in js, 'delegated, so rows DataTables draws later work too'
    assert "trigger: 'hover focus'" in js and "addEventListener('click'" in js
    assert 'e.stopPropagation()' in js, 'an icon in a sortable header must not sort it'
    assert 'Paid July {{ $csFy - 1 }} to June {{ $csFy }}' in PARTIAL, 'the card states its window in one line'
    assert 'HelpIcon::info(' in PARTIAL


def test_the_product_page_leads_its_cards_with_city_spends_and_puts_how_it_is_bought_under_the_chart():
    grid = FAMILY[FAMILY.index('<div class="db-stat-grid mb-1">'):]
    first = grid[:grid.index('<div class="db-stat">')]
    assert "partials.city-spends" in first and "'csBare' => true" in first, 'City spends is the first card, in the row'
    assert FAMILY.index('id="section-products"') < FAMILY.index('id="section-spend"') \
        < FAMILY.index("@include('procurement.partials.money-routes'"), \
        'Products, then Spend per year, then How it is bought'
    assert FAMILY.count("@include('procurement.partials.money-routes'") == 1
    assert "var sby = @json($spendYears);" in FAMILY and '"spend_by_year": _family_spend_by_year(rows)' in LIC


def test_the_per_year_rate_counts_only_contracts_in_force_today():
    """Owner check, 2026-09-30: summed over every usable term, Microsoft read "$5.0M
    per year" from 19 contracts that had all ended by 2023."""
    fam = LIC[LIC.index('async def family('):]
    fam = fam[:fam.index('\n@router', 10)]
    block = fam[fam.index('"per_year": '):fam.index('"per_year_basis": ') + 200]
    assert block.count('contractterm.is_active(r.get("start_date"), r.get("end_date"), today)') == 2
    assert fam.index('today = time.strftime') < fam.index('"per_year": ')
    assert 'Contracts in force, per year' in FAMILY
