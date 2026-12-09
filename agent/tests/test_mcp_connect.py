"""Opening the agent's MCP servers (Alix's full review 2026-11-10, M20).

A third-party server (govoss.cat) that is down or hangs is skipped, its tools dropped
from the turn; Databook's own server failing still fails the turn; and the handshake
runs inside the turn's deadline, in the main chat and in the site assistant."""
import asyncio
import contextlib
import os
import sys
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import chat  # noqa: E402
import gemini_agent  # noqa: E402
import scope  # noqa: E402
import site_answer  # noqa: E402

DATABOOK = sorted(scope.DATABOOK_TOOLS)
GOVOSS = sorted(scope.GOVOSS_TOOLS)


def _servers(monkeypatch, behaviour):
    """Stub the MCP servers. `behaviour[server]` is "ok", "raise" (connection refused)
    or "hang" (initialize never returns). Records which sessions were closed."""
    monkeypatch.setattr(gemini_agent, "SERVERS", {k: f"stub://{k}" for k in behaviour})
    closed = []

    @contextlib.asynccontextmanager
    async def client(url, headers=None, timeout=None):
        name = url.split("://")[1]
        if behaviour[name] == "raise":
            raise ConnectionError(f"{name} refused")
        try:
            yield (name, None, None)
        finally:
            closed.append(name)

    class Session:
        def __init__(self, read, write):
            self.name = read

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def initialize(self):
            if behaviour[self.name] == "hang":
                await asyncio.sleep(3600)
            if behaviour[self.name] == "slow":
                await asyncio.sleep(0.3)

        async def list_tools(self):
            names = DATABOOK if self.name == "databook" else GOVOSS
            return SimpleNamespace(tools=[SimpleNamespace(name=n, description="", inputSchema=None) for n in names])

    monkeypatch.setattr(gemini_agent, "streamablehttp_client", client)
    monkeypatch.setattr(gemini_agent, "ClientSession", Session)
    return closed


def _enter(agent):
    async def go():
        async with agent:
            return {d.name for d in agent.declarations}, set(agent.allow or ())
    return asyncio.run(asyncio.wait_for(go(), timeout=3))   # a hang fails, never blocks the suite


@pytest.mark.parametrize("fails", ["raise", "hang"])
def test_a_govoss_outage_is_skipped_and_its_allowlisted_tools_are_dropped(monkeypatch, fails):
    monkeypatch.setattr(gemini_agent, "CONNECT_TIMEOUT_S", 0.2, raising=False)
    closed = _servers(monkeypatch, {"databook": "ok", "govoss": fails})
    t0 = time.monotonic()
    offered, allow = _enter(gemini_agent.GeminiAgent(client=object(), allow=scope.TOOLS))
    assert time.monotonic() - t0 < 2, "a hung server must be given up on after CONNECT_TIMEOUT_S"
    assert offered == set(DATABOOK)
    assert not offered & set(GOVOSS) and not allow & set(GOVOSS)
    if fails == "hang":
        assert "govoss" in closed     # the half-open session was unwound


def test_a_databook_outage_still_fails_the_turn(monkeypatch):
    monkeypatch.setattr(gemini_agent, "CONNECT_TIMEOUT_S", 0.2, raising=False)
    _servers(monkeypatch, {"databook": "raise", "govoss": "ok"})
    with pytest.raises(RuntimeError, match="databook"):
        _enter(gemini_agent.GeminiAgent(client=object(), allow=scope.TOOLS))
    _servers(monkeypatch, {"databook": "hang", "govoss": "ok"})
    t0 = time.monotonic()
    with pytest.raises(RuntimeError, match="databook"):
        _enter(gemini_agent.GeminiAgent(client=object(), allow=scope.TOOLS))
    assert time.monotonic() - t0 < 2


def test_with_every_server_up_a_missing_allowlisted_tool_still_stops_the_agent(monkeypatch):
    _servers(monkeypatch, {"databook": "ok", "govoss": "ok"})
    with pytest.raises(RuntimeError, match="not_a_tool"):
        _enter(gemini_agent.GeminiAgent(client=object(), allow=scope.TOOLS | {"not_a_tool"}))


