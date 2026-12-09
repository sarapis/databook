"""A stat tile states money in the short form ($818.1M), never the full figure.

The launch audit (2026-10-27) found the vendor and contract pages' big tiles breaking
mid-number in the new design's narrower column: "$818,140,2/89", "$375,60/7,040".
A tile prints App\\Custom\\Money::short (the exact figure goes in its title, and the
page's detail list); a salary-sized figure fits and may stay exact (allowlist).
"""
import glob
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views')

# A full dollar figure as a tile's value: ${{ number_format(x) }} with no scaling (/1e6).
FULL = re.compile(r'db-stat-value[^>]*>\s*\$\{\{\s*number_format\((?![^}]*/\s*1000000)')

# Salary tiles: six figures at most, they fit (person.blade.php, the Civil List and payroll).
ALLOWED = {'person.blade.php'}


def test_no_stat_tile_prints_a_full_dollar_figure():
    found = []
    for path in glob.glob(os.path.join(VIEWS, '**', '*.blade.php'), recursive=True):
        rel = os.path.relpath(path, VIEWS)
        if rel in ALLOWED:
            continue
        with open(path, encoding='utf-8') as f:
            for n, line in enumerate(f, 1):
                if FULL.search(line):
                    found.append(f'{rel}:{n}')
    assert not found, f'stat tiles printing a full dollar figure (use Money::short): {found}'


def test_the_scan_finds_the_pattern_it_forbids():
    assert FULL.search('<div class="db-stat-value">${{ number_format($total) }}</div>')
    assert not FULL.search('<div class="db-stat-value">${{ number_format($x / 1000000, 1) }}M</div>')
    assert not FULL.search('<div class="db-stat-value">${{ number_format(($s[\'t\'] ?? 0) / 1000000, 0) }}M</div>')
    assert os.path.exists(os.path.join(VIEWS, 'person.blade.php')), 'the allowlist names a real view'
