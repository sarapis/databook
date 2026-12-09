"""resource://databook/tool-groups as the MCP server would publish it, built from the source
(api/mcp_server.py) without running the server: TOOL_GROUPS, the tools whose annotations do not
say readOnlyHint True (`writes`), NAMES_EMPLOYEES and the routing guide (api/modules/toolguide.py). The agent tests load it (conftest.py), so
every test runs on the server's real groups, and api/tests/test_mcp_tool_groups_resource.py checks
the running server publishes the same map."""
import ast
import os

MCP_SERVER = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", "..", "api", "mcp_server.py"))
TOOL_GUIDE = os.path.join(os.path.dirname(MCP_SERVER), "modules", "toolguide.py")


def _tree():
    with open(MCP_SERVER, encoding="utf-8") as fh:
        return ast.parse(fh.read())


def _const(tree, name):
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == name for t in n.targets):
            return ast.literal_eval(n.value)
    raise AssertionError(f"{name} not found in api/mcp_server.py")


def tool_annotations(tree=None) -> dict:
    """{tool: its annotations dict} for every @mcp.tool; READ_ONLY_ANNOTATIONS resolved."""
    tree = tree or _tree()
    read_only = _const(tree, "READ_ONLY_ANNOTATIONS")
    out = {}
    for n in tree.body:
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for d in n.decorator_list:
            if not ast.unparse(d).startswith("mcp.tool"):
                continue
            ann = {}
            for kw in getattr(d, "keywords", []):
                if kw.arg == "annotations":
                    ann = read_only if ast.unparse(kw.value) == "READ_ONLY_ANNOTATIONS" else ast.literal_eval(kw.value)
            out[n.name] = ann
    return out


def guide() -> dict:
    """api/modules/toolguide.py's two maps: GROUP_SUMMARIES and USE_WHEN."""
    with open(TOOL_GUIDE, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    return {"summaries": _const(tree, "GROUP_SUMMARIES"), "use_when": _const(tree, "USE_WHEN")}


def payload() -> dict:
    tree = _tree()
    writes = sorted(t for t, a in tool_annotations(tree).items() if a.get("readOnlyHint") is not True)
    return {"groups": _const(tree, "TOOL_GROUPS"), "writes": writes,
            "names_employees": sorted(_const(tree, "NAMES_EMPLOYEES")), **guide()}
