"""Data tables beside an answer (phase C): only the Databook server's, checked
field by field, and never anything the model wrote."""
import asyncio
import json
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from google.genai import types  # noqa: E402

import artifacts  # noqa: E402
import chat  # noqa: E402
import gemini_agent  # noqa: E402
import scope  # noqa: E402

TEXT = "- DEPARTMENT OF SANITATION: paid $1.8M all years"


def table(**kw):
    t = {"kind": "table", "id": "product_family_microsoft", "title": "Microsoft: paid by agency",
         "columns": [{"key": "agency", "label": "Agency", "format": "link", "href_key": "tab_url"},
                     {"key": "paid", "label": "Paid, all years", "format": "money"}],
         "rows": [{"agency": "Department of Sanitation", "agency__text": "Department of Sanitation",
                   "tab_url": "https://databook.nyc/o/2-dsny/digital", "paid": 1800000, "paid__text": "$1.8M",
                   "_highlight": True}],
         "tiles": [{"label": "City paid, FY2026", "value": 394800000, "text": "$394.8M"}],
         "total_rows": 39, "source_url": "https://databook.nyc/research/digital-reform/products/microsoft",
         "note": "Orders are credited to the agency that placed them."}
    t.update(kw)
    return t


def result(*tables, error=False):
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=TEXT)], isError=error,
                           structuredContent={"result": TEXT, "artifacts": list(tables)})


def test_a_well_formed_table_passes_with_only_the_fields_it_names():
    t = table(extra="dropped", rows=[{**table()["rows"][0], "secret": "x", "<script>": 1}])
    out, = artifacts.from_result(result(t), "get_product_family")
    assert out["tool"] == "get_product_family" and out["total_rows"] == 39
    assert set(out) == {"kind", "tool", "id", "title", "columns", "rows", "tiles", "total_rows", "source_url", "note"}
    assert set(out["rows"][0]) == {"agency", "agency__text", "tab_url", "paid", "paid__text", "_highlight"}
    assert out["tiles"] == [{"label": "City paid, FY2026", "text": "$394.8M"}]


def test_links_go_only_to_databook_and_bad_shapes_are_dropped_whole():
    row = {**table()["rows"][0], "tab_url": "javascript:alert(1)"}
    out, = artifacts.from_result(result(table(rows=[row], source_url="https://evil.example/")), "t")
    assert out["rows"][0]["tab_url"] == "" and out["source_url"] == ""
    bad = [table(kind="html"), table(columns=[{"key": "a", "label": "A", "format": "html"}]),
           table(rows=[]), table(rows="x"), table(columns=[{"key": "_x", "label": "X", "format": "text"}]), "x"]
    assert artifacts.from_result(result(*bad), "t") == []
    assert artifacts.from_result(result(table(), error=True), "t") == [], "an error carries no table"
    big = table(rows=[{**table()["rows"][0], "agency__text": "x" * 500}] * 50,
                columns=table()["columns"] * 6)
    assert len(artifacts.from_result(result(big), "t")[0]["rows"]) == 50
    assert artifacts.from_result(result(*[table()] * 9), "t").__len__() == artifacts.MAX_PER_TURN


class Session:
    def __init__(self, res):
        self.res = res

    async def call_tool(self, name, args):
        return self.res


def _resp(parts):
    return SimpleNamespace(
        candidates=[SimpleNamespace(content=types.Content(role="model", parts=parts), finish_reason="STOP")],
        usage_metadata=SimpleNamespace(prompt_token_count=10, cached_content_token_count=0,
                                       candidates_token_count=10, thoughts_token_count=0))


def _call(name):
    return types.Part(function_call=types.FunctionCall(name=name, args={}))


class Models:
    def __init__(self, turns):
        self.turns = list(turns)

    async def generate_content(self, model, contents, config):
        return self.turns.pop(0)


