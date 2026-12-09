"""One asyncpg pool per process: import the async model as `postgrex`, never `modules.postgrex`.

`api/modules/postgrex/asyncmodel.py` is reachable under two names, because both
`api/` and `api/modules/` are on sys.path. Python treats `postgrex.asyncmodel` and
`modules.postgrex.asyncmodel` as two modules, so each gets its own `_pool` global
and each opens up to PG_POOL_MAX_SIZE (20) connections.

Measured on prod 2026-10-01: main.py warmed the `postgrex` pool while oce, search,
buildings and public_v1 imported `modules.postgrex`, so one api process held 28
and a second api container 41 connections against max_connections=100. Postgres
refused new connections ("remaining connection slots are reserved"), and
Authentik's sign-in was the first thing to hit it. The second pool also opened
lazily on the request path, which defeats the warm-before-traffic rule in
asyncmodel.py.

The only allowed use of `modules.postgrex` is as an `except ImportError:` fallback
after trying `postgrex` first (routers/capital.py does this).
"""
from __future__ import annotations

import ast
import pathlib

API = pathlib.Path(__file__).resolve().parents[1]


def _bad_imports(source: str) -> list[int]:
    tree = ast.parse(source)
    fallback_lines = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            for sub in ast.walk(node):
                fallback_lines.add(getattr(sub, "lineno", None))
    bad = []
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
        elif isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        if any(n == "modules.postgrex" or n.startswith("modules.postgrex.") for n in names):
            if node.lineno not in fallback_lines:
                bad.append(node.lineno)
    return bad


def _sources():
    return [p for p in API.rglob("*.py")
            if "tests" not in p.relative_to(API).parts and "__pycache__" not in p.parts]


def test_no_api_file_imports_the_async_model_under_its_second_name():
    files = _sources()
    assert len(files) > 100, f"scanned only {len(files)} files: is API the api/ dir?"
    offenders = {}
    for p in files:
        try:
            bad = _bad_imports(p.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        if bad:
            offenders[str(p.relative_to(API))] = bad
    assert not offenders, (
        "import PostgresModelAsync as `from postgrex import PostgresModelAsync`; "
        f"`modules.postgrex` opens a second pool: {offenders}")


def test_the_scan_catches_the_bug_and_allows_the_fallback():
    assert _bad_imports("from modules.postgrex.asyncmodel import PostgresModelAsync\n") == [1]
    assert _bad_imports("from modules.postgrex import PostgresModelAsync\n") == [1]
    assert _bad_imports("import modules.postgrex.asyncmodel\n") == [1]
    assert _bad_imports("from modules import postgrex\n") == [1]
    assert _bad_imports(
        "try:\n    from postgrex import PostgresModelAsync\n"
        "except ImportError:\n    from modules.postgrex.asyncmodel import PostgresModelAsync\n") == []
    assert _bad_imports("from postgrex import PostgresModelAsync\n") == []
