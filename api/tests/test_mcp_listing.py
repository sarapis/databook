"""What a client and a registry see of the MCP server before any tool is called
(docs/MCP-OVERVIEW.md, 2026-12-02): its version, instructions, tool titles and prompts.

Before: every client read "DatabookNYC 1.29.0" (the MCP SDK's version, FastMCP's
default), instructions naming one starting tool, no tool titles, and the same
`{"result": string}` output schema on all 64 tools. A static check: no server runs."""
import ast
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
SRC = io.open(os.path.join(ROOT, 'api', 'mcp_server.py'), encoding='utf-8').read()
TREE = ast.parse(SRC)


def _tools():
    return {n.name for n in TREE.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            and any(ast.unparse(d).startswith('mcp.tool') for d in n.decorator_list)}


def _const(name):
    for n in TREE.body:
        if isinstance(n, ast.Assign) and any(getattr(t, 'id', None) == name for t in n.targets):
            return ast.literal_eval(n.value)
    raise AssertionError(f'{name} not found in mcp_server.py')


def test_every_tool_has_a_title_and_no_title_names_a_missing_tool():
    titles = _const('TOOL_TITLES')
    tools = _tools()
    assert not tools - set(titles), f'add a title to TOOL_TITLES for: {sorted(tools - set(titles))}'
    assert not set(titles) - tools, f'TOOL_TITLES names tools that do not exist: {sorted(set(titles) - tools)}'
    assert all(t and len(t) <= 60 for t in titles.values())


def test_the_server_reports_its_own_version_not_the_sdks():
    v = _const('MCP_SERVER_VERSION')
    assert re.fullmatch(r'\d+\.\d+\.\d+', v)
    pin = re.search(r'^mcp==(\S+)', io.open(os.path.join(ROOT, 'api', 'mcp-dependencies'), encoding='utf-8').read(), re.M)
    assert pin and v != pin.group(1), 'MCP_SERVER_VERSION must be Databook\'s, not the SDK pin'
    assert 'mcp._mcp_server.version = MCP_SERVER_VERSION' in SRC


def test_tools_send_their_text_once():
    """structured_output=False on every tool (the wrapper's default); a tool that returns a
    CallToolResult keeps its tables (asserted live in the wrapper's docstring check below)."""
    assert 'kwargs.setdefault("structured_output", False)' in SRC
    assert 'mcp.tool = _tool' in SRC
    # the wrapper is installed before the first tool registers
    assert SRC.index('mcp.tool = _tool') < SRC.index('@mcp.tool(')


def test_the_instructions_name_only_tools_that_exist_and_cover_every_area():
    text = _const('MCP_INSTRUCTIONS')
    named = set(re.findall(r'\b((?:get|search|find|compare|about|file|submit)_[a-z_]+)\b', text))
    assert len(named) >= 25, named
    assert not named - _tools(), f'instructions name tools that do not exist: {sorted(named - _tools())}'
    for area in ('procurement-guide', 'search_jobs', 'get_agency_budget', 'search_capital_projects',
                 'search_legislation', 'search_schools', 'about_databook'):
        assert area in text, area
    assert 'not affiliated with NYC government' in text
    assert 'authorized limit' not in text.lower() and 'ceiling' not in text.lower()


def test_ask_databook_covers_every_area_as_the_chat_does_and_databook_rules_has_no_scope_line():
    """The chat answers every area since #1617 (agent/scope.py), so its prompt no longer says ONLY."""
    i = SRC.index('@mcp.prompt(name="ask_databook"')
    desc = SRC[i:SRC.index('def ask_databook', i)]
    assert 'ONLY' not in desc and 'every area' in desc
    assert '@mcp.prompt(name="databook_rules"' in SRC
    j = SRC.index('DATABOOK_RULES = (')
    body = SRC[j:SRC.index('@mcp.prompt(name="databook_rules"')]
    assert 'Scope:' not in body and '_PROCUREMENT_RULES' in body


def test_every_tool_is_in_a_group_and_every_group_names_real_tools():
    """`/mcp?tools=jobs,budget` lists only those groups' tools (TOOL_GROUPS): a tool in no
    group would vanish from every trimmed listing."""
    groups = _const('TOOL_GROUPS')
    grouped = {t for ts in groups.values() for t in ts}
    tools = _tools()
    assert not tools - grouped, f'put these tools in a TOOL_GROUPS group: {sorted(tools - grouped)}'
    assert not grouped - tools, f'TOOL_GROUPS names tools that do not exist: {sorted(grouped - tools)}'
    assert 'about' in groups and all(re.fullmatch(r'[a-z]+', g) for g in groups)


def test_the_groups_filter_reads_only_known_groups_and_always_keeps_about():
    """The filter itself, executed from the source (no server, no imports of the api)."""
    ns = {'TOOL_GROUPS': _const('TOOL_GROUPS')}
    fn = next(n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name == 'tools_in_groups')
    exec(compile(ast.Module(body=[fn], type_ignores=[]), 'mcp_server.py', 'exec'), ns)
    pick = ns['tools_in_groups']
    assert pick(None) is None and pick('') is None and pick('nonsense') is None   # every tool
    jobs = pick(' Jobs , nonsense')
    assert 'search_jobs' in jobs and 'about_databook' in jobs and 'search_contracts' not in jobs
    # the handler is registered over FastMCP's own tools/list
    assert '@mcp._mcp_server.list_tools()' in SRC and 'tools_in_groups(_groups_param())' in SRC


def test_the_mcp_page_names_every_group_and_no_other():
    page = io.open(os.path.join(ROOT, 'app', 'resources', 'views', 'mcp.blade.php'), encoding='utf-8').read()
    para = page.split('<strong>Only the tools you need.</strong>')[1].split('</p>')[0]
    named = set(re.findall(r'<code>([a-z]+)</code>', para)) - {'about_databook'}
    assert named == set(_const('TOOL_GROUPS')) - {'about'}, named
