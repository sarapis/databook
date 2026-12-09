"""Every ranking or share of a licence rollup ranks through ONE owner, and a heading
that says "spend" / "spent" / "paid" sits over a paid measure (audit group D,
2026-10-20).

Two money measures exist on the Digital Services pages: COMMITTED (`value`, $0 on a
master agreement) and what the City PAID in the last full fiscal year, both routes
(`paid_last_fy`). The owner's rule (2026-09-30) is to rank by the one comparable
number, FY paid. It was applied surface by surface, so each new list picked its own:
the Data page called INRIX largest (26.4% committed; LexisNexis 22.9% paid), DOE sat
last at $0 on the Data and Agencies pages, the function pie left out Office
productivity (52.3% of FY paid), Dell — the Microsoft reseller paid $939.9M — was last
under "Who sells it", and the Story said ten products are 50% of the money against
Products' 66.9%.

The owner is App\\Custom\\FamilyRank (PHP) and `_ranked` (api, for lists it caps).
These tests scan the WHOLE of app/app and app/resources/views (and the licence
router) for the class, with today's legitimate exceptions listed and explained.
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
APP = os.path.join(ROOT, 'app', 'app')
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views')
LIC = os.path.join(ROOT, 'api', 'routers', 'licenses.py')
RANK = os.path.join(APP, 'Custom', 'FamilyRank.php')


def _read(p):
    with open(p, encoding='utf-8') as f:
        return f.read()


def _php_files():
    for base in (APP, VIEWS):
        for root, _, files in os.walk(base):
            for f in files:
                if f.endswith('.php'):
                    p = os.path.join(root, f)
                    yield os.path.relpath(p, ROOT), _read(p)


def _no_blade_comments(src):
    return re.sub(r'\{\{--.*?--\}\}', lambda m: '\n' * m.group(0).count('\n'), src, flags=re.S)


# ---------------------------------------------------------------- 1. no own sort

# A PHP sort whose comparator reads `value` (committed) — re-deriving a ranking.
_SORT = re.compile(r'\b(?:usort|uasort|uksort|array_multisort)\s*\(')
# (file, a snippet of the sort's statement) -> why it is not a licence ranking.
SORT_ALLOW = {
    # The owner itself.
    ('app/app/Custom/FamilyRank.php', "usort($rows"):
        'FamilyRank::rank — the one place a rollup is ordered',
    # `_slices` folds rows the CALLER measured: `value` there is whatever valueK the
    # call passed, and every licence call passes FamilyRank::measure (test 2).
    ('app/app/Http/Controllers/ProcurementController.php', "usort($clean"):
        "_slices: sorts its own measured copy (valueK chosen by the caller)",
    # `_kindBars` likewise: each item's `value` is the measure the caller passed.
    ('app/app/Http/Controllers/ProcurementController.php', "usort($items"):
        "_kindBars: items carry the caller's measure",
    # The family page's product SPELLINGS table: all-years paid both routes first,
    # committed breaking ties — a per-contract derivation, not a served rollup.
    ('app/resources/views/procurement/digital-reform-license-family.blade.php', "uasort($prodRows"):
        'product spellings ranked by paid (both routes) then committed',
}


def test_no_view_or_controller_sorts_a_rollup_on_committed_itself():
    found, stale = [], set(SORT_ALLOW)
    for rel, src in _php_files():
        src = _no_blade_comments(src)
        for m in _SORT.finditer(src):
            stmt = src[m.start():src.find(';', src.find('}', m.start()) if '{' in src[m.start():m.start() + 200] else m.start()) + 1]
            stmt = stmt[:600]
            if not re.search(r"\[\s*['\"]value['\"]\s*\]", stmt):
                continue
            key = next((k for k in SORT_ALLOW if k[0] == rel and k[1] in stmt), None)
            if key:
                stale.discard(key)
                continue
            line = src[:m.start()].count('\n') + 1
            found.append(f'{rel}:{line}: {stmt.splitlines()[0].strip()}')
    assert not found, ('these sort a list by committed `value` themselves; rank it through '
                       'App\\Custom\\FamilyRank::rank($rows, $paid) instead:\n' + '\n'.join(found))
    assert not stale, f'allowlist entries that no longer match anything (remove them): {sorted(stale)}'


# ------------------------------------------------- 2. every rollup read is ranked

# A read of a licence rollup list from a licence payload variable. `$lic` /
# `$licBy` are /oce/licenses, `$content` and the Data book's `$c` /oce/licenses/data,
# `$fam` a family, `$cap` a function page.
_READ = re.compile(
    r"\$(lic|licBy|content|c|fam|cap|dataLens)\s*\[\s*'(families|by_capability|by_method|by_class|"
    r"by_agency|by_vendor|by_kind|rows|vendors|peers|products|agencies)'\s*\]"
    r"(?:\s*\[\s*'rows'\s*\])?")
# (file, snippet on the line) -> why this read is not a ranking that must go through
# the owner. Counts, isset() guards and totals are recognised without an entry.
READ_ALLOW = {
    ('app/app/Http/Controllers/ProcurementController.php', "$fams = $lic['families'] ?? [];"):
        'licStory: only looks the Esri example up by key; the share is FamilyRank / concentration_paid',
    ('app/app/Http/Controllers/ProcurementController.php', "$lic['by_capability'] ?? [])),"):
        "fn_value / fn_contracts: a COVERAGE statement, labelled committed",
    ('app/app/Custom/FamilyRank.php', "$fams = $lic['families'] ?? [];"):
        'the owner',
    ('app/resources/views/procurement/digital-reform-licenses.blade.php', "$fams  = $lic['families'] ?? [];"):
        "the committed strip's largest family (api order) is read before FamilyRank::ranked re-sorts",
    ('app/resources/views/procurement/digital-reform-licenses.blade.php', "$methods = $lic['by_method'] ?? [];"):
        'ordered by CONTRACT COUNT (its share column is a share of contracts); FY paid is a column',
    ('app/resources/views/procurement/digital-reform-licenses.blade.php', "$byCap = $lic['by_capability'] ?? [];"):
        'ordered by DISTINCT PRODUCTS (the consolidation question); FY paid is a column',
    ('app/resources/views/procurement/digital-reform-license-family.blade.php', "$agencies = $fam['agencies'] ?? [];"):
        "fallback only while payments are cold; the buyers list is the api's agency_paid, ranked by FY paid",
    ('app/resources/views/procurement/digital-reform-license-family.blade.php', "$methods  = $fam['by_method'] ?? [];"):
        'ordered by contract count',
    ('app/resources/views/procurement/digital-reform-license-family.blade.php', "$products = $fam['products'] ?? [];"):
        'the raw spellings merged into the family: names, no money',
    ('app/resources/views/procurement/digital-reform-data.blade.php', "$cRows    = $content['rows'] ?? [];"):
        're-ranked through FamilyRank::rank a few lines below, once the paid flag is known',
    ('app/resources/views/procurement/digital-reform-data.blade.php', "$cKinds   = $content['by_kind'] ?? [];"):
        'looked up by key (training content, untagged); the pie is the Data book, ranked by the owner',
    ('app/resources/views/procurement/partials/licenses-by.blade.php', "$byAg   = $licBy['by_agency'] ?? [];"):
        'ranked by the controller (_licensesBy) through FamilyRank::rank',
    ('app/resources/views/procurement/partials/licenses-by.blade.php', "$byVen  = $licBy['by_vendor'] ?? [];"):
        'ranked by the controller (_licensesBy) through FamilyRank::rank',
}
_COUNTS = re.compile(r"isset\(|count\(|\(int\)|number_format\(|\$totals\[|\$n\(|\?\?\s*0\)")


def _ds_php():
    """app/app whole, and the Digital Services views (the pages licence payloads reach)."""
    for rel, src in _php_files():
        if rel.startswith('app/app/'):
            yield rel, src
    for rel, src in _ds_views():
        yield 'app/resources/views/' + rel, src


def test_every_licence_rollup_ranks_or_shares_through_the_owner():
    found, stale = [], set(READ_ALLOW)
    for rel, src in _ds_php():
        lines = _no_blade_comments(src).split('\n')
        for i, line in enumerate(lines):
            if not _READ.search(line):
                continue
            stmt = line + ' ' + (lines[i + 1] if i + 1 < len(lines) else '')
            if 'FamilyRank::' in stmt:
                continue
            # A pie fold or the kind bars, measured by the owner's key.
            if re.search(r'_(slices|kindBars|fragPoints)\(', line) and '$by' in stmt:
                continue
            if _COUNTS.search(line):
                continue
            key = next((k for k in READ_ALLOW if k[0] == rel and k[1] in line), None)
            if key:
                stale.discard(key)
                continue
            found.append(f'{rel}:{i + 1}: {line.strip()}')
    assert not found, ('a licence rollup is listed, ranked or shared without App\\Custom\\FamilyRank '
                       '(rank / ranked / measure). Rank it through the owner, or add it to '
                       'READ_ALLOW saying why it is not a money ranking:\n' + '\n'.join(found))
    assert not stale, f'READ_ALLOW entries that no longer match anything: {sorted(stale)}'


def test_no_pie_of_a_licence_payload_is_folded_on_committed():
    ctrl = _read(os.path.join(APP, 'Http', 'Controllers', 'ProcurementController.php'))
    for m in re.finditer(r"_slices\(\$(lic|c)\['(\w+)'\][^,]*,\s*'[^']*',\s*([^,\)]+)", ctrl):
        assert m.group(3).strip() == '$by', \
            f"the {m.group(2)} pie folds on {m.group(3).strip()}; pass FamilyRank::measure($paid)"


def test_the_owner_ranks_by_fy_paid_once_loaded_and_says_what_it_measures():
    rank = _read(RANK)
    assert "return $paid ? 'paid_last_fy' : 'value';" in rank
    assert "[(float) ($b['paid_last_fy'] ?? 0), (float) ($b['value'] ?? 0)]" in rank
    assert 'public static function paidLoaded(array $money)' in rank


# ------------------------------------------------------- 3. the api caps on paid

def test_the_api_never_caps_a_licence_list_on_committed():
    """A list the api CUTS must be cut on the ranking measure (`_ranked`), or the
    master-bought rows are gone before any page can re-rank them."""
    src = _read(LIC)
    caps = re.findall(r'sorted\([^\n]*-\w\["value"\][^\n]*\)\[:\d+\]', src)
    allowed = [
        # The data lens's TOOLS half: committed by design (tool vs content split,
        # each per-function list feeds the page's committed overlap sentence).
        'a["families"] = sorted(a["families"].values(), key=lambda f: -f["value"])[:6]',
        # The function page's CONTRACT rows (not a rollup): each row states its own
        # committed amount, or a master's registered amount, which is its order.
        'sorted(rows, key=lambda r: (-r["value"], -_lim(r)))[:200]',
    ]
    bad = [c for c in caps if not any(c in a for a in allowed)]
    assert not bad, f'cap through _ranked(): {bad}'
    fam = src[src.index('async def family(slug: str):'):src.index('@router.get("/capability/{cap}")')]
    assert 'peers = _ranked(others)[:10]' in fam


def test_every_rollup_the_pages_rank_carries_fy_paid():
    src = _read(LIC)
    cap = src[src.index('def _capability_rollup('):src.index('def _class_rollup(')]
    assert '_paid_ids(a, r)' in cap and '_paid_fields(a)' in cap
    cls = src[src.index('def _class_rollup('):src.index('def _pipeline_for_family(')]
    assert '_paid_fields(p)' in cls
    lens = src[src.index('async def data_lens('):src.index('@router.get("/contracts")')]
    assert '"paid_last_fy"], logger' in lens, 'the data agencies merge drops paid_last_fy'
    assert '"concentration_paid"' in lens
    assert lens.count('_paid_ids(a, r)') >= 2, 'by_kind and by_agency both carry FY paid'
    fam = src[src.index('async def family(slug: str):'):src.index('@router.get("/capability/{cap}")')]
    # P14: one figure, one denominator — the Products page's.
    assert 'sum(r["value"] for r in data["rows"]))' in fam


def test_the_paid_series_counts_both_routes():
    src = _read(LIC)
    body = src[src.index('async def _build_spend_by_year('):]
    body = body[:body.index('\nasync def ') if '\nasync def ' in body else len(body)]
    assert 'b["paid"] = b["own"] + b["orders"]' in body
    assert '- own_ids' in body, 'an order already counted as an own id must not count twice'


# ------------------------------------------- 4. a "spend" heading is over paid

# Digital Services views: the pages this class lives on.
def _ds_views():
    for root, _, files in os.walk(VIEWS):
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), VIEWS)
            if not f.endswith('.blade.php'):
                continue
            if (rel.startswith('procurement/digital-reform') or rel == 'org_digital_services.blade.php'
                    or rel in _DS_PARTIALS):
                yield rel, _read(os.path.join(root, f))


_DS_PARTIALS = {f'procurement/partials/{p}.blade.php' for p in (
    'products-book', 'data-book', 'licenses-by', 'money-routes', 'agreements-book',
    'agreements-year-card', 'contracts-book', 'vendors-book', 'digital-services-storyboard')}
_HEAD = re.compile(r'<(h[1-6]|caption|th)\b[^>]*>(.*?)</\1>'
                   r'|class="(?:db-chart-title|lic-tag|db-stat-label|lic-h2)[^"]*"[^>]*>(.*?)</', re.S)
_WORD = re.compile(r'\b(spend|spends|spent|spending|paid)\b', re.I)
# A heading CONDITIONED on a paid flag (it says "spend" only when the measure is paid).
_COND = re.compile(r'\$\w*[pP]aid\w*\s*\?')
# Code that reads a paid measure, looked for in the 4,000 characters after a heading
# (a table header's cells come after the rest of its header row).
_PAID_CODE = re.compile(r"paid_last_fy|\['paid|'paid'|paidCell|spendsCell|paid_orders|paid_own|"
                        r"\['spent|spent_to_date|cb_spent|spendYears|\$spend\b|\$spend\[|y\.paid|paidText|"
                        r"\['orders_paid|paid_by|\$fy\b|\['fy'\]|byFy|\$ma\[|soonest")
# Headings that say spend/spent/paid and are not over a measure at all: prose.
PROSE_HEADINGS = {
    ("procurement/partials/digital-services-storyboard.blade.php", "technology spending is incomplete"):
        'story beat title (prose)',
}


# A table header whose cells come later than the window, or whose paid figure is
# computed above it: (file, snippet) -> the paid-measure code that must appear in
# the file AFTER the heading.
OVER_PAID = {
    ("procurement/digital-reform-licenses.blade.php", "Paid, all years"): "$fPaid = $paidCell($f)",
    ("procurement/partials/money-routes.blade.php", "Paid"): "$mrCell",
}


def _headings():
    for rel, src in _ds_views():
        src = _no_blade_comments(src)
        for m in _HEAD.finditer(src):
            txt = m.group(2) if m.group(2) is not None else m.group(3)
            if txt and _WORD.search(re.sub(r'\{\{.*?\}\}|\{!!.*?!!\}', lambda x: x.group(0) if _WORD.search(x.group(0)) else '', txt)):
                yield rel, re.sub(r'\s+', ' ', txt), src[m.end():m.end() + 4000]


def test_a_spend_heading_sits_over_a_paid_measure():
    bad, stale = [], set(PROSE_HEADINGS)
    for rel, txt, after in _headings():
        if _COND.search(txt):
            continue
        key = next((k for k in PROSE_HEADINGS if k[0] == rel and k[1] in txt), None)
        if key:
            stale.discard(key)
            continue
        over = next((v for k, v in OVER_PAID.items() if k[0] == rel and txt.strip().startswith(k[1])), None)
        if over is not None:
            if over not in after and over not in _read(os.path.join(VIEWS, rel)):
                bad.append(f'{rel}: "{txt.strip()[:90]}" (expected {over})')
            continue
        if not _PAID_CODE.search(after):
            bad.append(f'{rel}: "{txt.strip()[:90]}"')
    assert not bad, ('a heading or caption says spend/spent/paid over no paid measure: measure it on '
                     'FY paid (FamilyRank) or say "committed":\n' + '\n'.join(bad))
    assert not stale, f'PROSE_HEADINGS entries that no longer match: {sorted(stale)}'


def test_the_two_headings_the_audit_found_say_what_they_measure():
    lic = _read(os.path.join(VIEWS, 'procurement', 'digital-reform-licenses.blade.php'))
    assert "What kind of purchase is this {{ $paidRanked ? 'spend' : 'committed money' }}?" in lic
    book = _read(os.path.join(VIEWS, 'procurement', 'partials', 'data-book.blade.php'))
    assert "{{ $dbPaid ? 'Data spend by agency' : 'Data committed by agency' }}" in book
