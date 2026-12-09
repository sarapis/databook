"""Page text runs the width of its column, and card grids divide their cards evenly (owner,
2026-11-17, a design review of the titles pages and the pages an agency user commented on).

Before: lead sentences, page descriptions and project-site prose were capped at 60rem, 90ch,
72ch and 70ch, so on a 1440px screen they stopped about halfway across, above tables and cards
that ran the full width. Card grids used auto-fill, which at 1440px left 5 + 1 tool cards,
5 + 3 popular titles, and a fifth figure tile alone under a 4-column strip."""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding='utf-8') as fh:
        return fh.read()


def _rule(css, selector):
    m = re.search(re.escape(selector) + r'\s*\{([^}]*)\}', css)
    assert m, f'no rule for {selector}'
    return m.group(1)


def test_page_text_runs_its_columns_width():
    css = _read('app/public/css/databook-components.css')
    assert 'max-width' not in _rule(css, '.db-tab-lead')
    assert 'max-width: none' in _rule(css, '.ps-prose')
    assert 'max-width: none' in _rule(css, '.db-page-head p.db-page-head-desc')
    titles = _read('app/resources/views/titles.blade.php')
    assert not re.search(r'id="titles-intro"[^>]*max-width', titles), 'the /titles intro is capped inline again'


def test_card_grids_divide_their_cards_evenly():
    titles = _read('app/resources/views/titles.blade.php')
    assert 'repeat(4, minmax(0, 1fr))' in _rule(titles, '.titles-popular-grid'), '8 popular titles in rows of 4'
    assert 'repeat(3, minmax(0, 1fr))' in _rule(titles, '.titles-tools'), '6 tools in rows of 3'
    ov = _read('app/resources/views/titleoverview.blade.php')
    assert 'grid-auto-flow: column' in _rule(ov, '.tov-strip'), '4 or 5 figures share one row'
    assert 'grid-column: 1 / -1' in _rule(ov, '.tov-grid > .tov-panel:last-child:nth-child(odd)'), \
        'an odd last panel takes the full row'


def test_a_title_tabs_dataset_block_shares_the_tabs_left_edge():
    # Measured on prod 2026-11-17: the lead at 32px, the dataset text at 35px, its table at 44px.
    sect = _read('app/resources/views/titlesection.blade.php')
    assert '.map_right > #data_container { padding-left: 0; padding-right: 0; }' in sect
    assert '.organization_data p { width: auto; }' in sect


def test_a_closed_exam_offers_no_apply_button_and_no_card_is_untitled():
    js = _read('app/resources/views/titleexams.blade.php')
    assert "(isActive || isUpcoming) ? '<a class=\"db-btn db-btn-primary" in js
    assert "'Untitled')" not in js.replace("?? 'Untitled')", ''), 'a notice window falls back to the title name'
