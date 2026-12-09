"""The org profile does not fetch the agency procurement summary for a tile it no
longer renders (2026-10-05: the fetch wrote into #procurement_* elements that no
view on the page has, one wasted api call per org page load)."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))


def test_the_org_page_neither_fetches_nor_passes_the_dead_summary():
    view = open(os.path.join(ROOT, "app/resources/views/organization.blade.php"), encoding="utf-8").read()
    ctrl = open(os.path.join(ROOT, "app/app/Http/Controllers/Organizations.php"), encoding="utf-8").read()
    assert "procurementSummaryUrl" not in view and "'procurementSummaryUrl' =>" not in ctrl
    assert "#procurement_awarded" not in view
