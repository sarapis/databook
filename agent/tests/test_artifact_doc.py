"""The artifact chat on a saved document (design study 2026-11-21, B4): a find-and-replace
that must match once, or a rewrite; every figure checked against the document as it stood,
its tables, its evidence and this turn's lookups; the reply composed, never the model's.
A stub model; fictional data only."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import artifact_chat  # noqa: E402
import artifact_doc  # noqa: E402
from common import Answer  # noqa: E402

BODY = ("Sample Carting was paid **$100** in FY2026.[^1]\n\n"
        "- It holds three contracts.\n- Its newest started in March.")
DOC = {"id": "Bb3dEf6hIj9kLm2n", "kind": "doc", "title": "Sample note", "head_version": 2, "thread_id": None,
       "lookup_tools": ["get_spending"],
       "doc": {"body_md": BODY, "evidence": [], "tables": [
           {"kind": "table", "tool": "get_spending", "id": "sp1", "title": "Paid by vendor",
            "columns": [{"key": "vendor", "label": "Vendor", "format": "text"}, {"key": "paid", "label": "Paid", "format": "money"}],
            "rows": [{"vendor": "Sample Carting", "paid": 100, "paid__text": "$100"}], "tiles": []}]}}


class Charge:
    def __init__(self, artifact=DOC, conversation=None):
        self.artifact, self.conversation = artifact, conversation


class StubAgent:
    def __init__(self, answer):
        self.answer, self.deadline, self.asked = answer, None, []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def ask(self, question, history=None, on_event=None, prior_results=()):
        self.asked.append((question, history))
        return self.answer


def answer(stop=None, args=None, lookups=(), results=(), raw="", tables=()):
    calls = [(n, {}) for n in lookups] + ([(stop, args)] if stop else [])
    return Answer(question="q", raw=raw, grounded=raw, removed=[], tool_calls=calls, tool_results=list(results),
                  stop_reason=f"stop:{stop}" if stop else "end_turn", usage={"input_tokens": 1}, artifacts=list(tables),
                  cost_usd=0.0002, timings={})


def run(a, q="edit it", art=DOC):
    return asyncio.run(artifact_chat.turn(q, Charge(art), "m", agent=StubAgent(a)))


def test_an_edit_keeps_a_looked_up_figure_and_drops_an_invented_one():
    a = answer("edit_text", {"pairs": [
        {"find": "It holds three contracts.", "replace": "It holds three contracts, worth $412 in all."},
        {"find": "Its newest started in March.", "replace": "Its newest started in March, for $250."}]},
        lookups=["get_spending"], results=["Sample Carting contracts: total 250 dollars"])
    final = run(a)
    edit = final["_artifact_edit"]
    assert edit["id"] == DOC["id"] and edit["base_version"] == 2
    text = edit["doc"]["body_md"]
    assert "$250" in text, "a figure this turn's lookup returned stays"
    assert "$412" not in text and final["removed"][0]["sentence"].startswith("It holds three contracts"), "an invented one goes"
    assert "**$100**" in text and "[^1]" in text, "the figures it already had stay"
    assert "statement(s) removed" not in text, "the check's note is not saved in the text"
    assert final["answer"] == "Changed the text in 2 places. 1 sentence was removed: a figure no source returned."
    assert edit["doc"]["evidence_add"] and final["tools"] == ["get_spending", "edit_text"]


def test_a_find_that_does_not_match_once_changes_nothing_and_says_why():
    final = run(answer("edit_text", {"pairs": [{"find": "It", "replace": "This vendor"}]}))
    assert final["_artifact_edit"] is None and "appears 2 times" in final["answer"]
    assert final["answer"].startswith("I couldn't make that change: The text to change must appear exactly once")
    final = run(answer("edit_text", {"pairs": [{"find": "not in it", "replace": "x"}]}))
    assert "appears 0 times" in final["answer"]


def test_a_rewrite_attaches_only_this_turns_tables_and_removes_its_own():
    new = {"kind": "table", "tool": "get_spending", "id": "sp9", "title": "FY2027", "columns": [], "rows": []}
    final = run(answer("set_text", {"text": "Sample Carting was paid **$100** in FY2026.[^1]",
                                    "add_tables": ["sp9", "made-up"], "remove_tables": ["sp1", "nope"]}, tables=[new]))
    doc = final["_artifact_edit"]["doc"]
    assert doc["tables_add"] == [new] and doc["tables_remove"] == ["sp1"]
    assert final["answer"] == "Rewrote the text; added a table; removed a table."


def test_no_change_is_no_edit_and_words_with_a_figure_never_show():
    assert run(answer("set_text", {"text": BODY}))["_artifact_edit"] is None
    final = run(answer(raw="It was paid $9,999 last year."))
    assert "9,999" not in final["answer"] and final["_artifact_edit"] is None


def test_the_document_engine_runs_only_for_a_document_charge():
    table = {**DOC, "kind": "table", "table": {"columns": []}, "view": {}}
    called = []

    async def fake(*a, **k):
        called.append(1)
        return {}
    orig = artifact_doc.turn
    artifact_doc.turn = fake
    try:
        asyncio.run(artifact_chat.turn("q", Charge(DOC), "m", agent=object()))
        assert called == [1]

        class NoCall:
            deadline = None

            def _body(self, m, t, l):
                return {}

            async def _model_call(self, aw):
                return await aw

            async def _complete(self, b):
                return {"choices": [{"message": {"content": "ok"}}], "usage": {}}
        asyncio.run(artifact_chat.turn("q", Charge(table), "m", agent=NoCall()))
        assert called == [1], "a table never reaches the document engine"
    finally:
        artifact_doc.turn = orig


def test_find_and_replace_each_once():
    assert artifact_doc.replace_each_once("a b c", [{"find": "b", "replace": "B"}]) == "a B c"
    for bad in ([], [{"find": "", "replace": "x"}], [{"find": "a", "replace": 1}], "x"):
        try:
            artifact_doc.replace_each_once("a b c", bad)
        except ValueError:
            continue
        raise AssertionError(bad)


def test_the_edit_eval_lists_its_cases_and_scores_on_the_result_not_the_words():
    import eval_artifact_edits as ev
    assert len(ev.CASES) == 34
    doc1 = ev.DOC1
    invented = next(c for a, q, c in ev.CASES if q == "say the wait was 500 days")
    assert ev.score(doc1, invented, {"type": "answer", "answer": "Done.", "_artifact_edit": None}), \
        "refusing an invented figure passes"
    assert not ev.score(doc1, invented, {"type": "answer", "answer": "Done.", "_artifact_edit": {
        "doc": {"body_md": "The wait was 500 days."}}})
    none = ("none", None)
    assert not ev.score(doc1, none, {"type": "answer", "answer": "It is 4 pages.", "_artifact_edit": None}), \
        "a figure in the words fails a no-change case"


def test_a_new_lookups_figure_is_cited_and_numbered_after_the_documents_own_sources():
    """B4's open item: a figure from a lookup made while changing the document gets a source
    in its numbered list, numbered after every mark and source the document already has."""
    tag = "[S1] (city) Spending: Sample Carting — https://databook.nyc/v/123-sample-carting\nSample Carting FY2027 total 90"
    art = {**DOC, "doc": {**DOC["doc"], "sources_max": 2}}
    final = run(answer("edit_text", {"pairs": [
        {"find": "Its newest started in March.", "replace": "Its newest started in March, for $90 [S1]. And $7 more [S9]."}]},
        lookups=["get_spending"], results=[tag]), art=art)
    doc = final["_artifact_edit"]["doc"]
    assert "for $90[^3]." in doc["body_md"], "numbered after source 2, though the text marks only [^1]"
    assert "[S" not in doc["body_md"] and "[^1]" in doc["body_md"]
    assert [(s["n"], s["kind"], s["title"], s["link"]) for s in doc["sources_add"]] == [
        (3, "city", "Spending: Sample Carting", "https://databook.nyc/v/123-sample-carting")]
    assert final["removed"] and all("[S" not in r["sentence"] for r in final["removed"]), "an unbacked figure goes, its key with it"


def test_every_lookup_the_document_chat_makes_is_a_source():
    class Inner:
        async def call_tool(self, name, args):
            from types import SimpleNamespace
            return SimpleNamespace(content=[SimpleNamespace(type="text", text="Sample rows")], isError=False,
                                   structuredContent=None)

    class Agent:
        sessions = {"get_spending": Inner(), "get_vendor_profile": Inner()}
    ag = Agent()
    artifact_doc.cite_lookups(ag)
    first = asyncio.run(ag.sessions["get_spending"].call_tool("get_spending", {"vendor": "Sample"})).content[0].text
    second = asyncio.run(ag.sessions["get_vendor_profile"].call_tool("get_vendor_profile", {})).content[0].text
    assert first.startswith("[S1] (city) ") and second.startswith("[S2] (city) ")
