"""The data tables Databook's MCP tools hand the chat beside their text (phase C,
owner 2026-10-06: artifacts are built from DATA, never written by the model).
The model still reads only the text; a table is the same lookup, as rows."""
import os
import re

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
MCP = open(os.path.join(API, 'mcp_server.py'), encoding='utf-8').read()
TABLE_TOOLS = ('get_renewal_queue', 'search_technology_contracts', 'get_product_family',
               'get_master_agreements', 'get_technology_vendors', 'get_data_purchases',
               'get_product_families', 'get_open_source_alternatives', 'get_web_estate_host',
               'get_agency_digital_profile')


def _tool(name):
    m = re.search(r'@mcp\.tool\([^)]*\)\s*\n@log_tool_call\s*\nasync def ' + name + r'\(', MCP)
    assert m, name
    nxt = MCP.find('\n@mcp.tool(', m.end())
    return MCP[m.start():nxt if nxt > 0 else len(MCP)]


def test_each_table_tool_returns_its_text_with_its_table():
    for name in TABLE_TOOLS:
        src = _tool(name)
        assert '_with_artifacts("\\n".join(out)' in src, f'{name} does not hand back its table'
        assert '_art_table(' in src


def test_the_text_is_the_result_and_money_is_formatted_by_the_tools_own_helper():
    w = MCP[MCP.index('def _with_artifacts('):MCP.index('def _ds_unavailable(')]
    assert 'content=[TextContent(type="text", text=text)]' in w and '"result": text' in w
    fmt = MCP[MCP.index('def _art_text('):MCP.index('def _art_table(')]
    assert 'return _ds_m(v)' in fmt, 'one owner of money formatting: a cell reads as the text does'


def _tile_lists(src):
    """The source of every `tiles=[...]` list, bracket-balanced (never past its end)."""
    out, i = [], 0
    while (i := src.find('tiles=[', i)) >= 0:
        depth, j = 0, i + len('tiles=')
        for j in range(j, len(src)):
            depth += {'[': 1, ']': -1}.get(src[j], 0)
            if depth == 0:
                break
        out.append(src[i + len('tiles='):j + 1])
        i = j
    return out


def test_no_tile_is_computed():
    """A tile is a figure the api returned: never a sum, a difference or a share
    (committed money and registered amounts are never added)."""
    blocks = _tile_lists(MCP) + [MCP[MCP.index('ma_tiles = ['):MCP.index('ma_note = ')],
                                 MCP[MCP.index('def _queue_tiles('):MCP.index('def _queue_tiles(') + 600]]
    assert len(blocks) >= 8, len(blocks)     # 6 tile lists + the masters and queue helpers
    for b in blocks:
        assert not re.search(r'sum\(|[^\w"](\+|-|\*|/)\s*[\w(]', b.replace('->', '')), b


def test_a_chart_draws_one_money_or_count_column_never_a_blend():
    """`chart` names ONE value column (money or a count): the page never stacks or
    adds committed money and registered amounts."""
    helper = MCP[MCP.index('def _art_table('):MCP.index('def _with_artifacts(')]
    assert 'by_key.get(value_key, {}).get("format") in ("money", "number")' in helper
    charts = re.findall(r'chart=\("(bar|column)", ([^)]*)\)', MCP)
    assert len(charts) >= 9, charts         # every ranked table and the by-year one
