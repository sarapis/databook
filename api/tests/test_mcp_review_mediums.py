"""MCP tool fixes from Alix's review of 2026-11-14:
M11 a short agency term matches a WORD in payroll/jobs ("DEP" is in every "DEPT OF");
M12 get_contract_stats with a year resolves ONE agency, as the no-year path does;
M13 the Digital Services org scope unavailable is "not available", never "no agency matches";
M14 a caller's quoted argument, and a found-nothing reply, are never evidence for file_answer."""
import asyncio
import os
import sys

import pytest

if os.environ.get('REQUIRE_MCP') != '1':
    pytest.importorskip('mcp')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, API)
import mcp_server as ms  # noqa: E402


def _fn(name):
    f = getattr(ms, name)
    return getattr(f, "fn", None) or getattr(f, "__wrapped__", None) or f


# ── M11 ──
@pytest.mark.parametrize("term,op", [("DEP", "~*"), ("DOE", "~*"), ("Health", "ILIKE"), ("DCAS", "ILIKE")])
def test_a_short_term_matches_a_word_and_a_long_one_a_substring(term, op):
    sql, val = ms._raw_agency_match(term, 3, '"Agency"')
    assert sql == f'"Agency" {op} $3'
    assert (val == f"%{term}%") if op == "ILIKE" else (val == rf"\m{term}\M")


def test_payroll_and_jobs_take_the_same_rule(monkeypatch):
    async def no_ids(*a, **k):
        return []
    monkeypatch.setattr(ms.agencyalias, "org_ids_for_term", no_ids)
    sql, params, nxt = asyncio.run(ms._org_mapped_agency_condition("DEP", 1, '"Agency Name"'))
    assert sql == '"Agency Name" ~* $1' and params == [r"\mDEP\M"] and nxt == 2

    async def some_ids(*a, **k):
        return [5]
    monkeypatch.setattr(ms.agencyalias, "org_ids_for_term", some_ids)
    sql, params, nxt = asyncio.run(ms._org_mapped_agency_condition("DEP", 1, '"Agency Name"'))
    assert sql == '("Agency Name" ~* $1 OR "wegov-org-id" = ANY($2))' and params == [r"\mDEP\M", [5]]


# ── M12 ──
def _stats(monkeypatch, found):
    seen = []

    async def resolve(term):
        return found
    async def nycha(term):
        return None
    async def q1(sql, *p):
        seen.append((sql, p))
        return {"n": 1, "n_committed": 1, "committed": 10.0, "n_master": 0, "limits": None,
                "n_pending": 0, "pending": None, "avg": 10.0}
    async def q(sql, *p):
        seen.append((sql, p))
        return []
    monkeypatch.setattr(ms, "_resolve_procurement_agency", resolve)
    monkeypatch.setattr(ms, "_nycha_note", nycha)
    monkeypatch.setattr(ms, "query_one", q1)
    monkeypatch.setattr(ms, "query", q)
    out = asyncio.run(_fn("get_contract_stats")(agency="Health", fiscal_year=2025))
    return out, seen


def test_a_year_and_an_ambiguous_agency_asks_which_instead_of_summing(monkeypatch):
    out, seen = _stats(monkeypatch, [{"org_id": 1, "label": "Health and Mental Hygiene", "spellings": ["DOHMH"]},
                                     {"org_id": 2, "label": "NYC Health + Hospitals", "spellings": ["H+H"]}])
    assert "matches 2 agencies" in out and seen == []


def test_a_year_and_one_agency_filters_on_its_spellings_and_names_it(monkeypatch):
    out, seen = _stats(monkeypatch, [{"org_id": 1, "label": "Health and Mental Hygiene",
                                      "spellings": ["DEPT OF HEALTH AND MENTAL HYGIENE"]}])
    assert "Contract Statistics: Health and Mental Hygiene, contracts starting in FY2025" in out
    assert seen and all("c.agency = ANY($1)" in sql and p[0] == ["DEPT OF HEALTH AND MENTAL HYGIENE"]
                        for sql, p in seen)
    assert all("ILIKE" not in sql for sql, _ in seen)


# ── M13 ──
def test_an_unreadable_scope_is_not_available_never_no_match(monkeypatch):
    async def down(path, **k):
        return None
    monkeypatch.setattr(ms, "_ds_get", down)
    assert asyncio.run(ms._ds_resolve_org("Sanitation")) is None
    out = asyncio.run(_fn("get_agency_digital_profile")(agency="Sanitation"))
    assert out == ms._DS_UNAVAILABLE


# ── M14 ──
def test_a_quoted_echo_of_an_argument_is_not_evidence():
    t = ms.without_echoes("Vendors matching '987654321': none with contracts", (), {"name": "987654321"})
    assert "987654321" not in t


def test_a_found_nothing_reply_is_not_evidence():
    assert ms.without_echoes("No notices found for organization ID 987654321", (), {"org_id": 987654321}) == ""


def test_a_figure_the_tool_read_stays_evidence():
    t = "Committed: $7,180.8M across 1,158 contracts for agency '858'."
    assert "7,180.8" in ms.without_echoes(t, (), {"agency": "858"}) and "1,158" in ms.without_echoes(t, (), {})
