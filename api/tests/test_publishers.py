"""One product family per PUBLISHER (owner ruling, Group H, 2026-10-20).

A publisher is the company that MAKES the product, never the reseller that sells it.
These tests pin: the reseller allowlist (a reseller is never a publisher, whichever
path names it), the seed's shape and the owner's five rulings, that undecidable lines
are listed for review instead of guessed, and that the build/router/view carry the
publisher and its product lines.

⚠ conftest.py replaces `modules` with a MagicMock: publishers/licenseclass are loaded BY PATH.
"""
import csv
import importlib.util
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
API = os.path.join(ROOT, 'api')
SEED = os.path.join(API, 'seed', 'license_family_publisher.csv')


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pub = _load('publishers_t', 'modules/publishers.py')
lc = _load('licenseclass_t', 'modules/licenseclass.py')
assert callable(pub.assign) and not hasattr(pub.assign, 'assert_called')


def _src(*p):
    return open(os.path.join(ROOT, *p), encoding='utf-8').read()


def _seed_rows():
    with open(SEED, newline='', encoding='utf-8') as fh:
        return list(csv.DictReader(ln for ln in fh if not ln.lstrip().startswith('#')))


# ── a reseller is never a publisher ─────────────────────────────────────────────

# Contract vendors measured selling many makers' products to the City (2026-10-20).
KNOWN_RESELLERS = [
    'DELL MARKETING LP', 'CDW GOVERNMENT LLC', 'SHI INTERNATIONAL CORP', 'CARAHSOFT TECHNOLOGY CORP',
    'INSIGHT PUBLIC SECTOR INC', 'COMPULINK TECHNOLOGIES INC', 'K SYSTEMS SOLUTIONS LLC',
    'QUALITY AND ASSURANCE TECHNOLOGY CORP', 'DLT SOLUTIONS LLC', 'MYTHICS INC', 'ROUTERATI INC',
    'PORTLAND WILLIAMS LLC', 'KAMBRIAN CORPORATION', 'ITEGIX LLC', 'SOFTCHOICE CORPORATION',
]
# Makers that share a prefix or a word with a reseller and must NOT be refused.
REAL_MAKERS = ['insightsoftware', 'Dell Technologies', 'Microsoft', 'Esri', 'Shield AI', 'Shipt', 'Zoom']


def test_every_known_reseller_is_recognised_and_no_maker_is_mistaken_for_one():
    for v in KNOWN_RESELLERS:
        assert pub.is_reseller(v), f"{v} sells other makers' products: it must be a reseller"
    for m in REAL_MAKERS:
        assert not pub.is_reseller(m), f"{m} makes its own products: it is not a reseller"


def test_no_seed_row_names_a_reseller_as_publisher():
    bad = [(r['line'], r['publisher']) for r in _seed_rows() if r['publisher'] and pub.is_reseller(r['publisher'])]
    assert not bad, f"a reseller named as publisher: {bad[:5]}"


def test_assign_refuses_a_reseller_from_any_path():
    seed = {pub.fold('Office'): {'line': 'Office', 'publisher': 'Dell Marketing', 'basis': 'vendor',
                                 'vendor_id': '1', 'why': ''},
            pub.fold('Esri ArcGIS'): {'line': 'Esri ArcGIS', 'publisher': 'Esri', 'basis': 'vendor',
                                      'vendor_id': '9', 'why': ''}}
    p, basis, reason = pub.assign('Office', seed)
    assert (p, basis) == ('Office', 'review') and 'reseller' in reason
    # a reseller's supplier id never becomes a publisher identity for new lines
    seed[pub.fold('X')] = {'line': 'X', 'publisher': 'CDW', 'basis': 'vendor', 'vendor_id': '7', 'why': ''}
    assert '7' not in pub.vendor_publishers(seed) and '1' not in pub.vendor_publishers(seed)
    assert pub.assign('New Line', seed, {'7'}, pub.vendor_publishers(seed))[1] == 'unresolved'
    assert pub.assign('New ArcGIS Thing', seed, {'9'}, pub.vendor_publishers(seed))[:2] == ('Esri', 'vendor')
    # two suppliers behind one new line: not decided
    assert pub.assign('Mixed', seed, {'9', 'name:SOMEONE'}, pub.vendor_publishers(seed))[1] == 'unresolved'


# ── the seed, and the owner's rulings ─────────────────────────────────────────

REVIEW_REASONS = {'no identifiable publisher', 'two-publisher bundle', 'generic name, not a product',
                  'in-house or custom build'}


def test_the_seed_is_well_formed_one_row_per_line():
    rows = _seed_rows()
    assert len(rows) > 900, "the seed must cover every product line measured (1,076 on 2026-10-20)"
    keys = [pub.fold(r['line']) for r in rows]
    assert len(keys) == len(set(keys)), "two rows for one line (fold_key)"
    for r in rows:
        assert r['basis'] in pub.BASES, r
        if r['basis'] == 'review':
            assert not r['publisher'], f"a review row must not carry a guess: {r}"
            assert r['why'] in REVIEW_REASONS, r
        elif r['basis'] == 'generic':          # a reviewer: not a product, so no publisher
            assert not r['publisher'], f"a generic row names no publisher: {r}"
        else:
            assert r['publisher'], f"a decided row needs a publisher: {r}"
        assert not r['vendor_id'] or r['vendor_id'].isdigit(), r


