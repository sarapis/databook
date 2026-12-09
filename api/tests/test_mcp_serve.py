"""The MCP server's side of outside access (owner, 2026-10-06): a personal key is checked
on every request (unknown/revoked = 401, never anonymous), the log endpoints are
token-gated, and the healthcheck uses the open /health route.

Needs the `mcp` package, which the api's own environment does not install: without it
this file SKIPS, so CI's api job installs it and runs with
REQUIRE_MCP=1, where a skip is a failure, so it can never pass by not running."""
import asyncio
import json
import os
import re
import sys

import pytest

if os.environ.get('REQUIRE_MCP') != '1':
    pytest.importorskip('mcp')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
ROOT = os.path.dirname(API)


def _read(*p):
    return open(os.path.join(*p), encoding='utf-8').read()


sys.path.insert(0, API)
import serve_mcp  # noqa: E402


class Asgi:
    def __init__(self):
        self.status, self.headers, self.body = None, {}, b''

    async def send(self, msg):
        if msg['type'] == 'http.response.start':
            self.status = msg['status']
            self.headers = {k.decode().lower(): v.decode() for k, v in msg.get('headers', [])}
        elif msg['type'] == 'http.response.body':
            self.body += msg.get('body', b'')


def _call(path, method='POST', headers=()):
    scope = {'type': 'http', 'path': path, 'method': method, 'headers': [(k.encode(), v.encode()) for k, v in headers],
             'query_string': b'', 'server': ('test', 80), 'scheme': 'http', 'root_path': ''}
    out = Asgi()

    async def receive():
        return {'type': 'http.request', 'body': b'', 'more_body': False}
    asyncio.run(serve_mcp.combined_app(scope, receive, out.send))
    return out


@pytest.fixture
def keys(monkeypatch):
    serve_mcp._key_cache.clear()
    known = {}
    calls = []

    async def query_one(sql, *args):
        calls.append(args)
        if known.get('down'):
            raise ConnectionError('db down')
        return {'shown': known[args[0]]} if args[0] in known else None
    monkeypatch.setattr(serve_mcp, 'query_one', query_one)
    seen = []
    monkeypatch.setattr(serve_mcp, 'mcp_app', lambda s, r, snd: _served(seen, s, snd))
    return known, seen, calls


async def _served(seen, scope, send):
    seen.append(scope['path'])
    await send({'type': 'http.response.start', 'status': 200, 'headers': []})
    await send({'type': 'http.response.body', 'body': b'{}'})


def test_an_unknown_or_revoked_key_is_refused_with_no_oauth_challenge(keys):
    known, seen, _ = keys
    r = _call('/mcp', headers=[('authorization', 'Bearer dbk_madeup123'), ('mcp-session-id', 's1')])
    assert r.status == 401 and 'www-authenticate' not in r.headers, 'a 401 challenge would start an OAuth flow'
    assert json.loads(r.body)['error'] == 'invalid_key' and seen == [], 'never served as anonymous'


def test_a_valid_key_is_served_and_labelled_and_cached(keys, monkeypatch):
    import hashlib
    known, seen, calls = keys
    known[hashlib.sha256(b'dbk_realkey456').hexdigest()] = 'dbk_realkey4'
    labels = []
    monkeypatch.setattr(serve_mcp, 'set_session_id', lambda sid, ua: labels.append(ua))
    for _ in range(3):
        r = _call('/mcp', headers=[('authorization', 'Bearer dbk_realkey456'), ('mcp-session-id', 's1'),
                                   ('user-agent', 'claude-code/2')])
        assert r.status == 200
    assert seen == ['/mcp'] * 3 and labels[0] == 'claude-code/2 [key:dbk_realkey4]'
    assert len(calls) == 1, 'checked once, then cached'


def test_any_other_token_is_anonymous_as_before(keys):
    # The stub OAuth hands claude.ai a token; it must keep working, unlimited by keys.
    known, seen, calls = keys
    assert _call('/mcp', headers=[('authorization', 'Bearer claudeai-token')]).status == 200
    assert _call('/mcp').status == 200
    assert seen == ['/mcp', '/mcp'] and calls == []


def test_a_key_that_cannot_be_checked_is_a_503_never_a_pass(keys):
    known, seen, _ = keys
    known['down'] = True
    r = _call('/mcp', headers=[('authorization', 'Bearer dbk_whatever')])
    assert r.status == 503 and seen == []


def test_the_log_endpoints_need_the_admin_token_and_are_closed_without_one(keys, monkeypatch):
    monkeypatch.delenv('MCP_ADMIN_TOKEN', raising=False)
    assert _call('/admin/logs', method='GET').status == 404
    assert _call('/admin/logs/clear').status == 404
    monkeypatch.setenv('MCP_ADMIN_TOKEN', 't' * 32)
    assert _call('/admin/logs', method='GET', headers=[('x-admin-token', 'wrong')]).status == 404
    assert _call('/admin/logs', method='GET', headers=[('x-admin-token', 't' * 32)]).status == 200


def test_the_healthcheck_uses_the_open_health_route_never_a_gated_one(keys, monkeypatch):
    # A healthcheck on /admin/logs would mark the container unhealthy once the logs are gated.
    monkeypatch.delenv('MCP_ADMIN_TOKEN', raising=False)
    assert _call('/health', method='GET').status == 200
    compose = _read(ROOT, 'docker-compose.yml')
    mcp = compose[compose.index('\n  mcp:'):]
    check = re.search(r'healthcheck:\s*test: \[([^\]]*)\]', mcp).group(1)
    assert 'localhost:8082/health' in check and '/admin' not in check