class HangsOnEnter:
    """An agent whose MCP handshake never finishes."""
    deadline = None

    async def __aenter__(self):
        await asyncio.sleep(3600)

    async def __aexit__(self, *exc):
        return False

    def incurred_usd(self):
        return 0.0

    async def ask(self, *a, **k):
        raise AssertionError("never reached")


def test_the_chat_turn_deadline_covers_opening_the_agent():
    eng = chat.ChatEngine(lambda: HangsOnEnter(), model="gemini-3.8-flash", timeout_s=0.1)
    events = []

    async def go():
        return await asyncio.wait_for(eng.turn("q", None, emit=lambda ev: _append(events, ev)), timeout=2)

    ev = asyncio.run(go())
    assert ev["code"] == "timeout" and ev["cost_usd"] == 0.0


async def _append(events, ev):
    events.append(ev)


def test_the_site_assistant_deadline_covers_opening_the_agent(monkeypatch):
    monkeypatch.setenv("ASK_SITE_TOOLS", "on")
    monkeypatch.setattr(site_answer, "TIMEOUT_S", 0.1)
    import gate
    parts = [{"source": {"kind": "document", "title": "Time to hire", "version": 1,
                         "link": "https://databook.nyc/sites/csr/time-to-hire"},
              "text": "The median wait from an exam's close to its list is 350 days."}]
    charge = gate.Charge(9, None, 4, mode="public", project="civil-service-reform",
                         project_name="Civil Service Reform", site_parts=parts)
    assert scope.site_tools(charge.project), "the tool path (an MCP session) is the one under test"

    async def go():
        return await asyncio.wait_for(site_answer.answer("q", charge, "m", agent=HangsOnEnter()), timeout=2)

    out = asyncio.run(go())
    assert out["code"] == "timeout"



# ── both servers open at once (design study 2026-11-20, step 3) ─────────────

def test_the_two_servers_open_together_and_both_close_with_the_agent(monkeypatch):
    closed = _servers(monkeypatch, {"databook": "slow", "govoss": "slow"})
    agent = gemini_agent.GeminiAgent(client=object(), allow=scope.TOOLS)
    t0 = time.monotonic()
    offered, _ = _enter(agent)
    took = time.monotonic() - t0
    assert took < 0.5, f"two 0.3 s handshakes took {took:.2f}s: they ran one after the other"
    assert offered == set(DATABOOK) | set(GOVOSS)
    assert sorted(closed) == ["databook", "govoss"], "each session is left by its own task"
    assert set(agent.timings["connect_ms"]) == {"databook", "govoss"}
    assert all(ms >= 250 for ms in agent.timings["connect_ms"].values())
    assert [d.name for d in agent.declarations][:len(DATABOOK)] == DATABOOK, "Databook's tools first, as before"


def test_a_turn_cut_off_while_the_servers_open_closes_every_half_open_session(monkeypatch):
    closed = _servers(monkeypatch, {"databook": "hang", "govoss": "hang"})
    agent = gemini_agent.GeminiAgent(client=object(), allow=scope.TOOLS)

    async def go():
        with pytest.raises(asyncio.TimeoutError):
            async with asyncio.timeout(0.1):
                async with agent:
                    pass
        return [t for _, t, _ in agent._owners]
    left = asyncio.run(asyncio.wait_for(go(), timeout=3))
    assert left == [] and sorted(closed) == ["databook", "govoss"]


def test_a_lookup_on_a_server_that_went_away_fails_at_once(monkeypatch):
    """The session's own task ended (the server was recreated): the lookup is a tool error
    now, not a wait to the end of the turn."""
    class Never:
        async def call_tool(self, name, args):
            await asyncio.sleep(3600)

    async def go():
        owner = asyncio.create_task(asyncio.sleep(0.05))
        s = gemini_agent._OwnedSession(Never(), owner, "databook")
        t0 = time.monotonic()
        with pytest.raises(ConnectionError, match="went away"):
            await s.call_tool("get_renewal_queue", {})
        return time.monotonic() - t0
    assert asyncio.run(asyncio.wait_for(go(), timeout=2)) < 0.5
