"""The order product families are ranked in has ONE owner, App\\Custom\\FamilyRank.

The Overview's "Largest product families" list took the api's committed order
while the Products table ranked by FY paid, so Home named NICE first and left out
Microsoft ($1.0B paid through master agreements) and Oracle (2026-10-20).
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CTRL = os.path.join(ROOT, 'app/app/Http/Controllers/ProcurementController.php')
LIC = os.path.join(ROOT, 'app/resources/views/procurement/digital-reform-licenses.blade.php')
BOOK = os.path.join(ROOT, 'app/resources/views/procurement/partials/products-book.blade.php')


def _read(p):
    with open(p, encoding='utf-8') as f:
        return f.read()


def _method(src, name):
    m = re.search(r'function ' + name + r'\(.*?\n    }\n', src, re.S)
    assert m, name
    return m.group(0)


def test_the_overview_list_and_the_products_table_rank_through_one_owner():
    blocks = _method(_read(CTRL), '_productsBookBlocks')
    assert 'FamilyRank::ranked($lic)' in blocks
    assert "array_slice($fams, 0, 8)" not in blocks, "the api's committed order is not the ranking"
    assert 'FamilyRank::ranked($lic)' in _read(LIC)


def test_no_surface_re_derives_the_ranking_itself():
    for p in (CTRL, LIC, BOOK):
        src = _read(p)
        assert not re.search(r"usort\(\$fams", src), p


def test_the_list_shows_what_it_is_ranked_by_and_says_so():
    book = _read(BOOK)
    assert 'FamilyRank::figure($f' in book
    assert "$fmtM($f['value']" not in book
    assert 'by what the City paid in FY' in book
    assert 'master agreements count $0 until payments load' in book
