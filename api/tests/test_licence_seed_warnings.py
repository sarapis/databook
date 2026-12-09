"""The licence loader's "no live …" warnings check publishers AND product lines.

Since group H a curated class or maker row may name a PRODUCT LINE (the pages resolve
product -> line -> publisher). Checked against publishers alone, 48 live line rows
read as "no live family": the loader warned 52 when 4 were real (2026-10-21).
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = open(os.path.join(ROOT, "api", "build_license_procurement.py"), encoding="utf-8").read()


def test_both_warnings_count_product_lines_as_live():
    assert 'live_units = set(fam_value) | set(line_value)' in SRC
    assert 'not in live_units]' in SRC
    assert 'not in set(fam_value) | set(line_value)]' in SRC, "the makers check too"
    assert 'name no live family' not in SRC
