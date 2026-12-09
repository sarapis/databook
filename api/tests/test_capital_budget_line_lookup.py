"""/get/capitalbudget/{blcode} looks a budget line up in ONE query per table.

Sentry DATABOOK-API-3B ("N+1 Query", 2026-10-02): it ran one query per spelling of
the line (`AG 0001`, `AG0001`, `AG-0001`, as typed): up to 4 against capitalbudget
and 4 more against capitalcommitmentplan, each a sequential scan. The rule is kept:
the first spelling (in `variants` order) that has rows wins, and only its rows return.
"""
import pytest


def _rows(*lines):
    return {"rows": [{"Budget Line": l, "n": i} for i, l in enumerate(lines)]}


@pytest.mark.asyncio
async def test_one_query_when_capitalbudget_has_the_line(client, mock_select):
    mock_select.return_value = _rows("AG 0001", "AG 0001")
    r = await client.get("/get/capitalbudget/AG0001")
    assert r.status_code == 200
    assert mock_select.await_count == 1, "one query, not one per spelling"
    sql, params = mock_select.await_args.args
    assert "= ANY($1::text[])" in sql and "capitalbudget" in sql
    assert set(params[0]) == {"AG0001", "AG 0001", "AG-0001"}
    assert [x["Budget Line"] for x in r.json()["rows"]] == ["AG 0001", "AG 0001"]


@pytest.mark.asyncio
async def test_the_first_spelling_with_rows_wins_and_only_its_rows_return(client, mock_select):
    # The typed form ('AG-0001') comes first in variants, so it beats 'AG 0001'.
    mock_select.return_value = _rows("AG 0001", "AG-0001", "AG 0001")
    r = await client.get("/get/capitalbudget/AG-0001")
    assert [x["Budget Line"] for x in r.json()["rows"]] == ["AG-0001"]


@pytest.mark.asyncio
async def test_falls_back_to_the_commitment_plan_in_one_more_query(client, mock_select):
    mock_select.side_effect = [{"rows": []}, _rows("AG-0001")]
    r = await client.get("/get/capitalbudget/AG0001")
    assert mock_select.await_count == 2
    assert "capitalcommitmentplan" in mock_select.await_args_list[1].args[0]
    assert [x["Budget Line"] for x in r.json()["rows"]] == ["AG-0001"]


@pytest.mark.asyncio
async def test_nothing_found_is_empty_rows(client, mock_select):
    mock_select.side_effect = [{"rows": []}, {"rows": []}]
    r = await client.get("/get/capitalbudget/ZZ9999")
    assert r.json() == {"rows": []} and mock_select.await_count == 2


def test_both_tables_declare_a_budget_line_index():
    import os
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "data_scheduler.py"), encoding="utf-8").read()
    assert '"capitalbudget": [("idx_capitalbudget_budget_line", \'"Budget Line"\')]' in src
    assert '"capitalcommitmentplan": [("idx_capitalcommitmentplan_budget_line", \'"Budget Line"\')]' in src
