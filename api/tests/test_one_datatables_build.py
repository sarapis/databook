"""One DataTables on every page: the build sub/head loads (1.10.23), skinned by the design system.

/about/tables loaded a SECOND DataTables (1.13.7) with its Bootstrap 5 skin until 2026-12-01: every
pager button drew twice, a 32px box (the design system's .paginate_button) around Bootstrap's 38px
.page-link, which a reader reported as two stacked button sets of different sizes (page report 16).
Proven by restoring the old includes in admin/datatables: this test fails.
"""
import os
import re

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
VIEWS = os.path.join(ROOT, "app", "resources", "views")


def _views():
    for dp, _, fs in os.walk(VIEWS):
        for f in fs:
            if f.endswith(".blade.php"):
                p = os.path.join(dp, f)
                yield os.path.relpath(p, VIEWS), re.sub(r"\{\{--.*?--\}\}", "", open(p, encoding="utf-8").read(), flags=re.S)


def test_no_view_loads_a_second_datatables_build_or_the_bootstrap_skin():
    n, offenders = 0, []
    for rel, src in _views():
        n += 1
        if rel == "sub/head.blade.php":
            continue
        if re.search(r"jquery\.dataTables(\.min)?\.js|/datatables\.min\.js|dataTables\.bootstrap5|buttons\.bootstrap5", src):
            offenders.append(rel)
    assert n > 300, f"only {n} views: the walk is broken"
    assert offenders == [], f"a page loads its own DataTables or its Bootstrap skin: {offenders}"


def test_the_tables_page_export_is_a_design_system_button():
    src = open(os.path.join(VIEWS, "admin", "datatables.blade.php"), encoding="utf-8").read()
    assert "dom: {button: {tag: 'button', className: 'db-btn db-btn-outline db-btn-sm'}}" in src
    assert "buttons/1.6.5/js/dataTables.buttons.min.js" in src and "buttons/1.6.5/js/buttons.html5.min.js" in src
