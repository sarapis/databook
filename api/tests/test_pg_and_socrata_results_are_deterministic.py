"""Every paginated, capped or top-N POSTGRES query, and every live Socrata tab,
ends its ORDER BY in a unique key (the lake's twin is
test_lake_results_are_deterministic.py).

Tied rows come back in whatever order the plan produces, so OFFSET pages repeat
or skip a row and a capped list keeps different rows on different runs.
Measured 2026-10-02 on the live Socrata API: two identical restaurant-inspection
requests for Brooklyn CD 2 returned different sets of 1,000 rows; with `:id`
appended, every repeat agreed.

The key, in order of preference:
- a declared PRIMARY KEY (`id`, `name_key`, `nycha_vendor_name`, ...);
- the GROUP BY key, for a rollup;
- `ctid` for a pipeline table with no declared key. It is unique per physical
  row by construction; it changes only when a row is rewritten, and pipeline
  tables are replaced whole (DROP + RENAME), not updated.
- In a derived subquery, which has no ctid, the subquery's own key:
  `contract_id` for the one-row-per-contract digital scope.
"""
import importlib.util
import os
import re

import pytest

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(path):
    """The source with comment lines removed, so an explanation cannot satisfy a check."""
    src = open(os.path.join(API, path), encoding="utf-8").read()
    return "\n".join(l for l in src.split("\n") if not l.lstrip().startswith("#"))


def _scope(path, name):
    """One top-level function's or class's source, comments stripped."""
    src = _src(path)
    m = re.search(rf"^(?:async def|def|class) {name}\b", src, re.M)
    assert m, f"{path}: {name} not found"
    body = src[m.start():]
    end = re.search(r"\n(?=[^\s)])", body[1:])  # the next top-level statement
    return body[:end.start() + 1] if end else body


