"""/titles' tiles state the explorer's default scope (option from the 2026-11-17 titles review,
entry 5): "291,717 scheduled positions" (every Position Schedule code) sat above the explorer's
161,149 (titles in the City's list); the 130,568 between them are DOE, CUNY and Transit codes."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def test_the_tiles_read_the_explorers_default_scope_never_every_code():
    view = _read("app/resources/views/titles.blade.php")
    tiles = view[view.index("{{-- Summary stats"):view.index("{{-- Popular titles")]
    assert "total_positions" not in tiles and "cnt_titles_pos" not in tiles, "a tile reads the every-code figures again"
    assert "$st['positions']" in tiles and "$st['titles']" in tiles
    ctrl = _read("app/app/Http/Controllers/Titles.php")
    assert "$scope = $filters === ['listed' => '1'] ? $result" in ctrl, "a reader's filters must not move the tiles"
    assert "'scopeTotals' =>" in ctrl
