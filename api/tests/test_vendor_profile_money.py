"""The vendor profile's money follows the citywide rule (2026-10-05).

It summed `award_amount`: the ORIGINAL award, $0 where a contract's current row is
an amendment, with unregistered rows counted as awarded. Over 7,300 vendors, 3,237
figures moved (233 from $0) when it took the citywide list's own numbers.
"""
import os

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
OCE = os.path.join(ROOT, 'api', 'routers', 'oce.py')
VIEW = os.path.join(ROOT, 'app', 'resources', 'views', 'procurement', 'vendor_profile.blade.php')


def _get_vendor():
    src = open(OCE, encoding='utf-8').read()
    start = src.index('async def get_vendor(')
    return src[start:src.index('\n@router.', start)]


def test_the_profile_totals_are_the_citywide_lists_money_columns():
    body = _get_vendor()
    assert "contractgrain.money_columns(contractkind.sql_is_master('contract_id'))" in body
    assert "contractgrain.current_sql('WHERE vendor_name = $1')" in body
    assert "awarded = float(money.get('committed')" in body


def test_no_total_or_row_value_is_read_from_the_award_alone():
    body = _get_vendor()
    code = "\n".join(l for l in body.splitlines() if not l.lstrip().startswith("#"))
    assert "float(c.get('award_amount')" not in code
    assert "amount=value" in code, "Used % must divide by the contract's value"


def test_unregistered_rows_are_in_approval_never_committed():
    body = _get_vendor()
    assert "c['amount_kind'] = 'in_approval'" in body
    assert '"in_approval":' in body


def test_the_view_prints_the_value_and_never_zero_for_a_missing_one():
    view = open(VIEW, encoding='utf-8').read()
    assert "$c['award_amount']" not in view
    assert "Not recorded" in view and "$c['value']" in view
    assert "$spend['in_approval']" in view
