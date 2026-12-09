"""file_answer, through the real MCP transport (owner, 2026-10-07): an answer from
someone's own AI tool is filed with its figures checked against what Databook's tools
returned in THAT session, and only with a personal key.

Drives serve_mcp's ASGI app with real MCP messages (initialize, tools/call), so the
session id a result is kept under is the transport's own. Needs the `mcp` package:
skipped without it, run in CI's api job with REQUIRE_MCP=1 (as test_mcp_serve.py).
"""
import asyncio
import hashlib
import json
import os
import sys

import pytest

if os.environ.get('REQUIRE_MCP') != '1':
    pytest.importorskip('mcp')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, API)
import httpx  # noqa: E402
import mcp_server  # noqa: E402
import serve_mcp  # noqa: E402

KEY_A, KEY_B = 'dbk_' + 'a' * 43, 'dbk_' + 'b' * 43
KEYS = {hashlib.sha256(KEY_A.encode()).hexdigest(): {'id': 11, 'person_id': 701, 'shown': KEY_A[:12]},
        hashlib.sha256(KEY_B.encode()).hexdigest(): {'id': 12, 'person_id': 702, 'shown': KEY_B[:12]}}


# A stand-in data tool, registered the way every real one is (log_tool_call keeps its result).
@mcp_server.mcp.tool()
@mcp_server.log_tool_call
async def zz_test_totals(which: str = 'a') -> str:
    await asyncio.sleep(0.05)       # long enough for a concurrent call to arrive meanwhile
    return {'a': 'Committed: $7,180.8M across 1,158 contracts.',
            'b': 'Committed: $42.0M across 9 contracts.'}[which]


class Posted:
    def __init__(self, status=200, answer=None):
        self.calls, self.status = [], status
        self.answer = answer or {'id': 9001, 'created_at': 'now', 'evidence': [{'source': 'contracts'}]}


def _fake_aiohttp(posted):
    class Resp:
        @property
        def status(self):
            return posted.status

        async def json(self, content_type=None):
            return self_answer()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    def self_answer():
        return posted.answer if posted.status == 200 else {'detail': 'You have filed 100 answers today, the most a day.'}

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def post(self, url, json=None, headers=None, timeout=None):
            posted.calls.append({'url': url, 'json': json, 'headers': headers})
            return Resp()
    return Session


def _real_grounding():
    # conftest replaces the `modules` package with a MagicMock: load the real check by path.
    import importlib.util
    spec = importlib.util.spec_from_file_location('grounding_for_file_answer', os.path.join(API, 'modules', 'grounding.py'))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod          # its dataclasses need the module registered
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(mcp_server, 'grounding', _real_grounding())
    async def query_one(sql, *args):
        row = KEYS.get(args[0])
        if 'person_id' in sql:
            return {'id': row['id'], 'person_id': row['person_id']} if row else None
        return {'shown': row['shown']} if row else None
    monkeypatch.setattr(serve_mcp, 'query_one', query_one)
    monkeypatch.setattr(mcp_server, 'query_one', query_one)
    monkeypatch.setenv('MCP_RECORD_KEY', 'record-key-xyz')
    serve_mcp._key_cache.clear()
    mcp_server._session_results.clear()
    posted = Posted()
    monkeypatch.setattr(mcp_server.aiohttp, 'ClientSession', _fake_aiohttp(posted))
    return posted


class Client:
    """One MCP session over the ASGI app, as Claude Code would hold it."""

    def __init__(self, http, key=None):
        self.http, self.key, self.sid, self.n = http, key, None, 0

    async def send(self, method, params=None, notify=False):
        h = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream'}
        if self.key:
            h['Authorization'] = 'Bearer ' + self.key
        if self.sid:
            h['mcp-session-id'] = self.sid
        self.n += 1
        body = {'jsonrpc': '2.0', 'method': method, 'params': params or {}}
        if not notify:
            body['id'] = self.n
        r = await self.http.post('http://test/mcp', headers=h, content=json.dumps(body))
        self.sid = self.sid or r.headers.get('mcp-session-id')
        if notify:
            return r.status_code
        lines = [l[5:] for l in r.text.splitlines() if l.startswith('data:')]
        return json.loads(lines[-1] if lines else r.text)

    async def open(self):
        await self.send('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {},
                                       'clientInfo': {'name': 'test', 'version': '1'}})
        await self.send('notifications/initialized', notify=True)
        return self

    async def call(self, name, **args):
        out = await self.send('tools/call', {'name': name, 'arguments': args})
        return out['result']['content'][0]['text']


# One event loop for every test: the MCP library keeps an asyncio object bound to the
# first loop it ran on.
_LOOP = asyncio.new_event_loop()


