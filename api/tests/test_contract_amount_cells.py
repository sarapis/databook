"""An "Awarded" cell never prints "$0" for a figure PASSPort does not have.

2026-10-05: OTI's Digital tab "Every contract" table showed 67 rows as $0 — base-
less contracts with no award on record, and (since #607) contracts with no
REGISTERED row. The api now sends None and `value_recorded`; app/Custom/
ContractAmount renders both tables, and the MCP tool follows the same rule."""
import ast
import os

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
ROOT = os.path.dirname(API)


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def test_the_contracts_list_sends_none_not_zero_and_says_whether_a_value_exists():
    src = _read("api/routers/oce.py")
    body = src[src.index("    async def _contracts():"):src.index("    async def _expiring():")]
    assert "float(r['award_amount'] or 0)" not in body
    assert "'value_recorded':" in body and "c.current_amount" in body


def test_both_tables_print_through_the_one_helper():
    for v in ("app/resources/views/procurement/digital-reform-expiring.blade.php",
              "app/resources/views/org_digital_services.blade.php"):
        t = _read(v)
        assert "ContractAmount::cell(" in t, v
    assert "number_format($c['award_amount'] ?? 0, 0) }}</td>" not in _read(
        "app/resources/views/procurement/digital-reform-expiring.blade.php")
    assert "$fmtM($r['award_amount'] ?? 0)" not in _read("app/resources/views/org_digital_services.blade.php")


def _awarded():
    src = _read("api/mcp_server.py")
    tree = ast.parse(src)
    ns = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in ("_awarded", "_ds_m"):
            exec(compile(ast.Module([node], []), "mcp_server", "exec"), ns)
    return ns["_awarded"]


def test_the_mcp_tool_says_not_registered_never_zero():
    aw = _awarded()
    assert aw({"award_amount": 75728088.0}) == "awarded $75.7M"
    assert aw({"award_amount": None, "current_amount": 439767.25}) == "current value $439,767 (no award on record)"
    assert aw({"award_amount": None, "current_amount": None}) == "value not registered"
    assert aw({"award_amount": 0.0}) == "awarded $0", "a real zero award is still a zero"
