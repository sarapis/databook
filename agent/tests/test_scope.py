"""The Ask Databook scope: only allowlisted tools reach the model, a missing one
stops the agent, and the scoped prompt names no tool it does not offer."""
import asyncio
import contextlib
import os
import re
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import gemini_agent  # noqa: E402
import scope  # noqa: E402

LISTED = {
    "databook": sorted(scope.DATABOOK_TOOLS | {"search_capital_projects", "search_contracts", "get_contract_stats"}),
    "govoss": sorted(scope.GOVOSS_TOOLS),
}


def _servers(monkeypatch, listed):
    """Stub both MCP servers: each lists the tool names given for it."""
    monkeypatch.setattr(gemini_agent, "SERVERS", {k: f"stub://{k}" for k in listed})

    @contextlib.asynccontextmanager
    async def client(url, headers=None, timeout=None):
        yield (url, None, None)

    class Session:
        def __init__(self, read, write):
            self.names = listed[read.split("://")[1]]

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def initialize(self):
            pass

        async def list_tools(self):
            return SimpleNamespace(tools=[SimpleNamespace(name=n, description="", inputSchema=None)
                                          for n in self.names])

    monkeypatch.setattr(gemini_agent, "streamablehttp_client", client)
    monkeypatch.setattr(gemini_agent, "ClientSession", Session)


def _enter(agent):
    async def go():
        async with agent:
            return {d.name for d in agent.declarations}
    return asyncio.run(go())


def test_only_allowlisted_tools_are_offered_to_the_model(monkeypatch):
    _servers(monkeypatch, LISTED)
    offered = _enter(gemini_agent.GeminiAgent(client=object(), allow=scope.TOOLS, system=scope.SYSTEM_DS))
    assert offered == set(scope.TOOLS)
    assert not offered & {"search_capital_projects", "search_contracts", "get_contract_stats"}


def test_without_an_allowlist_every_listed_tool_is_offered(monkeypatch):
    _servers(monkeypatch, LISTED)
    assert _enter(gemini_agent.GeminiAgent(client=object())) == set(LISTED["databook"]) | set(LISTED["govoss"])


def test_an_allowlisted_tool_no_server_offers_stops_the_agent(monkeypatch):
    _servers(monkeypatch, {"databook": sorted(scope.DATABOOK_TOOLS - {"get_renewal_queue"}),
                           "govoss": LISTED["govoss"]})
    try:
        _enter(gemini_agent.GeminiAgent(client=object(), allow=scope.TOOLS))
    except RuntimeError as e:
        assert "get_renewal_queue" in str(e)
    else:
        raise AssertionError("a missing allowlisted tool must stop the agent, not drop out silently")


def test_the_scoped_prompt_names_no_tool_it_does_not_offer():
    named = set(re.findall(r"\b(?:get|search|find|list)_[a-z_]+\b", scope.SYSTEM_DS))
    assert named and named <= scope.TOOLS, named - scope.TOOLS
    assert "Scope:" in scope.SYSTEM_DS


def test_cost_is_priced_from_list_prices_and_charges_cached_input_in_full():
    usage = {"input_tokens": 600_000, "cache_read_input_tokens": 400_000, "output_tokens": 100_000}
    inp, out = gemini_agent.PRICES["gemini-3.8-flash"]
    assert gemini_agent.cost_usd("gemini-3.8-flash", usage) == inp * 1.0 + out * 0.1
    assert gemini_agent.cost_usd("an-unpriced-model", usage) is None


def test_an_unpriced_model_is_charged_at_the_highest_rates_on_file_and_logged(caplog):
    """Review 2026-11-10 L11: an unpriced model's turn was settled at $0 (cost None),
    so its spend escaped the daily ceiling. It is charged high, and said loudly."""
    usage = {"input_tokens": 1_000_000, "cache_read_input_tokens": 0, "output_tokens": 1_000_000}
    hi = (max(p[0] for p in gemini_agent.PRICES.values()), max(p[1] for p in gemini_agent.PRICES.values()))
    gemini_agent._unpriced_logged.discard("gemini-9-unknown")
    with caplog.at_level("ERROR", logger="ask"):
        assert gemini_agent.charged_usd("gemini-9-unknown", usage) == pytest.approx(hi[0] + hi[1])
        gemini_agent.charged_usd("gemini-9-unknown", usage)
    errors = [r for r in caplog.records if "gemini-9-unknown" in r.getMessage() and r.levelname == "ERROR"]
    assert len(errors) == 1, "loud, once per model"
    assert gemini_agent.charged_usd("gemini-3.8-flash", usage) == gemini_agent.cost_usd("gemini-3.8-flash", usage)
    agent = gemini_agent.GeminiAgent.__new__(gemini_agent.GeminiAgent)
    agent.model, agent._turn_usage = "gemini-9-unknown", dict(usage)
    assert agent.incurred_usd() == pytest.approx(hi[0] + hi[1])     # was None: settled as $0


def test_the_chat_is_told_where_adopters_come_from_and_to_name_contract_ids():
    """2026-10-12 eval: X04 lost its adopter count (search_entries' compact records carry
    none; catalogue_count is catalogues, not adopters), and Q13 listed contracts without ids."""
    import common
    import scope
    flat = " ".join(common.SYSTEM.split())
    assert "adopters and licence come from get_entry" in flat
    assert "catalogue_count is how many government catalogues list the entry" in flat
    for system in (scope.SYSTEM_DS, scope.SYSTEM_PROCUREMENT):
        assert "give its id as the tool prints it" in " ".join(system.split())
