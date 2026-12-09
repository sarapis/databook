"""A reload never swaps away Databook's enrichment columns (2026-10-06).

34 tables flagged needs_normalization=false had been BUILT by the normalizer, which
adds "wegov-org-id"/"wegov-org-name". A raw Socrata reload swapped in tables without
them: org-profile stats 500'd and org tabs silently emptied. The swap now refuses
(the live table stays) when the staged replacement lacks a live `wegov-` column.
"""
import asyncio

import data_scheduler as s


class _Conn:
    def __init__(self, live, staged):
        self.cols = {"t": live, "_staging_t": staged}
        self.dropped = []

    async def fetch(self, sql, name):
        return [{"column_name": c} for c in self.cols.get(name, [])]

    async def execute(self, sql, *a):
        if sql.startswith("DROP TABLE"):
            self.dropped.append(sql)


def test_a_swap_that_would_drop_the_org_columns_is_refused_and_the_staging_dropped():
    c = _Conn(["AGENCY", "AMOUNT", "wegov-org-name", "wegov-org-id"], ["AGENCY", "AMOUNT"])
    got = asyncio.run(s._refuse_if_enrichment_lost(c, "t", "_staging_t"))
    assert got["status"] == "fail" and "wegov-org-id" in got["error"] and "wegov-org-name" in got["error"]
    assert c.dropped == ['DROP TABLE IF EXISTS "_staging_t"']


def test_a_column_the_city_drops_still_loads():
    c = _Conn(["AGENCY", "AMOUNT", "OLD CITY COLUMN", "wegov-org-id"], ["AGENCY", "AMOUNT", "wegov-org-id"])
    assert asyncio.run(s._refuse_if_enrichment_lost(c, "t", "_staging_t")) is None


def test_a_first_import_or_a_table_without_enrichment_loads():
    assert asyncio.run(s._refuse_if_enrichment_lost(_Conn([], ["A"]), "t", "_staging_t")) is None
    assert asyncio.run(s._refuse_if_enrichment_lost(_Conn(["A"], ["A"]), "t", "_staging_t")) is None


def test_both_swap_paths_check_before_the_swap():
    src = open(s.__file__, encoding="utf-8").read()
    marker = "refused = await _refuse_if_enrichment_lost(conn, table_name, staging)"
    assert src.count(marker) == 2
    for i in [k for k in range(len(src)) if src.startswith(marker, k)]:
        assert src.index("async with conn.transaction():", i) - i < 600


def test_a_manual_check_routes_by_normalizer_id_like_the_scheduler():
    import os
    api = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    router = open(os.path.join(api, "routers", "data_pipeline.py"), encoding="utf-8").read()
    body = router[router.index("async def _process_single("):]
    body = body[:body.index("_SINGLE_RUNNING.discard")]
    assert "elif ds.get('normalizer_dataset_id'):" in body
    code = "\n".join(l for l in body.splitlines() if not l.lstrip().startswith("#"))
    assert "needs_normalization" not in code, "the ingest path keys on normalizer_dataset_id"
    sched = open(s.__file__, encoding="utf-8").read()
    assert "if not d.get('normalizer_dataset_id')]" in sched      # the scheduler's own rule
