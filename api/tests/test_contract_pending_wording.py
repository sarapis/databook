"""A contract's pending amendment is described by what it does to the figure (2026-10-07).

PASSPort moves an unregistered amendment's amount to `pending_amount`. The contract page
said "carries $0" for one that moves no money (a term or scope change: 305 contracts on
prod, measured 2026-10-07) and "$-12,000" for one that reduces it (35)."""
import os

VIEW = os.path.join(os.path.dirname(__file__), '..', '..', 'app', 'resources', 'views', 'procurement',
                    'contract_profile.blade.php')


def test_zero_negative_and_positive_pending_amounts_each_read_correctly():
    src = open(VIEW, encoding='utf-8').read()
    block = src[src.index("@if(($contract['pending_amount'] ?? null) !== null)"):]
    block = block[:block.index('@endif')]
    assert "$pend == 0" in block and "'An amendment is awaiting registration; it changes no amount.'" in block
    assert "$pend < 0" in block and "reduces it by $' . number_format(-$pend)" in block
    assert "carries $' . number_format($pend)" in block
    assert 'carries ${{' not in src, 'the raw "$" + number_format(pending_amount) form is back: it prints $0 and $-N'
