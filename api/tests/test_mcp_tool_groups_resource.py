"""resource://databook/tool-groups (docs/ASK-TOOL-ROUTING-PLAN.md step 2): the MCP server
publishes TOOL_GROUPS, the tools that write (their annotations) and those that name City
employees (NAMES_EMPLOYEES). Ask Databook reads its areas from it (agent/scope.py), and the
agent's tests run on a copy built from this file's source (agent/tests/server_map.py): this
checks the running server publishes exactly that copy.

Needs the `mcp` package: skipped without it, run in CI's api job with REQUIRE_MCP=1."""
import asyncio
import importlib.util
import json
import os
import sys

import pytest

if os.environ.get('REQUIRE_MCP') != '1':
    pytest.importorskip('mcp')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
ROOT = os.path.dirname(API)
sys.path.insert(0, API)
import mcp_server  # noqa: E402


def _server_map():
    spec = importlib.util.spec_from_file_location('server_map_t', os.path.join(ROOT, 'agent', 'tests', 'server_map.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _published():
    """The resource, less tools another test module registers on the shared server at import
    (test_mcp_file_answer.py's stand-in `zz_test_totals`): only the source's own tools count."""
    got = json.loads(asyncio.run(mcp_server.tool_groups()))
    own = set(_server_map().tool_annotations())
    return {**got, 'writes': [t for t in got['writes'] if t in own]}


def test_the_resource_is_registered_and_publishes_the_groups():
    uris = {str(r.uri) for r in asyncio.run(mcp_server.mcp.list_resources())}
    assert mcp_server.TOOL_GROUPS_URI in uris
    assert _published()['groups'] == mcp_server.TOOL_GROUPS


def test_writers_come_from_the_annotations_and_namers_from_the_list():
    got = _published()
    assert set(got['writes']) == {'file_answer', 'get_review_questions', 'submit_contract_review'}
    assert got['names_employees'] == sorted(mcp_server.NAMES_EMPLOYEES)
    every = {t for ts in mcp_server.TOOL_GROUPS.values() for t in ts}
    assert set(got['names_employees']) <= every


def test_a_client_reads_it_over_the_protocol_as_the_chat_does():
    """The same calls as agent/scope.py fetch_groups (read_resource, contents[0].text), in memory."""
    from mcp.shared.memory import create_connected_server_and_client_session
    from pydantic import AnyUrl

    async def read():
        async with create_connected_server_and_client_session(mcp_server.mcp._mcp_server) as session:
            got = await session.read_resource(AnyUrl(mcp_server.TOOL_GROUPS_URI))
        return json.loads(got.contents[0].text)
    assert asyncio.run(read()) == json.loads(asyncio.run(mcp_server.tool_groups()))


def test_the_agents_test_copy_is_what_the_server_publishes():
    assert _server_map().payload() == _published()
