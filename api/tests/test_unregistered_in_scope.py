"""Contracts in scope with no registered figure are STATED, never claimed absent
(audit 2026-10-20, C5).

The scope note said agreements in approval "are excluded from every total". Their
MONEY is (the loader nulls unregistered amounts, #607), but a contract whose only
records are in approval already has an id, so it was counted among the contracts and
its "Not registered" rows led the Contracts table's default sort (116 on prod). The
renewal-pending rule (owner 2026-10-05) keeps most of them in the queue, so the
scope keeps them; the tile counts them, the table sorts them last, and the note
says what is true.
"""
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))


def _read(rel):
    with io.open(os.path.join(ROOT, rel), encoding='utf-8') as fh:
        return fh.read()


def test_the_stats_count_them_from_the_same_query_as_the_tile():
    oce = _read('api/routers/oce.py')
    stats = oce[oce.index('    async def _stats():'):oce.index('    async def _award_by_start_year():')]
    assert "COUNT(*) FILTER (WHERE {sc.value('c')} IS NULL) as no_figure_count" in stats
    assert '"no_figure_count": int(' in stats


def test_the_contracts_table_sorts_rows_without_a_figure_last_on_every_key():
    oce = _read('api/routers/oce.py')
    block = oce[oce.index('    async def _contracts():'):]
    block = block[:block.index('LIMIT {contract_limit}')]
    assert re.search(r"ORDER BY \(\{sc\.value\('c'\)\} IS NULL\), \{sort_col\}", block)


def test_both_tiles_state_the_count_and_the_note_no_longer_claims_exclusion():
    for v in ('app/resources/views/procurement/digital-reform.blade.php',
              'app/resources/views/procurement/digital-reform-expiring.blade.php'):
        assert "$stats['no_figure_count']" in _read(v), v
    note = _read('app/resources/views/sub/digital-scope-note.blade.php')
    assert 'excluded from every total' not in note, 'the false claim is back'
    assert 'adds nothing to any total' in note
