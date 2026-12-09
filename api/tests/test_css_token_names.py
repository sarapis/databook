"""Every `var(--db-…)` the site reads names a token that is declared somewhere.

A misspelt or invented token does not fail loudly. Without a fallback the declaration is
invalid at computed-value time and the property silently inherits or resets: the NYCHA
detail rows asked for `--db-gray-50` (the token is `--db-gray-050`) and rendered with no
background at all; `--db-text-secondary` (never a token) left the vendor and NYCHA notes
at full body colour instead of muted. With a fallback it "works", so nothing ever says the
name is wrong and the literal fallback drifts from the palette (`--db-surface, #fff`).

A name counts as declared when any CSS, Blade or JS file declares it (`--db-x:` in a rule
or an inline style) or a script sets it with `setProperty`. Runtime hooks that a script
sets through a computed name are listed in RUNTIME_HOOKS with the place that sets them.
"""
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
SCAN = ['app/public/css', 'app/public/js', 'app/resources/views']
EXTS = ('.css', '.js', '.php')

# Layout variables a script sets at run time (each read with a fallback).
RUNTIME_HOOKS = {
    '--db-panel-w': 'db-split.js, from ask.js (DBSplit prop)',
    '--db-art-chat-w': 'db-split.js, from ask/partials/artifact-chat data-split',
    '--db-map-menu-room': 'reserved hook; nothing sets it yet, the 60vh fallback applies',
}

DECL = re.compile(r'(--db-[\w-]+)\s*:')
SETPROP = re.compile(r"""setProperty\(\s*['"](--db-[\w-]+)""")
USE = re.compile(r'var\(\s*(--db-[\w-]+)')


def _files():
    for base in SCAN:
        for dirpath, _, names in os.walk(os.path.join(ROOT, base)):
            for n in names:
                if n.endswith(EXTS):
                    yield os.path.join(dirpath, n)


def _scan():
    declared, used = set(), {}
    for path in _files():
        with open(path, encoding='utf-8', errors='ignore') as f:
            text = f.read()
        declared |= set(DECL.findall(text)) | set(SETPROP.findall(text))
        for lineno, line in enumerate(text.splitlines(), 1):
            for name in USE.findall(line):
                used.setdefault(name, []).append(f'{os.path.relpath(path, ROOT)}:{lineno}')
    return declared, used


def test_the_scan_sees_the_design_system():
    declared, used = _scan()
    # A guard that scanned nothing would pass; prove it read the tokens and their users.
    assert {'--db-primary', '--db-gray-050', '--db-text-muted', '--db-weight-normal'} <= declared
    assert len(used) > 100


def test_every_db_token_read_is_declared():
    declared, used = _scan()
    undefined = {n: where for n, where in used.items()
                 if n not in declared and n not in RUNTIME_HOOKS}
    assert not undefined, (
        'var() reads a --db-* name nothing declares (a typo or an invented token; '
        'use one from databook-tokens.css):\n'
        + '\n'.join(f'  {n}: {", ".join(w[:3])}' for n, w in sorted(undefined.items())))


def test_runtime_hooks_are_still_read():
    _, used = _scan()
    stale = [n for n in RUNTIME_HOOKS if n not in used]
    assert not stale, f'RUNTIME_HOOKS lists names nothing reads any more: {stale}'
