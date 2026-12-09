"""The Claude arm grounds its answer on each tool reply LESS the call's own arguments quoted
back (review 2026-11-22, the rest of 2026-11-20 M13). A fake tool runner, no network.

A reply that does not open with "No " can still quote the model's argument ("Results for
'$4.7 billion': ..."); before the fix the arm passed no arguments to evidence_text, so that
echo backed the very figure the model had typed. Fictional data only."""
import asyncio
import os
import sys
from types import SimpleNamespace

import types

import pytest

# civic_agent is the eval's Claude arm and imports `anthropic`, which CI's service install does not
# have. The test fakes the client anyway (FakeRunner), so a stand-in module is enough to load it:
# the test then RUNS in CI instead of skipping (review 2026-11-23 C6).
# ⚠ The stand-in is taken out of sys.modules again once civic_agent holds it: left there, other
# tests' importorskip("anthropic") would stop skipping (CI, 2026-11-23: test_langfuse_eval ran).
_FAKE = ("anthropic", "anthropic.lib", "anthropic.lib.tools", "anthropic.lib.tools.mcp")
_stood_in = False
try:
    import anthropic  # noqa: F401
except ImportError:
    _stood_in = True
    for name in _FAKE:
        sys.modules[name] = types.ModuleType(name)
    sys.modules["anthropic"].AsyncAnthropic = object
    sys.modules["anthropic.lib.tools.mcp"].async_mcp_tool = lambda *a, **k: None

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
try:
    import civic_agent as ca  # noqa: E402  (mcp is in CI's service install)
finally:
    if _stood_in:
        for name in _FAKE:
            sys.modules.pop(name, None)


class FakeRunner:
    """Two model turns: one tool call, then the answer."""

    def __init__(self, reply, is_error=False):
        self.reply, self.is_error, self.step = reply, is_error, 0
        use = SimpleNamespace(type="tool_use", id="toolu_1", name="search_vendors",
                              input={"query": "$4.7 billion"})
        usage = SimpleNamespace(input_tokens=1, output_tokens=1, cache_read_input_tokens=0)
        self.messages = [
            SimpleNamespace(content=[use], usage=usage, stop_reason="tool_use"),
            SimpleNamespace(content=[SimpleNamespace(type="text", text="Sample Carting was paid $4.7 billion.")],
                            usage=usage, stop_reason="end_turn"),
        ]

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self.step >= len(self.messages):
            raise StopAsyncIteration
        self.step += 1
        return self.messages[self.step - 1]

    async def generate_tool_call_response(self):
        if self.step != 1:
            return None
        return {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1",
                                             "content": self.reply, "is_error": self.is_error}]}


def _ask(reply, is_error=False):
    agent = ca.CivicAgent.__new__(ca.CivicAgent)
    agent.effort, agent.max_iterations, agent.tools = "low", 2, []
    runner = FakeRunner(reply, is_error)
    agent.client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(tool_runner=lambda **kw: runner)))
    return asyncio.run(agent.ask("Who was paid most?"))


def test_a_quoted_echo_of_the_argument_does_not_back_the_figure():
    a = _ask("Results for '$4.7 billion': Sample Carting, paid $12,000.")
    assert "$4.7 billion" not in a.grounded
    assert a.tool_results == ["Results for '$4.7 billion': Sample Carting, paid $12,000."], \
        "the stored reply is unchanged; only the evidence copy drops the echo"


def test_a_figure_the_tool_printed_still_backs_the_answer():
    a = _ask("Sample Carting, paid $4.7 billion in total.")
    assert "$4.7 billion" in a.grounded


def test_a_failed_call_is_not_evidence():
    a = _ask("Sample Carting, paid $4.7 billion in total.", is_error=True)
    assert "$4.7 billion" not in a.grounded
