"""Civil Service Reform's layout and legibility edits (owner, 2026-10-29).

The menu itself (one layer of topic dropdowns, Databook pages in a new tab) is rendered and
checked in app/tests/Feature/SiteArtifactTest.php; these pin the CSS and the Low-paying intro.
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


CSS = _read("app", "public", "css", "databook-components.css")
SITE = '.ps-site[data-project="civil-service-reform"]'


def test_every_other_row_is_a_pale_blue_grey_token_on_the_site():
    rule = re.search(re.escape(SITE) + r" \.ps-main tbody tr:nth-child\(even of :not\(\.db-fold-more\)\) > \* \{([^}]*)\}", CSS)
    assert rule, "no stripe rule scoped to the site, or it counts a folded row's detail (db-tables.js) and falls out of step"
    assert "var(--db-navy-050)" in rule.group(1), "the stripe is the palest navy token, never a literal"
    assert "tr:nth-child(even of :not(.db-fold-more)):hover > * { background-color: var(--db-navy-100); }" in CSS
    assert "Long lists" not in _read("app", "resources", "views", "civil-service", "_styles.blade.php"), "one stripe rule, not two"


def test_the_band_cannot_scroll_the_page_sideways():
    # .ps-head is 100vw wide, which counts the scrollbar; clip, never hidden (hidden makes a scroll container).
    assert "body:has(.ps-site) { overflow-x: clip; }" in CSS


def test_the_content_keeps_a_right_channel_as_wide_as_the_tools_on_a_desktop_only():
    m = re.search(r"@media \(min-width: 992px\) \{\s*" + re.escape(SITE) + r" \.ps-body \{([^}]*)\}", CSS)
    assert m, "the channel must be desktop-only: on a phone the tools are an overlay"
    assert "padding-right: calc(var(--ps-rail) + var(--db-space-3))" in m.group(1), "the channel is the tools' column plus its gap"


def test_a_documents_tables_are_ruled_wrapping_boxes_with_a_header_row():
    assert re.search(r"\.ps-doc th, \.ps-doc td \{[^}]*border: 1px solid var\(--db-border\)[^}]*overflow-wrap: break-word", CSS)
    assert re.search(r"\.ps-doc thead th \{[^}]*background: var\(--db-bg-secondary\)", CSS)


def test_the_second_menu_row_is_gone():
    assert ".ps-subnav" not in CSS
    assert "ps-subnav" not in _read("app", "resources", "views", "project-site", "_frame.blade.php")


def test_the_low_paying_intro_is_the_owners_sentence():
    view = _read("app", "resources", "views", "civil-service", "low-pay.blade.php")
    text = re.sub(r"\s+", " ", view)
    assert ("See from the City’s own data the size of the City’s low-paying civil service titles, what share of "
            "the workforce holds them, and which agencies employ them.") in text
    assert "plain question" not in text
    assert ">Reset</a>" in text and "Their defaults" not in text, "no one is named any more"


def test_a_threshold_says_what_it_counts_and_follows_the_count_select():
    for page, fid in (("low-pay", "lp-minp"), ("exams", "ex-minp")):
        text = re.sub(r"\s+", " ", _read("app", "resources", "views", "civil-service", f"{page}.blade.php"))
        assert f'for="{fid}">Titles held by at least this many <span data-count-unit>' in text, page
        assert "at least N counted" not in text, page
    select = _read("app", "resources", "views", "partials", "title-staff-select.blade.php")
    assert "[data-count-unit]" in select and "'people' : 'salaried staff'" in select
