"""Every Databook MCP tool and tool group is documented for routing (owner, 2026-12-05, #1617:
every tool in the chat by default, "documented for easy routing"). api/modules/toolguide.py holds
one summary per group and one "Use when..." line per tool; the MCP server puts the line FIRST in
the tool's description and publishes both in resource://databook/tool-groups; Ask Databook builds
its group guide from the summaries. A static check: no server runs (the description itself is
checked with the `mcp` package, skipped without it)."""
import ast
import io
import os

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
SERVER = ast.parse(io.open(os.path.join(ROOT, 'api', 'mcp_server.py'), encoding='utf-8').read())
GUIDE = ast.parse(io.open(os.path.join(ROOT, 'api', 'modules', 'toolguide.py'), encoding='utf-8').read())


def _const(tree, name):
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(getattr(t, 'id', None) == name for t in n.targets):
            return ast.literal_eval(n.value)
    raise AssertionError(f'{name} not found')


TOOLS = {n.name for n in SERVER.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
         and any(ast.unparse(d).startswith('mcp.tool') for d in n.decorator_list)}
GROUPS = _const(SERVER, 'TOOL_GROUPS')
SUMMARIES = _const(GUIDE, 'GROUP_SUMMARIES')
USE_WHEN = _const(GUIDE, 'USE_WHEN')


def test_every_tool_has_its_use_when_line_and_no_line_names_a_missing_tool():
    assert not TOOLS - set(USE_WHEN), f'add a "Use when..." line to modules/toolguide.py for: {sorted(TOOLS - set(USE_WHEN))}'
    assert not set(USE_WHEN) - TOOLS, f'toolguide names tools that do not exist: {sorted(set(USE_WHEN) - TOOLS)}'


def test_every_group_has_its_summary_and_no_summary_names_a_missing_group():
    assert set(SUMMARIES) == set(GROUPS), (sorted(set(GROUPS) - set(SUMMARIES)), sorted(set(SUMMARIES) - set(GROUPS)))


def test_each_line_says_when_in_one_sentence():
    for tool, line in USE_WHEN.items():
        assert line.startswith(('Use when ', 'Use when, ')), tool
        assert line.endswith('.') and len(line) <= 200, tool
    for group, line in SUMMARIES.items():
        assert line.startswith('Use this group for ') and line.endswith('.') and len(line) <= 220, group


def test_the_guide_is_pure_data_so_the_api_and_the_agent_can_read_it_without_importing():
    assert not [n for n in GUIDE.body if isinstance(n, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.ClassDef))]


def test_the_server_puts_the_line_first_in_every_tools_description():
    if os.environ.get('REQUIRE_MCP') != '1':
        pytest.importorskip('mcp')
    import asyncio
    import sys
    sys.path.insert(0, os.path.join(ROOT, 'api'))
    import mcp_server
    listed = {t.name: t.description for t in asyncio.run(mcp_server.mcp.list_tools())}
    for tool in TOOLS:
        assert listed[tool].startswith(USE_WHEN[tool] + '\n\n'), tool
        assert len(listed[tool]) > len(USE_WHEN[tool]) + 20, f'{tool} lost its own description'
