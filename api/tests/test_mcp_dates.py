"""Every MCP tool's text states dates in the site's one format, "March 31, 2030" (owner, 2026-12-04/05).

A tool prints a City value as it came ("11/10/2026 10:00 AM", "Published 10/09/2026") or builds its own line; no
per-tool rule can keep up with 77 tools. So the rule is applied ONCE, in log_tool_call (mcp_server.dates_shown),
which every tool is registered through: a new tool needs nothing. What must stay as written does: a URL, a link
target, `code`, and a table's structuredContent (data for a machine). And a date the model copies back from the
text ("March 31, 2026") is accepted where a tool takes one.
Needs the `mcp` package: skipped without it, run in CI's api job with REQUIRE_MCP=1.
"""
import asyncio
import os
import re
import sys

import pytest

if os.environ.get('REQUIRE_MCP') != '1':
    pytest.importorskip('mcp')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, API)
import mcp_server  # noqa: E402
from mcp.types import CallToolResult, TextContent  # noqa: E402

MCP = open(os.path.join(API, 'mcp_server.py'), encoding='utf-8').read()


def test_every_tool_is_registered_through_the_one_boundary():
    tools = re.findall(r'@mcp\.tool\([^)]*\)\s*\n(@log_tool_call\s*\n)?async def (\w+)\(', MCP)
    assert len(tools) > 50, 'the scan found too few tools: it is broken'
    assert [name for logged, name in tools if not logged] == []
    assert 'result = dates_shown(await func(*args, **kwargs))' in MCP


@mcp_server.log_tool_call
async def zz_dates_tool(kind: str = 'text'):
    text = ("Hearing 11/10/2026 10:00 AM; published 10/09/2026; as of 2026-11-30. "
            "https://databook.nyc/notices?from=2026-11-30 · `report_date='2026-03-31'`")
    if kind == 'text':
        return text
    return CallToolResult(content=[TextContent(type='text', text=text)],
                          structuredContent={'rows': [{'date': '11/10/2026', 'as_of': '2026-11-30'}]})


WANT = ("Hearing November 10, 2026, 10:00 am; published October 9, 2026; as of November 30, 2026. "
        "https://databook.nyc/notices?from=2026-11-30 · `report_date='2026-03-31'`")


def test_a_tools_text_reaches_the_model_in_the_one_format():
    assert asyncio.run(zz_dates_tool('text')) == WANT


def test_a_table_tool_changes_its_text_and_keeps_its_data_for_machines():
    out = asyncio.run(zz_dates_tool('table'))
    assert out.content[0].text == WANT
    assert out.structuredContent == {'rows': [{'date': '11/10/2026', 'as_of': '2026-11-30'}]}


def test_the_evidence_kept_for_grounding_is_what_the_model_was_shown(monkeypatch):
    monkeypatch.setattr(mcp_server, '_request_session_id', lambda: 'zz-dates')
    asyncio.run(zz_dates_tool('text'))
    kept = mcp_server.session_evidence('zz-dates')
    assert kept is not None and 'November 10, 2026' in str(kept) and '11/10/2026 10:00' not in str(kept)


def test_a_date_copied_back_from_the_text_is_accepted():
    assert mcp_server.datetext.order('March 31, 2026') == '2026-03-31'
    assert 'datetext.order(report_date)' in MCP