# (file, top-level function or class, the ORDER BY text that must appear, its tie-break, count)
PINS = [
    # main.py
    ("main.py", "get_org_capital_projects_via_text", "ctid AS row_key", "ctid AS row_key", 1),
    ("main.py", "get_org_capital_projects_via_text",
     "coalesce(c.planned_commit_usd, 0) DESC,\n                 coalesce(c.pid, r.pid), c.row_key\n        LIMIT 10000",
     "coalesce(c.pid, r.pid), c.row_key", 1),
    ("main.py", "get_org_current_capital_plan", "ELSE 0 END DESC, ctid\n        LIMIT 10000", ", ctid", 1),
    ("main.py", "organization_civillist_aggregated", 'GROUP BY "TITLE CODE", "CALENDAR YEAR" ORDER BY sum DESC, title LIMIT 10', ", title", 1),
    ("main.py", "organization_future_news", r'ORDER BY \"StartDate\" DESC, ctid LIMIT 9', ", ctid", 1),
    ("main.py", "organization_future_events", r'ORDER BY \"EventDate\" DESC, ctid LIMIT 9', ", ctid", 1),
    ("main.py", "get_subdataset_related_to_civil_title", "ORDER BY {}, ctid LIMIT {}", ", ctid", 1),
    ("main.py", "get_subdataset_by_administrative_district",
     'order_clause = (order_clause + ", ctid") if order_clause else " ORDER BY ctid"', ' + ", ctid"', 1),
    ("main.py", "get_all_future_news", "order by start_date_parsed DESC, ctid LIMIT 9", ", ctid", 1),
    ("main.py", "get_all_future_events", "ORDER BY event_date_parsed, ctid LIMIT 9", ", ctid", 1),
    # the org profile's paged tabs (test_org_notice_tabs_are_paged.py)
    ("main.py", "_org_notice_page", "ORDER BY {} DESC NULLS LAST, ctid LIMIT {} OFFSET {}", ", ctid", 1),
    ("main.py", "get_subdataset_related_to_organization", "order = _ORG_SECTION_ORDER.get(tbl, '') + 'ctid'", "+ 'ctid'", 1),
    ("main.py", "get_future_auctions", 'ORDER BY "Auction Ends", ctid LIMIT 3', ", ctid", 1),
    ("main.py", "get_ingestion_log", "ORDER BY ingested_at DESC, id DESC LIMIT $2", ", id DESC", 1),
    ("main.py", "get_ingestion_log", "ORDER BY ingested_at DESC, id DESC LIMIT $1", ", id DESC", 1),
    ("main.py", "get_school_stats", 'ORDER BY "Year" DESC, ctid LIMIT 1', ", ctid", 1),
    # routers/oce.py
    ("routers/oce.py", "list_vendors", "ORDER BY {sql_sort} {sql_order}, v.ctid\n", ", v.ctid", 1),
    ("routers/oce.py", "_notices_for_epins", "ORDER BY start_date_parsed DESC NULLS LAST, ctid\n            LIMIT 25", ", ctid", 1),
    ("routers/oce.py", "_passport_profile", "(address1 IS NOT NULL) DESC, ctid\n           LIMIT 1", ", ctid", 1),
    ("routers/oce.py", "_passport_profile", "ORDER BY eval_date DESC NULLS LAST, ctid\n            LIMIT {_EVAL_DETAIL_LIMIT}", ", ctid", 1),
    ("routers/oce.py", "_passport_profile", "ORDER BY relationship, related_entity_name, ctid\n", ", ctid", 1),
    ("routers/oce.py", "_passport_profile", "ORDER BY (to_date = 'Present') DESC, type, other_name, ctid\n", ", ctid", 1),
    ("routers/oce.py", "_doing_business_profile", "p.full_name, p.ctid", ", p.ctid", 1),
    ("routers/oce.py", "list_contracts", "ORDER BY {sql_sort} {sql_order} NULLS LAST, contract_key\n        LIMIT", ", contract_key", 1),
    ("routers/oce.py", "export_contracts", "ORDER BY {sql_sort} {sql_order} NULLS LAST, contract_key LIMIT 50000", ", contract_key", 1),
    ("routers/oce.py", "list_solicitations", "ORDER BY {sql_sort} {sql_order} NULLS LAST, ctid\n        LIMIT", ", ctid", 1),
    ("routers/oce.py", "get_contract", "ORDER BY eval_date DESC NULLS LAST, ctid LIMIT 25", ", ctid", 1),
    ("routers/oce.py", "get_solicitation", "ORDER BY start_date_parsed DESC NULLS LAST, ctid\n                LIMIT 25", ", ctid", 1),
    ("routers/oce.py", "digital_reform_search", "ORDER BY family, slug LIMIT $2", ", slug", 1),
    ("routers/oce.py", "digital_reform_search", "GROUP BY c.vendor_name ORDER BY count(*) DESC, c.vendor_name LIMIT $2", ", c.vendor_name", 1),
    ("routers/oce.py", "digital_reform_search", "GROUP BY c.agency ORDER BY count(*) DESC, c.agency LIMIT $2", ", c.agency", 1),
    ("routers/oce.py", "digital_reform_search",
     "coalesce(c.current_amount, c.award_amount) DESC NULLS LAST, c.contract_id\n                LIMIT $2", ", c.contract_id", 1),
    ("routers/oce.py", "get_digital_vendors", "ORDER BY {sort_col} {order_dir}, c.vendor_name, vendor_id\n", ", c.vendor_name, vendor_id", 1),
    ("routers/oce.py", "get_digital_contracts", "ORDER BY {sort_col} {order_dir} NULLS LAST, c.contract_id, v.ctid\n",
     ", c.contract_id, v.ctid", 1),
    ("routers/oce.py", "get_digital_charts", "ORDER BY total DESC, c.agency\n        LIMIT 8", ", c.agency", 1),
    ("routers/oce.py", "get_digital_reform_all", "GROUP BY c.agency ORDER BY total DESC, c.agency LIMIT 8", ", c.agency", 1),
    # The agency charts are capped in Python after an org merge; a stable sort on
    # the total alone keeps the SQL's arbitrary order among equal totals.
    ("routers/oce.py", "get_digital_charts",
     "agency_rows.sort(key=lambda r: (-float(r.get('total') or 0), str(r.get('agency') or '')))",
     ", str(r.get('agency') or '')", 1),
    ("routers/oce.py", "get_digital_reform_all",
     "ag_rows.sort(key=lambda r: (-float(r.get('total') or 0), str(r.get('agency') or '')))",
     ", str(r.get('agency') or '')", 1),
    # routers/search.py — each arm of the federated search is a top-N
    ("routers/search.py", "_orgs", "rnk DESC NULLS LAST, length(name), id\n        LIMIT $4", ", id", 1),
    # 2026-10-27: titles are one row per code (DISTINCT ON "Title Code"), so the code is the
    # key; contracts are one row per contract (contractgrain), so its contract_key is.
    ("routers/search.py", "_titles", "rnk DESC NULLS LAST, code\n", ", code", 1),
    ("routers/search.py", "_contracts", "rnk DESC NULLS LAST, c.contract_key\n", ", c.contract_key", 1),
    ("routers/search.py", "_solicitations", "rnk DESC NULLS LAST, solicitations.ctid\n", ", solicitations.ctid", 1),
    # schoollocations is read through a SELECT DISTINCT * subquery, which has no
    # ctid: every selected column is the key (rows equal in all of them render identically).
    ("routers/search.py", "_schools", "rnk DESC NULLS LAST, code, name, typ\n", ", code, name, typ", 1),
    ("routers/search.py", "_projects", "DESC NULLS LAST, capitalprojectslist.ctid) AS ord", ", capitalprojectslist.ctid", 1),
    ("routers/search.py", "_facilities", "ORDER BY (facname ILIKE $3) DESC, facname, uid\n", ", uid", 1),
    ("routers/search.py", "_notices", "start_date_parsed DESC NULLS LAST, crol.ctid\n", ", crol.ctid", 1),
    # routers/public_v1.py
    ("routers/public_v1.py", "orgs_search", "length(name) ASC, id\n        LIMIT $4", ", id", 1),
    ("routers/public_v1.py", "org_summary", "ORDER BY total DESC, vendor_name LIMIT 5", ", vendor_name", 1),
    ("routers/public_v1.py", "org_summary", 'ORDER BY {solicitationscope.sql_date(\'"Release Date"\')} DESC NULLS LAST, ctid LIMIT 5', ", ctid", 1),
    # routers/capital.py
    ("routers/capital.py", "_council_awards", 'c."Sponsor", c.ctid \'', ", c.ctid", 1),
    # routers/data_pipeline.py
    ("routers/data_pipeline.py", "data_health", "ORDER BY l.ingested_at DESC, l.id DESC LIMIT 1", ", l.id DESC", 1),
    ("routers/data_pipeline.py", "list_unmapped", "ORDER BY first_seen_at DESC, id DESC LIMIT ${idx}", ", id DESC", 1),
    ("routers/data_pipeline.py", "_build_briefing",
     "ORDER BY TO_DATE(SPLIT_PART(\"EventDate\", ' ', 1), 'MM/DD/YYYY'), ctid\n                   LIMIT 200", ", ctid", 1),
    ("routers/data_pipeline.py", "_build_briefing",
     "ORDER BY TO_DATE(SPLIT_PART(\"StartDate\", ' ', 1), 'MM/DD/YYYY') DESC, ctid\n                   LIMIT 15", ", ctid", 1),
    ("routers/data_pipeline.py", "_build_briefing", "award_amount DESC NULLS LAST, ctid\n                   LIMIT 15", ", ctid", 1),
    ("routers/data_pipeline.py", "_build_briefing", 'ORDER BY {solicitationscope.sql_date(\'"Due Date"\')} ASC NULLS LAST, ctid\n', ", ctid", 1),
    ("routers/data_pipeline.py", "_build_briefing", 'ORDER BY "Posting Date" DESC, ctid\n', ", ctid", 1),
    ("routers/data_pipeline.py", "_build_briefing",
     "ORDER BY TO_DATE(SPLIT_PART(\"StartDate\", ' ', 1), 'MM/DD/YYYY') DESC, ctid\n                   LIMIT 10", ", ctid", 1),
    ("routers/data_pipeline.py", "_build_briefing", "ORDER BY v.award_amount DESC NULLS LAST, v.ctid\n", ", v.ctid", 1),
    ("routers/data_pipeline.py", "_build_briefing", 'ORDER BY "TASK_END_DATE", ctid\n', ", ctid", 1),
    ("routers/data_pipeline.py", "_brief_agency",
     'ORDER BY start_date_parsed DESC, "RequestID" DESC\n', ', "RequestID" DESC', 1),
    # modules — the admin review queues and the contributor pages
    ("modules/annotate.py", "opinions_for_review", "award_amount) DESC NULLS LAST, ctid\n", ", ctid", 1),
    ("modules/annotate.py", "opinions_for_review", "ORDER BY s.created_at DESC, s.id DESC LIMIT $1", ", s.id DESC", 1),
    ("modules/annotate.py", "mine", "ORDER BY created_at DESC, id DESC LIMIT $2", ", id DESC", 1),
    # NYCHA and org vendors: the standard match queue, tie-broken on each source's key (its seed's key)
    ("modules/reviewqueue.py", "MatchQueue", "ORDER BY {self.order_by}, {self.key_col}\n", ", {self.key_col}", 1),
    ("modules/reviewqueue.py", "ProgramNameQueue", "ORDER BY total_value DESC, name_key\n", ", name_key", 1),
    ("modules/reviewqueue.py", "LicenseReplacementQueue",
     '" ORDER BY publisher, product_line, candidate, tier"', ", candidate, tier", 1),
    ("modules/reviewqueue.py", "ContractAnnotationQueue", "award_amount) DESC NULLS LAST, ctid\n", ", ctid", 1),
    ("modules/reviewqueue.py", "ContractAnnotationQueue", "(s.status = 'pending') DESC, s.created_at, s.id\n", ", s.id", 1),
]


