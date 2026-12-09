"""The MCP tools and the chat's sections (Databook Ops site P3):
modules/chattools, routers/mcp_catalog.py, the MaintenanceCatalog pages.

The tools page lists what the server SERVES, so it is read from mcp_server.py itself;
the chat's sections are a seed the api can read, so its live tools are pinned here to
agent/scope.py. No defect list is published (owner, 2026-10-13): pinned below."""
import ast
import importlib.util
import json
import os
import re
import sys

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
ROOT = os.path.dirname(API)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# chattools imports answersources by its bare name (the api's sys.path).
sys.modules["answersources"] = _load("answersources", os.path.join(API, "modules", "answersources.py"))
ct = _load("chattools_real", os.path.join(API, "modules", "chattools.py"))


def _src(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


def _scope_sets():
    """agent/scope.py's areas as the chat offers them by default, evaluated without importing it
    (it needs google.genai). Since docs/ASK-TOOL-ROUTING-PLAN.md step 2 an area is its MCP group
    (TOOL_GROUPS, as the server publishes it: agent/tests/server_map.py) plus what it borrows
    (AREA_BORROWS) and other servers' tools, less NEVER_IN_CHAT and the tools the server flags as
    writing or naming employees. Since #1617 every group is on by default: a section naming a `group`
    is that group's tools less the same floor (_group_sets)."""
    env = {}

    def ev(n):
        if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "frozenset":
            return frozenset(ast.literal_eval(n.args[0]))
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr):
            return ev(n.left) | ev(n.right)
        if isinstance(n, ast.Name):
            return env[n.id]
        if isinstance(n, ast.Dict):
            return {ast.literal_eval(k): ev(v) for k, v in zip(n.keys, n.values)}
        return ast.literal_eval(n)
    tree = ast.parse(_src("agent", "scope.py"))
    for st in tree.body:
        if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
            name = st.targets[0].id
            try:
                env[name] = ev(st.value)
            except (ValueError, KeyError):
                pass
    for name in ("AREA_GROUP", "AREA_BORROWS", "AREA_OTHER_SERVERS", "NEVER_IN_CHAT"):
        assert name in env, f"{name} was not found in agent/scope.py"
    server = _load("server_map_t", os.path.join(ROOT, "agent", "tests", "server_map.py")).payload()
    assert "AWAITING_EVAL" not in env, "retired by #1617: evals are a check, not a gate"
    off = env["NEVER_IN_CHAT"] | set(server["writes"]) | set(server["names_employees"])
    return {area: (frozenset(server["groups"][group]) | env["AREA_BORROWS"][area]
                   | env["AREA_OTHER_SERVERS"].get(area, frozenset())) - off
            for area, group in env["AREA_GROUP"].items()}


def test_the_tool_list_is_the_servers_own_registry():
    tools = ct.registry()
    decorated = len(re.findall(r"^@mcp\.tool\(", _src("api", "mcp_server.py"), re.M))
    assert len(tools) == decorated >= 50, (len(tools), decorated)
    assert len({t["name"] for t in tools}) == len(tools)
    assert all(t["purpose"] for t in tools), "every tool states its purpose in its docstring's first paragraph"
    # A first sentence that wraps is kept whole, never cut at the line end.
    assert ct.purpose("How many people held a title on the latest Civil List, the title's\n    pay and history.\n\n    Args: x") \
        == "How many people held a title on the latest Civil List, the title's pay and history."
    fake = ct.registry('@mcp.tool(annotations=X)\nasync def a():\n    """Does A.\n\n    More."""\n\n'
                       'async def helper():\n    pass\n')
    assert fake == [{"name": "a", "purpose": "Does A."}]


def test_a_live_sections_tools_are_the_chats_own():
    area = _scope_sets()
    server = _load("server_map_t2", os.path.join(ROOT, "agent", "tests", "server_map.py")).payload()
    floor = set(server["writes"]) | set(server["names_employees"])
    secs = {s["key"]: s for s in ct.sections()}
    live = {k for k, s in secs.items() if s["state"] == "live"}
    assert set(area) <= live, f"agent/scope.py's areas are live sections: {sorted(set(area) - live)}"
    for key in live:
        if key in area:
            assert set(secs[key]["tools"]) == set(area[key]), f"{key}: change chat_sections.json with scope.py"
        else:
            g = secs[key].get("group")
            assert g in server["groups"], f"{key}: a live section that is not an area names its MCP group"
            assert set(secs[key]["tools"]) == set(server["groups"][g]) - floor, f"{key}: its group's tools, less the floor"
    # Every group is in the chat (#1617): each is an area's or a section's, and none is left proposed.
    covered = {"technology", "procurement", "jobs"} | {
        secs[k]["group"] for k in live if "group" in secs[k]}
    assert covered == set(server["groups"]), sorted(set(server["groups"]) - covered)
    assert not [k for k, s in secs.items() if s["state"] == "proposed"]


