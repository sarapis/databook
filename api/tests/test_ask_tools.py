"""The chat's tool switches (routers/ask_tools.py, #1617; owner 2026-12-05: every MCP tool in the
chat by default, with an admin control to turn one off). What holds: the floor (tools that write,
tools that name employees) has no switch; an unknown tool is refused; the chat service needs its
key to read the off list; the table is private; the eval check counts verdicts as evalruns does."""
import asyncio
import ast
import datetime
import importlib.util
import os
import re
import types

import pytest
from fastapi import HTTPException

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


at = _load('ask_tools_t', 'routers/ask_tools.py')


def _const(path, name):
    tree = ast.parse(open(os.path.join(API, path), encoding='utf-8').read())
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(getattr(t, 'id', None) == name for t in n.targets):
            return ast.literal_eval(n.value)


FLOOR = {'file_answer', 'get_review_questions', 'submit_contract_review',
         'search_people', 'get_top_salaries', 'get_title_positions'}


def test_the_map_is_the_servers_and_the_floor_is_writers_and_employee_namers():
    m = at.tool_map()
    assert m['groups'] == _const('mcp_server.py', 'TOOL_GROUPS')
    assert set(m['floor']) == FLOOR
    assert m['floor']['file_answer'] == 'writes' and 'employees' in m['floor']['search_people']
    every = {t for ts in m['groups'].values() for t in ts}
    assert every <= set(m['use_when']) and set(m['groups']) == set(m['summaries'])


def test_verdicts_count_as_evalruns_counts_them():
    ev = open(os.path.join(API, 'modules', 'evalruns.py'), encoding='utf-8').read()
    right = set(re.findall(r'"(\w+)"', re.search(r'RIGHT = frozenset\(\{([^}]*)\}', ev).group(1)))
    failed = set(re.findall(r'"(\w+)"', re.search(r'FAILED = frozenset\(\{([^}]*)\}', ev).group(1)))
    assert set(at.RIGHT) == right and set(at.FAILED) == failed


def test_the_table_is_private_and_the_mcp_never_reads_it():
    made = set(re.findall(r'CREATE TABLE IF NOT EXISTS (\w+)', at.DDL))
    assert made == set(at.PRIVATE_TABLES) == {'chat_tool_off'}
    assert 'mcpprivate.revoke(conn, PRIVATE_TABLES)' in open(os.path.join(API, 'routers', 'ask_tools.py')).read()
    assert 'chat_tool_off' not in open(os.path.join(API, 'mcp_server.py'), encoding='utf-8').read()


class FakeConn:
    def __init__(self, rows=()):
        self.rows, self.executed, self.closed = list(rows), [], False

    async def execute(self, sql, *args):
        self.executed.append((sql, args))
        return 'DELETE 1'

    async def fetch(self, sql, *args):
        if 'FROM chat_tool_off' in sql:
            return self.rows
        return []

    async def fetchval(self, sql, *args):
        return None          # no eval_results table: the check reads "unmeasured"

    async def close(self):
        self.closed = True


@pytest.fixture
def admin(monkeypatch):
    conn = FakeConn()

    async def _admin(request):
        return types.SimpleNamespace(id=7)

    async def _conn():
        return conn
    monkeypatch.setattr(at, '_admin', _admin)
    monkeypatch.setattr(at, '_conn', _conn)
    return conn


def _call(coro):
    return asyncio.run(coro)


def test_a_floor_tool_has_no_switch(admin):
    for tool in sorted(FLOOR):
        with pytest.raises(HTTPException) as e:
            _call(at.switch_off(None, at.OffIn(why='testing it'), tool))
        assert e.value.status_code == 409
    assert admin.executed == []


def test_an_unknown_tool_is_refused(admin):
    with pytest.raises(HTTPException) as e:
        _call(at.switch_off(None, at.OffIn(why='testing it'), 'no_such_tool'))
    assert e.value.status_code == 404


def test_switching_off_records_who_and_why_and_on_deletes_the_row(admin):
    _call(at.switch_off(None, at.OffIn(why='  wrong figures on 12-05  '), 'get_public_safety'))
    sql, args = admin.executed[-1]
    assert 'INSERT INTO chat_tool_off' in sql and args == ('get_public_safety', 7, 'wrong figures on 12-05')
    assert admin.closed
    _call(at.switch_on(None, 'get_public_safety'))
    sql, args = admin.executed[-1]
    assert sql.startswith('DELETE FROM chat_tool_off') and args == ('get_public_safety',)


def test_a_reason_is_required():
    with pytest.raises(Exception):
        at.OffIn(why='')


def test_the_page_lists_every_tool_with_its_state_and_unmeasured_without_runs(admin, monkeypatch):
    admin.rows = [{'tool': 'get_public_safety', 'off_by': 7, 'why': 'wrong',
                   'off_at': datetime.datetime(2026, 12, 5, tzinfo=datetime.timezone.utc)},
                  {'tool': 'a_removed_tool', 'off_by': 7, 'why': 'old',
                   'off_at': datetime.datetime(2026, 12, 5, tzinfo=datetime.timezone.utc)}]

    async def names(ids):
        return {7: 'Admin Seven'}
    import routers.ask_usage
    monkeypatch.setattr(routers.ask_usage, 'names', names)
    import json
    body = json.loads(_call(at.tools(None)).body)
    rows = {t['name']: t for g in body['groups'] for t in g['tools']}
    assert rows['get_public_safety']['off']['by_name'] == 'Admin Seven'
    assert rows['get_building']['off'] is None and rows['get_building']['floor'] is None
    assert rows['search_people']['floor'] and rows['get_building']['use_when'].startswith('Use when')
    assert body['eval_run'] is None and rows['get_building']['eval'] is None
    assert body['gone'] == [{'name': 'a_removed_tool', 'why': 'old'}]
    # Before the nightly MCP rollup has ever run, outside use is "not recorded", never zero.
    assert body['usage'] is None and rows['get_building']['outside'] is None


def test_the_chat_service_needs_its_key(monkeypatch, admin):
    monkeypatch.setenv('ASK_AGENT_KEY', 'k' * 32)
    with pytest.raises(HTTPException) as e:
        _call(at.tools_off(None))
    assert e.value.status_code == 401
