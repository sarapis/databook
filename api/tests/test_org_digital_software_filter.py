"""The org Digital tab's "Software and services seen running" table (owner, 2026-11-04):
a jump link in the page's section nav, and a Kind filter that can show open source.

Open source is TWO component kinds (WebEstateLabels: oss-library, oss-platform), so the
filter offers one choice matching both. The table is often too short to page, and
db-tables.js turns DataTables' searching off on such a table, which would make any
column filter silently do nothing: `data-db-searchable` keeps it on."""
import os
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
VIEW = os.path.join(ROOT, "app", "resources", "views", "org_digital_services.blade.php")
TABLES = os.path.join(ROOT, "app", "public", "js", "db-tables.js")
LABELS = os.path.join(ROOT, "app", "app", "Custom", "WebEstateLabels.php")


def _read(p):
    return open(p, encoding="utf-8").read()


def test_the_section_nav_jumps_to_the_software_table():
    v = _read(VIEW)
    nav = v[v.index('<nav class="ds-jump"'):v.index("</nav>", v.index('<nav class="ds-jump"'))]
    assert '<a href="#s-software">Software and services</a>' in nav
    assert '<h4 class="db-section-title" id="s-software">Software and services seen running</h4>' in v
    # shown only when the table is: a link to an absent anchor goes nowhere
    assert "@if (!empty($estate['components']))<a href=\"#s-software\">" in nav


def test_the_kind_filter_offers_open_source_as_one_choice():
    v = _read(VIEW)
    assert re.search(r'<table class="db-table db-dt" id="ds-t-software"[^>]*\bdata-db-searchable\b', v)
    js = v[v.index("getElementById('ds-t-software')"):]
    assert "DBTable.columnFilters(" in js and "columns: [1]" in js and "labels: {1: 'Kind'}" in js
    assert '<option value="Open-source">' in js
    # the choice's substring matches exactly the two open-source labels, nothing else
    labels = dict(re.findall(r"'([a-z-]+)' => '([^']+)'", _read(LABELS)[_read(LABELS).index("COMPONENT_KIND"):]))
    oss = sorted(l for l in labels.values() if "Open-source" in l)
    assert oss == ["Open-source library", "Open-source platform"], labels


def test_a_short_table_can_still_be_filtered():
    t = _read(TABLES)
    assert "searching: paged || this.hasAttribute('data-db-searchable')," in t