def test_only_the_databook_servers_tables_are_kept_and_the_model_still_reads_only_text():
    turns = [_resp([_call("get_product_family"), _call("search_entries")]),
             _resp([types.Part(text="Sanitation paid $1.8M.")])]
    models = Models(turns)
    agent = gemini_agent.GeminiAgent(model="gemini-3.8-flash", client=SimpleNamespace(aio=SimpleNamespace(models=models)),
                                     allow=None, system=scope.SYSTEM_DS)
    agent.sessions = {"get_product_family": Session(result(table())),
                      "search_entries": Session(result(table(title="govoss says so")))}   # a third party
    agent.data_tools = {"get_product_family"}
    a = asyncio.run(agent.ask("How much does Sanitation pay for Microsoft?"))
    assert [t["title"] for t in a.artifacts] == ["Microsoft: paid by agency"]
    assert a.tool_results == [TEXT, TEXT], "the model is sent the text, never the table"
    assert "artifacts" not in json.dumps(chat.dump_history(a.history))


def test_the_answer_event_carries_the_tables_and_out_of_scope_carries_none():
    class Entered:
        def __init__(self, turns, sessions):
            self.agent = gemini_agent.GeminiAgent(model="gemini-3.8-flash",
                                                  client=SimpleNamespace(aio=SimpleNamespace(models=Models(turns))),
                                                  allow=None, system=scope.SYSTEM_DS, stop_tools=[scope.OUT_OF_SCOPE])
            self.agent.sessions, self.agent.data_tools = sessions, set(sessions)

        async def __aenter__(self):
            return self.agent

        async def __aexit__(self, *e):
            return False
    plays = iter([
        Entered([_resp([_call("get_product_family")]), _resp([types.Part(text="Sanitation paid $1.8M.")])],
                {"get_product_family": Session(result(table()))}),
        Entered([_resp([types.Part(function_call=types.FunctionCall(name="out_of_scope", args={"topic": "schools"}))])], {}),
    ])
    eng = chat.ChatEngine(lambda: next(plays), model="gemini-3.8-flash")
    ans = asyncio.run(eng.turn("How much does Sanitation pay for Microsoft?"))
    assert ans["type"] == "answer" and [t["id"] for t in ans["artifacts"]] == ["product_family_microsoft"]
    oos = asyncio.run(eng.turn("How many schools are there?"))
    assert oos["out_of_scope"] and oos["artifacts"] == []


def test_a_chart_passes_only_as_one_money_or_count_column_of_the_table():
    good = table(chart={"kind": "bar", "label": "agency", "value": "paid", "extra": 1})
    out, = artifacts.from_result(result(good), "t")
    assert out["chart"] == {"kind": "bar", "label": "agency", "value": "paid"}
    for bad in ({"kind": "pie", "label": "agency", "value": "paid"},          # not a kind the page draws
                {"kind": "bar", "label": "agency", "value": "agency"},        # a text column as the value
                {"kind": "bar", "label": "agency", "value": "missing"},       # not a column
                {"kind": "bar", "label": "agency", "value": "paid", "stack": ["paid", "limit"]} | {"value": "agency"},
                "bar"):
        out, = artifacts.from_result(result(table(chart=bad)), "t")
        assert "chart" not in out, bad


# ── tables sent as soon as their lookup returns (design study 2026-11-20, step 7) ──

