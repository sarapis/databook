"""Every api dependency is pinned exactly, so a rebuild cannot change versions.

Before 2026-09-29 only psycopg was pinned; the other 80 packages resolved to
whatever was newest at build time. That is how an unpinned `mcp` 2.0 crash-looped
the MCP container for ~16.5 hours on 2026-08-18 (docs/PYTHON-UPGRADE-PLAN.md).
"""
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
DEPS = os.path.join(ROOT, 'api', 'dependencies')
PIN = re.compile(r'^[A-Za-z0-9._-]+(\[[A-Za-z0-9,._-]+\])?==[A-Za-z0-9.+!_-]+$')


def _lines():
    with open(DEPS, encoding='utf-8') as fh:
        return [l.strip() for l in fh if l.strip() and not l.lstrip().startswith('#')]


def test_every_dependency_is_pinned_exactly():
    lines = _lines()
    assert len(lines) > 50, f'only {len(lines)} packages — the pins are not the full freeze'
    loose = [l for l in lines if not PIN.match(l)]
    assert not loose, f'unpinned or range-pinned dependencies: {loose}'


def test_no_package_is_listed_twice():
    names = [re.split(r'[\[=]', l, maxsplit=1)[0].lower().replace('_', '-') for l in _lines()]
    dupes = sorted({n for n in names if names.count(n) > 1})
    assert not dupes, f'listed more than once: {dupes}'


def test_the_extras_the_image_needs_are_kept():
    lines = _lines()
    assert any(l.startswith('psycopg[binary]==') for l in lines)
    assert any(l.startswith('sentry-sdk[fastapi]==') for l in lines)

