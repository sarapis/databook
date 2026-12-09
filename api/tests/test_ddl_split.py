"""Every DDL string a script splits on ";" must split into real SQL statements.

2026-10-20: build_license_families.DDL carried a comment with a semicolon
("never TRUNCATEd; familyslug…"). The split sent a comment-only fragment to
Postgres as its own statement; asyncpg answers an empty query with no status and
crashed (`'NoneType' object has no attribute 'decode'`), so the 20:48 UTC deploy's
family rebuild failed. Tests mocked the database, so nothing ran the real string.
"""
import ast
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")


def _ddl_strings():
    """(file, name, value) for every module-level string constant that a
    `.split(";")` in the same file is applied to."""
    for dirpath, _, files in os.walk(API):
        if "/tests" in dirpath or "__pycache__" in dirpath:
            continue
        for f in files:
            if not f.endswith(".py"):
                continue
            path = os.path.join(dirpath, f)
            src = open(path, encoding="utf-8").read()
            split_names = set(re.findall(r"\b([A-Z_][A-Z0-9_]*)\s*\.strip\(\)\s*\.split\(\s*['\"];['\"]", src))
            split_names |= set(re.findall(r"\b([A-Z_][A-Z0-9_]*)\s*\.split\(\s*['\"];['\"]", src))
            if not split_names:
                continue
            for node in ast.parse(src).body:
                if isinstance(node, ast.Assign) and len(node.targets) == 1 and \
                        isinstance(node.targets[0], ast.Name) and node.targets[0].id in split_names and \
                        isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                    yield os.path.relpath(path, ROOT), node.targets[0].id, node.value.value


def _sql(fragment):
    return "\n".join(l for l in fragment.split("\n") if not l.strip().startswith("--")).strip()


def test_no_split_ddl_yields_a_comment_only_or_broken_statement():
    found = list(_ddl_strings())
    assert any(n == "DDL" and f.endswith("build_license_families.py") for f, n, _ in found), \
        "the guard no longer sees the family build's DDL"
    bad = []
    for f, name, value in found:
        for frag in value.strip().split(";"):
            if not frag.strip():
                continue
            sql = _sql(frag)
            if not sql:
                bad.append(f"{f}:{name}: a comment-only statement {frag.strip()[:60]!r}")
            elif not re.match(r"(?is)^(CREATE|ALTER|DROP|INSERT|UPDATE|DELETE|GRANT|REVOKE|COMMENT|DO|SET|TRUNCATE)\b", sql):
                bad.append(f"{f}:{name}: a fragment that is not a statement {sql[:60]!r} (a ';' inside a comment?)")
    assert not bad, "\n".join(bad)


def test_the_guard_catches_a_semicolon_in_a_comment():
    frag = "CREATE TABLE a (x int);\n-- never truncated; it keeps\nCREATE TABLE b (y int)"
    pieces = [_sql(p) for p in frag.split(";")]
    assert any(p and not re.match(r"(?is)^CREATE\b", p) for p in pieces)