def test_the_sections_file_follows_its_rules():
    assert ct.errors(ct.sections()) == []
    # The check itself fires (a guard that cannot fail is not one).
    errs = ct.errors([{"key": "x", "state": "maybe"}, {"key": "y", "state": "proposed", "tools": ["a"]}])
    assert any("state 'maybe'" in e for e in errs) and any("only a live section lists tools" in e for e in errs)


def test_the_payload_states_offers_and_counts():
    tools = [{"name": "a", "purpose": "A."}, {"name": "b", "purpose": "B."}, {"name": "c", "purpose": "C."}]
    secs = [{"key": "s", "name": "S", "state": "live", "tools": ["a", "search_entries"]},
            {"key": "p", "name": "P", "state": "proposed", "order": 2}]
    out = ct.tools_payload(tools, secs)
    rows = {r["name"]: r for r in out["tools"]}
    assert rows["a"]["sections"] == ["S"] and rows["c"]["sections"] == [] and out["offered"] == 1
    assert set(rows["a"]) == set(ct.TOOL_FIELDS) == {"name", "purpose", "sections"}
    sec = ct.sections_payload(tools, secs)
    assert [s["key"] for s in sec] == ["s", "p"]
    assert sec[0]["tools"] == [{"name": "a", "server": "databook"}, {"name": "search_entries", "server": ct.EXTERNAL}]


def test_the_endpoints_are_public_read_no_database_and_project_their_fields():
    src = _src("api", "routers", "mcp_catalog.py")
    assert 'prefix="/oce/mcp"' in src
    for word in ("asyncpg", "_conn", "gate(", "dbcreds"):
        assert word not in src, word
    assert "for k in ct.TOOL_FIELDS" in src
    assert "app.include_router(mcp_catalog_router)" in _src("api", "main.py")


def test_no_defect_list_is_published():
    # Owner, 2026-10-13: fix the MCP tools' defects, do not publish the list. No file, no
    # field, no badge, no link: not on the api, the pages, the /mcp page or the server.
    assert not os.path.exists(os.path.join(API, "seed", "mcp_tool_defects.yml"))
    assert not hasattr(ct, "defects") and "DEFECT" not in " ".join(dir(ct))
    words = ("defect", "severity", "fixed_by")
    for path in (("api", "modules", "chattools.py"), ("api", "routers", "mcp_catalog.py"),
                 ("app", "app", "Http", "Controllers", "MaintenanceCatalog.php"),
                 ("app", "resources", "views", "maintenance", "mcp-tools.blade.php"),
                 ("app", "resources", "views", "maintenance", "chat-sections.blade.php"),
                 ("app", "resources", "views", "maintenance", "home.blade.php")):
        code = "\n".join(l for l in _src(*path).splitlines() if "owner, 2026-10-13" not in l.lower()
                         and "no defect list" not in l.lower())
        for w in words:
            assert w not in code.lower(), f"{'/'.join(path)} mentions {w!r}"
    assert not os.path.exists(os.path.join(ROOT, "app", "resources", "views", "maintenance", "partials", "severity.blade.php"))
    assert "ops/mcp-tools" not in _src("api", "mcp_server.py"), "the server points no reader at a defect list"
    assert "defect" not in _src("app", "resources", "views", "mcp.blade.php").lower()


def test_the_pages_and_the_mcp_link_to_each_other():
    views = os.path.join(ROOT, "app", "resources", "views", "maintenance")
    for n in ("mcp-tools.blade.php", "chat-sections.blade.php"):
        assert open(os.path.join(views, n), encoding="utf-8").read().startswith("@extends('layout')"), n
    assert "route('maintenance.chat-sections')" in open(os.path.join(views, "mcp-tools.blade.php"), encoding="utf-8").read()
    assert "route('maintenance.mcp-tools')" in open(os.path.join(views, "chat-sections.blade.php"), encoding="utf-8").read()
    assert "route('maintenance.mcp-tools')" in _src("app", "resources", "views", "mcp.blade.php")
    secs = json.loads(_src("api", "seed", "chat_sections.json"))["sections"]
    anchors = {"steps", "adding", "orgs", "people", "capital", "council", "places", "budget", "notices", "nycha"}
    assert {s["doc"] for s in secs} <= anchors, "each section links a heading of adding-a-section"
