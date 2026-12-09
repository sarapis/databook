"""The org profile's Demographics tab shows which YEAR each row belongs to.

⚠ `ll18payanddemo` holds one snapshot per year — 2018 through 2022 on
2026-10-09, row-for-row the City's dataset `423i-ukqr` (ACS: 4,102 rows =
725 + 825 + 837 + 852 + 863). The tab hid `Data Year`, had no year filter and
described itself as the December 31st, 2018 snapshot, so five years rendered
interleaved as one workforce: a reader adding up "Number of Employees" for a
group got about five times the real figure.
"""
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
CONTRACT = os.path.join(ROOT, 'app', 'app', 'Custom', 'OrgsDatasets.php')

PHP_STRING = r"'(?:[^'\\]|\\.)*'"


def _demographics_contract():
    with open(CONTRACT, encoding='utf-8') as fh:
        code = re.sub(r'^\s*//.*$', '', fh.read(), flags=re.M)
    i = code.index("'demographics' => [")
    j = code.index('[', i)
    depth, k = 0, j
    while k < len(code):
        if code[k] == '[':
            depth += 1
        elif code[k] == ']':
            depth -= 1
            if depth == 0:
                return code[j:k + 1]
        k += 1
    raise AssertionError('unbalanced demographics entry')


def _array(entry, key):
    m = re.search(r"'%s'\s*=>\s*\[(.*?)\],\n" % key, entry, re.S)
    assert m, key
    return m.group(1)


def test_the_year_is_the_first_visible_column():
    entry = _demographics_contract()
    hdrs = re.findall(PHP_STRING, _array(entry, 'hdrs'))
    flds = re.findall(PHP_STRING, _array(entry, 'flds'))
    visible = [v.strip() for v in _array(entry, 'visible').split(',')]
    assert hdrs[0] == "'Year'"
    assert flds[0] == "'\"Data Year\"'"
    assert visible[0] == 'true'
    # a column added to one list and not the others shifts every cell after it
    assert len(hdrs) == len(flds) == len(visible), (len(hdrs), len(flds), len(visible))


def test_the_tab_filters_by_year_and_opens_on_the_newest():
    entry = _demographics_contract()
    filters = re.findall(r'(\d+)\s*=>', _array(entry, 'filters'))
    assert '0' in filters
    # options are sorted ascending, so the last one is the newest year
    script = re.search(r"'script'\s*=>\s*\"(.*?)\",", entry, re.S)
    assert script and "#filter-0" in script.group(1) and 'option:last-child' in script.group(1)


def test_the_description_does_not_claim_a_single_year():
    entry = _demographics_contract()
    assert 'December 31st, 2018' not in entry
    assert 'one point-in-time snapshot a year' in entry
