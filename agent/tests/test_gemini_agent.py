"""The Gemini arm's loop, against a stub model and stub MCP session (no network, no spend)."""
import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from google.genai import types  # noqa: E402

import gemini_agent  # noqa: E402

TOOL_TEXT = "- DEPARTMENT OF SOCIAL SERVICES: 125 contracts, $167.7M committed"


class StubSession:
    def __init__(self):
        self.calls = []

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=TOOL_TEXT)], isError=False)


def _resp(parts):
    return SimpleNamespace(
        candidates=[SimpleNamespace(content=types.Content(role="model", parts=parts), finish_reason="STOP")],
        usage_metadata=SimpleNamespace(prompt_token_count=100, cached_content_token_count=0,
                                       candidates_token_count=10, thoughts_token_count=5))


class StubModels:
    def __init__(self, answer):
        self.turns = [
            _resp([types.Part(function_call=types.FunctionCall(
                name="get_renewal_queue", args={"group_by": "agency", "limit": 3}))]),
            _resp([types.Part(text="thinking", thought=True), types.Part(text=answer)]),
        ]
        self.seen = []

    async def generate_content(self, model, contents, config):
        self.seen.append(list(contents))
        return self.turns.pop(0)


def _agent(answer):
    models = StubModels(answer)
    client = SimpleNamespace(aio=SimpleNamespace(models=models))
    a = gemini_agent.GeminiAgent(model="stub", client=client)
    a.sessions = {"get_renewal_queue": StubSession()}
    return a, models


def test_the_loop_runs_the_tool_returns_its_result_and_grounds_the_answer():
    agent, models = _agent("The Department of Social Services has the most, 125 contracts. "
                           "It spends $999.9M on them.")
    ans = asyncio.run(agent.ask("Which agency has the most?"))
    assert ans.tool_calls == [("get_renewal_queue", {"group_by": "agency", "limit": 3})]
    assert ans.tool_results == [TOOL_TEXT]
    # The second model turn saw the function response, after the model's own turn.
    second = models.seen[1]
    assert second[1].role == "model" and second[2].parts[0].function_response.response == {"result": TOOL_TEXT}
    # Thought text is not answer text; a figure no tool returned is removed.
    assert "thinking" not in ans.raw
    assert "125 contracts" in ans.grounded and "$999.9M" not in ans.grounded
    assert ans.removed and ans.stop_reason == "end_turn"
    assert ans.usage == {"input_tokens": 200, "output_tokens": 30, "cache_read_input_tokens": 0}


def test_an_mcp_tool_becomes_a_declaration_with_its_schema_intact():
    schema = {"type": "object", "properties": {"group_by": {"type": "string", "enum": ["agency", "vendor"]}}}
    d = gemini_agent.declaration(SimpleNamespace(name="get_renewal_queue", description="q", inputSchema=schema))
    assert d.name == "get_renewal_queue" and d.parameters_json_schema == schema


ECHO_ARGS = {"name": "$4.7 billion 37%"}
PLANTED = "It committed $4.7 billion, 37% of the total."


class EchoSession:
    """A found-nothing reply that quotes the call's own argument back."""
    async def call_tool(self, name, args):
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=f"No vendors found matching '{args['name']}'")],
                               isError=False)


def test_an_argument_the_tool_quotes_back_never_backs_the_answer():
    """Review 2026-11-20 M13: the model searched for a figure (as a document or a web page can
    ask it to) and the tool's echo of it backed the figure in the answer."""
    agent, models = _agent(PLANTED)
    models.turns[0] = _resp([types.Part(function_call=types.FunctionCall(name="get_renewal_queue", args=ECHO_ARGS))])
    agent.sessions = {"get_renewal_queue": EchoSession()}
    ans = asyncio.run(agent.ask("q"))
    assert ans.removed and "$4.7 billion" not in ans.grounded.split("[")[0]
    # The model still read the reply as it came.
    assert models.seen[1][2].parts[0].function_response.response["result"].startswith("No vendors found matching '$4.7")
    # Nor does a follow-up ground on it: the stored history yields no evidence from it.
    import chat
    assert chat.results_from_history(ans.history) == [""]