def _run(scenario):
    # A session manager runs once per instance: each test gets a fresh one, and the
    # MCP app serve_mcp routes to is rebuilt on it.
    mcp_server.mcp._session_manager = None
    serve_mcp.mcp_app = mcp_server.mcp.streamable_http_app()

    async def main():
        async with serve_mcp.mcp.session_manager.run():
            transport = httpx.ASGITransport(app=serve_mcp.combined_app)
            async with httpx.AsyncClient(transport=transport) as http:
                return await scenario(http)
    return _LOOP.run_until_complete(main())


ANSWER = ("The City has committed $7,180.8M across 1,158 contracts.\n"
          "- That is 61% of all technology spending.\n"
          "- The largest vendor is not named here.")


def test_an_answer_is_filed_with_its_figures_checked_against_this_sessions_results_only(server):
    async def scenario(http):
        a = await Client(http, KEY_A).open()
        b = await Client(http, KEY_B).open()
        # CONCURRENT: B's request arrives while A's tool is still running, so the
        # global _current_session names B when A's result is kept. The evidence must
        # still be A's own (keyed on the request's session header).
        ra, rb = await asyncio.gather(a.call('zz_test_totals', which='a'), b.call('zz_test_totals', which='b'))
        assert '1,158' in ra and '$42.0M' in rb
        out = await a.call('file_answer', question='How much is committed?', answer=ANSWER, model='claude-test')
        return a, b, out
    a, b, out = _run(scenario)
    assert 'Filed as answer #9001: https://databook.nyc/answers/9001' in out
    assert 'Removed 1 sentence(s)' in out and '61%' in out

    assert '\n- - ' not in out, 'a removed list item is shown under one bullet, not two'
    [call] = server.calls
    assert call['url'].endswith('/provenance/mcp-answers') and call['headers']['X-MCP-Record-Key'] == 'record-key-xyz'
    body = call['json']
    assert body['person_id'] == 701 and body['key_id'] == 11, "the key's owner, never another session's"
    assert body['tools'] == ['zz_test_totals'] and body['model'] == 'claude-test'
    assert '$7,180.8M across 1,158 contracts' in body['answer'] and '61%' not in body['answer'].split('\n\n[')[0]
    assert [r[1] for r in body['removed']] == [['61%']] and body['checked'] == 2
    # B's session kept B's result only
    assert mcp_server._session_results[b.sid]['texts'] == ['Committed: $42.0M across 9 contracts.']
    assert all('file_answer' not in s['tools'] for s in mcp_server._session_results.values()), \
        'a filing is not evidence for the next one'


def test_without_a_key_nothing_is_filed_and_the_caller_is_told_how(server):
    async def scenario(http):
        c = await Client(http).open()
        await c.call('zz_test_totals')
        return await c.call('file_answer', question='q', answer=ANSWER)
    out = _run(scenario)
    assert 'needs a personal Databook key' in out and 'databook.nyc/my/ai-tools' in out
    assert server.calls == []


def test_with_no_tool_results_in_the_session_nothing_is_filed(server):
    async def scenario(http):
        c = await Client(http, KEY_A).open()
        return await c.call('file_answer', question='q', answer=ANSWER)
    out = _run(scenario)
    assert 'nothing to check this answer against' in out and server.calls == []


def test_the_daily_limit_and_a_missing_record_key_are_told_not_hidden(server, monkeypatch):
    server.status = 429

    async def scenario(http):
        c = await Client(http, KEY_A).open()
        await c.call('zz_test_totals')
        first = await c.call('file_answer', question='q', answer=ANSWER)
        monkeypatch.delenv('MCP_RECORD_KEY')
        second = await c.call('file_answer', question='q', answer=ANSWER)
        return first, second
    first, second = _run(scenario)
    assert '100 answers today' in first
    assert 'not available on this server' in second and len(server.calls) == 1


def test_the_buffer_is_bounded_per_session_and_overall(monkeypatch):
    monkeypatch.setattr(mcp_server, 'SESSION_CHARS', 100)
    monkeypatch.setattr(mcp_server, 'BUFFER_CHARS', 250)
    mcp_server._session_results.clear()
    for i in range(5):
        mcp_server.remember_result('t', 'x' * 40, session_id='s1')
    s1 = mcp_server.session_evidence('s1')
    assert s1['chars'] <= 100 and s1['dropped'] == 3 and len(s1['texts']) == 2, 'the newest kept, the drop counted'
    for sid in ('s2', 's3', 's4'):
        mcp_server.remember_result('t', 'y' * 90, session_id=sid)
    assert 's1' not in mcp_server._session_results, 'the least recently used session goes first'
    assert mcp_server._buffer_chars() <= 250
    mcp_server.remember_result('file_answer', 'Filed as answer #1', session_id='s4')
    assert mcp_server._session_results['s4']['tools'] == ['t']