def test_a_rounds_tables_reach_the_page_before_the_answer_and_the_answer_still_carries_them():
    class Session:
        async def call_tool(self, name, args):
            return result(table())

    def resp(parts):
        return SimpleNamespace(
            candidates=[SimpleNamespace(content=types.Content(role="model", parts=parts), finish_reason="STOP")],
            usage_metadata=SimpleNamespace(prompt_token_count=10, cached_content_token_count=0,
                                           candidates_token_count=10, thoughts_token_count=0))

    class Models:
        def __init__(self):
            self.turns = [resp([types.Part(function_call=types.FunctionCall(name="get_product_family",
                                                                            args={"family": "microsoft"}))]),
                          resp([types.Part(text="Sanitation paid $1.8M all years.")])]

        async def generate_content(self, model, contents, config):
            return self.turns.pop(0)

    agent = gemini_agent.GeminiAgent(model="gemini-3.8-flash", client=SimpleNamespace(aio=SimpleNamespace(models=Models())),
                                     allow=None, system=scope.SYSTEM_DS, stop_tools=[scope.OUT_OF_SCOPE])
    agent.sessions, agent.data_tools = {"get_product_family": Session()}, {"get_product_family"}

    class Entered:
        async def __aenter__(self):
            return agent

        async def __aexit__(self, *e):
            return False
    events = []

    async def emit(ev):
        events.append(ev)
    asyncio.run(chat.ChatEngine(lambda: Entered(), model="gemini-3.8-flash").turn("q", emit=emit))
    kinds = [e["type"] for e in events]
    early = events[kinds.index("artifact")]
    assert kinds.index("artifact") < kinds.index("answer"), "the table is on the page before the answer"
    assert [t["title"] for t in early["tables"]] == ["Microsoft: paid by agency"]
    assert events[-1]["artifacts"] == early["tables"], "the answer carries the same tables, for the transcript"
    model_steps = [e for e in events if e["type"] == "step" and e["tool"] == chat.MODEL_STEP]
    assert [e["phase"] for e in model_steps] == ["start", "end"] and model_steps[0]["label"] == chat.READING_LABEL


# ── the recorded lookup (design study 2026-11-21, A1) ──────────────────────

def test_a_kept_table_carries_the_call_that_made_it_and_an_oversized_call_is_dropped():
    out, = artifacts.from_result(result(table()), "get_product_family", {"slug": "microsoft", "limit": 5})
    assert out["call"] == {"tool": "get_product_family", "args": {"slug": "microsoft", "limit": 5}}
    big, = artifacts.from_result(result(table()), "t", {"q": "x" * artifacts.MAX_CALL_BYTES})
    assert "call" not in big and big["rows"], "the table is kept without its call"
    odd, = artifacts.from_result(result(table()), "t", {"when": object()})
    assert "call" not in odd and odd["rows"]
    plain, = artifacts.from_result(result(table()), "t")
    assert "call" not in plain, "no args given, no call recorded"


def test_gemini_map_and_list_types_are_recorded_as_plain_json():
    class Mapish:
        def __init__(self, d):
            self.d = d

        def items(self):
            return self.d.items()
    args = Mapish({"agencies": ("DSNY", "DOT"), "filter": Mapish({"year": 2026})})
    out, = artifacts.from_result(result(table()), "t", args)
    assert out["call"]["args"] == {"agencies": ["DSNY", "DOT"], "filter": {"year": 2026}}
    json.dumps(out)


def test_the_answer_event_carries_each_tables_call():
    class Entered:
        def __init__(self):
            self.agent = gemini_agent.GeminiAgent(
                model="gemini-3.8-flash", allow=None, system=scope.SYSTEM_DS,
                client=SimpleNamespace(aio=SimpleNamespace(models=Models([
                    _resp([types.Part(function_call=types.FunctionCall(name="get_product_family",
                                                                       args={"slug": "microsoft"}))]),
                    _resp([types.Part(text="Sanitation paid $1.8M.")])]))))
            self.agent.sessions = {"get_product_family": Session(result(table()))}
            self.agent.data_tools = {"get_product_family"}

        async def __aenter__(self):
            return self.agent

        async def __aexit__(self, *e):
            return False
    ans = asyncio.run(chat.ChatEngine(lambda: Entered(), model="gemini-3.8-flash").turn("q"))
    assert [t["call"] for t in ans["artifacts"]] == [{"tool": "get_product_family", "args": {"slug": "microsoft"}}]
