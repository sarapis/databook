"""The sync Postgres wrapper runs on psycopg 3, never py-postgresql.

py-postgresql's pq3 driver supports only MD5/crypt/plaintext/trust auth, so on
Postgres 17 (SCRAM for TCP connections) the api crashed at import — modules/user.py
opens this connection at startup. Found by the 2026-09-28 upgrade rehearsal
(docs/POSTGRES-17-UPGRADE.md). The wrapper's `$n` → `%s` translation is the one
piece of new logic, so it is tested exhaustively here; the module is loaded BY
PATH because conftest replaces the `modules` package with a MagicMock.
"""
import importlib.util
import io
import os
import re
import sys
import types

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
MODEL = os.path.join(ROOT, 'modules', 'postgrex', 'model.py')


def _load():
    # Stub what model.py imports at module level; only `translate` is exercised.
    sys.modules.setdefault('psycopg', types.ModuleType('psycopg'))
    rows = types.ModuleType('psycopg.rows'); rows.dict_row = object()
    sys.modules.setdefault('psycopg.rows', rows)
    cfg = types.ModuleType('config'); cfg.Config = types.SimpleNamespace(db={})
    sys.modules.setdefault('config', cfg)
    sys.modules.setdefault('dbcreds', types.SimpleNamespace(password=lambda d='': d))
    spec = importlib.util.spec_from_file_location('_pg_model', MODEL)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


translate = _load().translate


def test_dollar_placeholders_become_psycopg_placeholders():
    assert translate("SELECT * FROM users WHERE email=$1", ["a@b"]) == \
        ("SELECT * FROM users WHERE email=%s", ["a@b"])


def test_repeated_and_out_of_order_placeholders_rebuild_the_params():
    sql, p = translate("SELECT $2, $1, $2", ["one", "two"])
    assert sql == "SELECT %s, %s, %s" and p == ["two", "one", "two"]


def test_literal_percent_is_escaped_only_when_params_are_bound():
    assert translate("SELECT 1 WHERE name LIKE 'A%' AND id=$1", [7]) == \
        ("SELECT 1 WHERE name LIKE 'A%%' AND id=%s", [7])
    # without params psycopg sends the SQL as-is, so it must NOT be doubled
    assert translate("SELECT 1 WHERE name LIKE 'A%'") == ("SELECT 1 WHERE name LIKE 'A%'", None)


def test_placeholder_count_mismatches_fail_loudly():
    with pytest.raises(ValueError):
        translate("SELECT $3", ["only", "two"])
    with pytest.raises(ValueError):
        translate("SELECT 1", ["param with no placeholder"])


def test_ten_or_more_placeholders_are_not_read_as_dollar_one():
    sql, p = translate("SELECT " + ", ".join(f"${i}" for i in range(1, 12)), list(range(1, 12)))
    assert sql.count("%s") == 11 and p == list(range(1, 12)), "$10/$11 were split into $1 + a digit"


def test_the_connection_is_autocommit_like_the_old_driver():
    src = io.open(MODEL, encoding='utf-8').read()
    assert 'autocommit=True' in src, \
        'callers run DDL/TRUNCATE outside transactions; psycopg defaults to one open transaction'


def test_nothing_imports_py_postgresql_any_more():
    """It cannot authenticate against Postgres 17 at all."""
    offenders = []
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in ('tests', '__pycache__', '.venv', 'data')]
        for fn in files:
            p = os.path.join(base, fn)
            if not (fn.endswith('.py') or fn == 'manage'):
                continue
            src = io.open(p, encoding='utf-8', errors='ignore').read()
            if re.search(r'^\s*import postgresql\b|^\s*from postgresql\b|postgresql\.open\(', src, re.M):
                offenders.append(os.path.relpath(p, ROOT))
    assert not offenders, f'py-postgresql is still used: {offenders}'
    deps = io.open(os.path.join(ROOT, 'dependencies'), encoding='utf-8').read()
    assert not re.search(r'^py-postgresql\b', deps, re.M), 'py-postgresql is still a dependency'
    assert re.search(r'^psycopg\[binary\]==3\.', deps, re.M), 'psycopg 3 is not pinned'