def test_the_owner_rulings_hold():
    """2026-10-20: HMH one family; PowerSchool absorbs TIENET; Microsoft keeps Project;
    IBM one family with SPSS/Maximo/FileNet/Guardium/Cognos as lines; Pearson Education
    and Assessment are lines of one Pearson."""
    seed = pub.load_seed(SEED)
    want = {'Periodic Assessments': 'HMH', 'HMH': 'HMH', 'PowerSchool TIENET': 'PowerSchool',
            'Microsoft Project': 'Microsoft', 'IBM SPSS': 'IBM', 'IBM Maximo': 'IBM', 'IBM FileNet': 'IBM',
            'IBM Guardium': 'IBM', 'IBM Cognos': 'IBM', 'Pearson Education': 'Pearson',
            'Pearson Assessment': 'Pearson', 'Esri ArcGIS': 'Esri', 'ArcGIS Online': 'Esri'}
    for line, p in want.items():
        assert pub.assign(line, seed)[0] == p, line


def test_cases_the_rule_cannot_decide_are_listed_for_review_never_guessed():
    seed = pub.load_seed(SEED)
    for line in ('JFROG and PLANVIEW', 'GrayKey and Magnet', 'Admins Software', 'Learning Management System'):
        p, basis, reason = pub.assign(line, seed)
        assert (p, basis) == (line, 'review') and reason, line
    src = _src('api', 'build_license_families.py')
    # identical DDL to the technology builder's (coordinated in the Group H brief)
    ddl = re.search(r'CREATE TABLE IF NOT EXISTS classification_review_candidate \((.*?)\);', src, re.S)
    cols = re.sub(r'\s+', ' ', ddl.group(1)).strip()
    assert cols == ('kind text, item_key text, title text, value numeric, reason text, '
                    'rule text, source text, detected_at timestamptz DEFAULT now(), '
                    'PRIMARY KEY (kind, item_key)'), cols
    assert "DELETE FROM classification_review_candidate WHERE kind = 'publisher'" in src, \
        "the publisher track must never delete the technology track's rows"
    assert "VALUES ('publisher', $1, $1, $2, $3, 'publisher-build', now())" in src


# ── the build, the router and the page carry it ──────────────────────────────

def test_the_build_writes_the_publisher_and_keeps_the_line():
    src = _src('api', 'build_license_families.py')
    for col in ('product_line text NOT NULL', 'publisher_basis text NOT NULL'):
        assert f'ADD COLUMN IF NOT EXISTS {col}' in src
    assert 'publishers.assign(line, pseed' in src
    assert '(product_raw, product_norm, family, curated, is_generic,\n                    contracts, slug, product_line, publisher_basis)' in src
    assert 'await _carry_over(conn, records, prod_value)' in src, \
        "a merged publisher must inherit its lines' class and description, not re-run the AI"
    # value for the review list is committed money: a master's figure is never added
    body = src[src.index('async def _line_evidence'):src.index('async def _carry_over')]
    assert 'contractkind.is_master' in body and 'DISTINCT ON (contract_id)' in body


def test_a_line_keeps_its_own_class_inside_a_merged_publisher():
    classes = {'IBM': {'class': 'software-licence', 'tier': 'auto'},
               'Red Hat': {'class': 'oss-support-tier', 'tier': 'curated'}}
    row = {'product': 'Red Hat Enterprise Linux', 'family': 'IBM', 'product_line': 'Red Hat'}
    assert lc.resolve_row(row, {}, classes)['class'] == 'oss-support-tier'
    row = {'product': 'IBM SPSS', 'family': 'IBM', 'product_line': 'IBM SPSS'}
    assert lc.resolve_row(row, {}, classes)['class'] == 'software-licence', "falls back to the publisher"
    router = _src('api', 'routers', 'licenses.py')
    assert 'licenseclass.resolve(r.get("product"), r.get("family"),' not in router, \
        "every router call resolves through resolve_row, so the line layer is never skipped"


def test_the_family_page_lists_product_lines_and_the_api_serves_them():
    router = _src('api', 'routers', 'licenses.py')
    assert "AS product_line" in router and '"product_lines": sorted(' in router
    view = _src('app', 'resources', 'views', 'procurement', 'digital-reform-license-family.blade.php')
    assert '> Product lines</h2>' in view and "<th>Product line</th>" in view
    assert "$r0['product_line']" in view
    assert 'Products in this family' not in view


def test_notices_still_match_on_lines_and_file_under_the_publisher():
    src = _src('api', 'build_notice_product_links.py')
    assert "coalesce(nullif(product_line, ''), family) AS line" in src
    assert 'unnest($1::text[], $2::text[]) AS f(family, publisher)' in src
    assert 'SELECT f.publisher, c."RequestID"' in src


def test_the_weekly_check_measures_publishers_on_prod():
    src = _src('api', 'site_consistency.py')
    for fn in ('no_publisher_is_a_reseller', 'every_undecided_line_stands_alone_and_is_queued',
               'the_publisher_count_is_the_same_on_products_and_in_the_payload'):
        assert f'def {fn}' in src, fn


def test_a_line_a_curated_rule_already_named_after_a_publisher_joins_it():
    seed = {pub.fold('Esri ArcGIS'): {'line': 'Esri ArcGIS', 'publisher': 'Esri', 'basis': 'classified',
                                      'vendor_id': '', 'why': ''}}
    assert pub.assign('Esri', seed)[:2] == ('Esri', 'curated')
    seed = pub.load_seed(SEED)
    # a bundle is never split or guessed
    assert pub.assign('JFROG and PLANVIEW', seed)[1] == 'review'
