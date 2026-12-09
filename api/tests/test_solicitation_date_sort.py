"""Solicitation dates sort as DATES, not as text (Alix's full review 2026-11-10, M13).

⚠⚠ `solicitations."Release Date"` / `"Due Date"` are M/D/YYYY TEXT (`10/8/2026`,
`9/30/2026 12:00:00 AM`). Ordering the raw column orders by MONTH first, so a
"recent solicitations" list put 12/31/2019 ahead of 11/01/2026 (and 10/8 after
10/10). `solicitationscope.sql_date` is the one owner of the parse for these columns
(contractterm.sql_date is the contracts' and needs two-digit months, which PASSPort's
solicitation export does not give). Mirrors test_contract_date_sort.py.
"""
import importlib.util
import os
import re
import sys

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))


def _solicitationscope():
    # By path: conftest.py replaces the `modules` package with a MagicMock.
    spec = importlib.util.spec_from_file_location(
        '_real_solicitationscope', os.path.join(ROOT, 'modules', 'solicitationscope.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_sql_date_parses_passports_formats_and_nothing_else():
    sql = _solicitationscope().sql_date('"Release Date"')
    m = re.search(r" ~ '([^']+)' THEN TO_DATE", sql)
    assert m, sql
    pat = re.compile(m.group(1))
    for ok in ('10/8/2026', '9/30/2026', '12/31/2019'):
        assert pat.match(ok), ok
    for bad in ('', '2026-10-08', '10/8/26'):
        assert not pat.match(bad), bad
    assert "split_part(trim(\"Release Date\"), ' ', 1)" in sql, 'the time-of-day suffix is cut off first'


_RAW_SORT = re.compile(r'ORDER BY\s+(?:[A-Za-z_]+\.)?"(?:Release|Due) Date"', re.I)


def _sources():
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in ('tests', '__pycache__', 'node_modules', '.venv')]
        for f in files:
            if f.endswith('.py'):
                yield os.path.join(base, f)


def test_no_query_orders_solicitations_by_the_raw_text_date():
    hits = []
    for path in _sources():
        for n, line in enumerate(open(path, encoding='utf-8', errors='replace'), 1):
            if _RAW_SORT.search(line):
                hits.append(f"{os.path.relpath(path, ROOT)}:{n}: {line.strip()}")
    assert not hits, ("a solicitation date sorted as TEXT; ORDER BY "
                      "solicitationscope.sql_date(col) DESC NULLS LAST instead:\n" + "\n".join(hits))


def test_the_mcp_search_orders_by_the_parsed_release_date(monkeypatch):
    """Executes the tool: the SQL it sends must sort by the parsed date, newest first,
    unusable dates last."""
    import asyncio
    if os.environ.get('REQUIRE_MCP') != '1':
        pytest.importorskip('mcp')
    sys.path.insert(0, ROOT)
    import mcp_server as m
    real = _solicitationscope()
    monkeypatch.setattr(m, 'solicitationscope', real)
    sent = []

    async def query(sql, *params):
        sent.append(sql)
        return []
    monkeypatch.setattr(m, 'query', query)
    asyncio.run(m.search_solicitations(query_text='software'))
    assert len(sent) == 1
    order = sent[0][sent[0].index('ORDER BY'):]
    assert order.startswith(f"ORDER BY {real.sql_date(chr(34) + 'Release Date' + chr(34))} DESC NULLS LAST"), order
