"""The notice-links staging table is keyed from its CREATE, so duplicates drop on insert.

2026-10-20 21:09 UTC: since one family per publisher, two product lines of one
publisher matched the same City Record notice; the unkeyed staging table kept
both rows (ON CONFLICT DO NOTHING had no constraint to conflict on) and the swap's
ADD PRIMARY KEY failed on (Emphasys, 20170411004).
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = open(os.path.join(ROOT, "api", "build_notice_product_links.py"), encoding="utf-8").read()


def test_the_staging_table_is_created_with_its_primary_key():
    m = re.search(r'CREATE TABLE _staging_notice_product_links \(\{COLUMNS\}, "\s*\n?\s*f?"PRIMARY KEY \(family, request_id\)\)', SRC)
    assert m, "the staging CREATE must carry PRIMARY KEY (family, request_id)"


def test_the_insert_skips_conflicts_and_the_swap_adds_no_second_key():
    assert "ON CONFLICT DO NOTHING" in SRC
    assert "ADD PRIMARY KEY (family, request_id)" not in SRC, "the key exists already; adding it again fails"
    assert "RENAME TO notice_product_links_pkey" in SRC