@pytest.mark.parametrize("path,scope,needle,tiebreak,count", PINS,
                         ids=[f"{i:02d}-{p[0]}::{p[1]}::{p[3].strip(', ')}" for i, p in enumerate(PINS)])
def test_the_query_breaks_ties_on_a_unique_key(path, scope, needle, tiebreak, count):
    assert tiebreak in needle
    body = _scope(path, scope)
    assert body.count(needle) == count, f"{path} {scope}: expected {needle!r}"


def test_the_district_tie_break_skips_the_deduplicated_sources():
    """`SELECT DISTINCT *` subqueries (schoollocations) have no ctid; ordering one by
    it would be an error on every paginated request for that table."""
    body = _scope("main.py", "get_subdataset_by_administrative_district")
    assert "if page_clause and not sourcedupes.is_duplicated(tbl):" in body
    # The tie-break is decided before any of the five SQL shapes is built.
    assert body.index("is_duplicated(tbl)") < body.index("_CD_BOROUGH_FORMAT_TABLES")


def _opendata():
    spec = importlib.util.spec_from_file_location("opendata_tb", os.path.join(API, "modules", "opendata.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_every_live_socrata_tab_breaks_ties_on_the_row_id():
    """`:id` is Socrata's system row id, unique per row. Up to 25 DOB job filings
    shared the date at the 1,000-row cut in one district (measured 2026-10-02)."""
    od = _opendata()
    for key, d in od.DATASETS.items():
        assert od.rows_params(key, "x = 'y'")["$order"] == f"{d['order']} DESC,:id", key


def test_the_civillist_title_tab_breaks_ties_and_has_the_index_that_makes_it_cheap():
    """Measured on prod 2026-10-02, title 70210 (284,886 rows): `ORDER BY "wegov-org-id",
    ctid LIMIT 10000` took 2,350 ms (sort of every row) until idx_civillist_title_org
    existed, then 442 ms. The tie-break needs the index: pin both."""
    src = open(os.path.join(API, "main.py"), encoding="utf-8").read()
    code = "\n".join(l for l in src.split("\n") if not l.lstrip().startswith("#"))
    fn = code[code.index("async def get_subdataset_related_to_civil_title("):]
    fn = fn[:fn.index("\n@app", 1)]
    # 2026-10-21 (test_title_page.py): the order leads with "CALENDAR YEAR" DESC so the
    # cap drops the oldest years; 70210 measured 440 ms on prod with the same index.
    assert 'civillist WHERE "TITLE CODE"=$1 ' in fn
    assert 'ORDER BY "CALENDAR YEAR" DESC, "wegov-org-id", ctid LIMIT {}' in fn
    sched = open(os.path.join(API, "data_scheduler.py"), encoding="utf-8").read()
    assert '("idx_civillist_title_org", \'"TITLE CODE", "wegov-org-id"\')' in sched
