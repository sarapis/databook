"""Reviewing a contract with your own AI tool (docs/RENEWAL-REVIEW-RESEARCH-PLAN.md PR 7):
the MCP prompt and tools, the personal key and volunteer grant every step needs, and
the api endpoints behind them, which share the page's code."""
import ast
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


MCP = _read("api", "mcp_server.py")
ROUTER = _read("api", "routers", "contract_review.py")


def _fn(src, name):
    node = next(n for n in ast.parse(src).body
                if isinstance(n, (ast.AsyncFunctionDef, ast.FunctionDef)) and n.name == name)
    return ast.get_source_segment(src, node)


def test_the_prompt_and_both_tools_are_registered():
    assert '@mcp.prompt(name="review_contract"' in MCP
    for tool in ("get_review_questions", "submit_contract_review"):
        assert re.search(r"@mcp\.tool\([^)]*\)\s*\n@log_tool_call\s*\nasync def " + tool + r"\(", MCP), tool


def test_every_review_tool_needs_the_personal_key_before_anything_else():
    for tool in ("get_review_questions", "submit_contract_review"):
        body = _fn(MCP, tool)
        assert body.index("await _key_row()") < body.index("_review_post("), tool
    assert "WHERE key_hash = $1 AND revoked_at IS NULL" in _fn(MCP, "_key_row")


def test_the_prompt_keeps_the_review_the_persons_own():
    rules = MCP[MCP.index('REVIEW_CONTRACT_RULES = """'):MCP.index('"""', MCP.index('REVIEW_CONTRACT_RULES = """') + 30)]
    assert "never submit without their go-ahead" in rules
    assert "never compute a figure yourself" in rules


def test_a_filed_answer_becomes_evidence_only_when_a_contract_and_question_are_given():
    fa = _fn(MCP, "file_answer")
    assert "if contract_id or question_id:" in fa
    assert '_review_path(contract_id, "evidence")' in fa
    # filed first, then saved: evidence points at a record that exists
    assert fa.index("/provenance/mcp-answers") < fa.index('_review_path(contract_id, "evidence")')


def test_the_api_route_proves_the_key_the_person_and_the_grant_and_shares_the_pages_code():
    gate = _fn(ROUTER, "_mcp_person")
    assert 'apikey.ok(key_header, None, os.environ.get("MCP_RECORD_KEY", ""))' in gate
    assert "WHERE id = $1 AND person_id = $2 AND revoked_at IS NULL" in gate
    assert 'person.may("member", project=PROJECT)' in gate, "Digital Services' Members (ACCESS-MODEL-PLAN §4.2)"
    assert "await _save_evidence(person.id, contract_id, call.record_id, call.question_id)" in _fn(ROUTER, "mcp_evidence")
    assert 'await _submit(person, contract_id, call.review, "mcp")' in _fn(ROUTER, "mcp_review")
    assert "await _ai_questions_for(data)" in _fn(ROUTER, "mcp_brief")


def test_a_review_records_how_it_was_made():
    assert '"page")' in _fn(ROUTER, "submit_review")
    assert "status, via])" in _fn(ROUTER, "_submit")


def test_a_person_is_loaded_by_id_only_while_active():
    uid = _read("api", "modules", "useridentity.py")
    assert "WHERE id = $1 AND disabled_at IS NULL" in _fn(uid, "person_by_id")


def test_the_mcp_page_documents_the_route():
    page = _read("app", "resources", "views", "mcp.blade.php")
    assert "<td><code>get_review_questions</code></td>" in page and "<td><code>submit_contract_review</code></td>" in page
    assert "review_contract" in page
