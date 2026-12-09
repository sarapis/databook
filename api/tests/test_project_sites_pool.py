"""project_sites._conn() hands out POOLED connections (performance #1434, 2026-12-01).

Unpooled, every call opened a connection: 34ms at p50 on prod against 0.46ms pooled, and
GET /project-sites/{p} opened three on every /sites page. The pool keeps every caller's code
as it was (`conn = await _conn(); try: ... finally: await conn.close()`), so the one new way
to fail is a caller that never closes: unpooled, that connection died with its object; pooled,
it holds one of _POOL_MAX slots for good, and the eighth such leak hangs every site page.
So every call site is held to the close-in-finally rule here, by parsing it.
"""
import ast
import asyncio
import glob
import os

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
PS = os.path.join(ROOT, 'routers', 'project_sites.py')


def _src(path):
    return open(path, encoding='utf-8').read()


def _is_conn_call(node):
    """`await _conn()` or `await <module>._conn()`."""
    if not (isinstance(node, ast.Await) and isinstance(node.value, ast.Call)):
        return False
    f = node.value.func
    return (isinstance(f, ast.Name) and f.id == '_conn') or (isinstance(f, ast.Attribute) and f.attr == '_conn')


def _closes(stmts, var):
    for s in stmts:
        for n in ast.walk(s):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == 'close'
                    and isinstance(n.func.value, ast.Name) and n.func.value.id == var):
                return True
    return False


def _parents(tree):
    par = {}
    for p in ast.walk(tree):
        for c in ast.iter_child_nodes(p):
            par[c] = p
    return par


def _unclosed(path):
    tree = ast.parse(_src(path))
    par = _parents(tree)
    bad = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Assign) and _is_conn_call(node.value)):
            continue
        var = node.targets[0].id
        fn = node
        while fn in par and not isinstance(fn, (ast.AsyncFunctionDef, ast.FunctionDef)):
            fn = par[fn]
        # A wrapper `_conn` hands the connection to ITS caller (checked below).
        if getattr(fn, 'name', '') == '_conn' and any(
                isinstance(r, ast.Return) and isinstance(r.value, ast.Name) and r.value.id == var
                for r in ast.walk(fn)):
            continue
        ok = False
        # (a) inside a try whose finally closes it
        p = node
        while p in par and p is not fn:
            q = par[p]
            if isinstance(q, ast.Try) and p in q.body and _closes(q.finalbody, var):
                ok = True
                break
            p = q
        # (b) the statement right after it (or after the try/except that wraps the
        # acquire itself) is a try whose finally closes it
        if not ok:
            anchor = node
            q = par[anchor]
            if isinstance(q, ast.Try) and anchor in q.body and not q.finalbody:
                anchor = q
                q = par[anchor]
            body = next((b for b in (getattr(q, 'body', []), getattr(q, 'orelse', []),
                                     getattr(q, 'finalbody', [])) if anchor in b), [])
            i = body.index(anchor) if anchor in body else -1
            nxt = body[i + 1] if 0 <= i < len(body) - 1 else None
            ok = (isinstance(nxt, ast.Try) and _closes(nxt.finalbody, var)) or (
                # taken only to run the setup: closed on the very next statement
                isinstance(nxt, ast.Expr) and _closes([nxt], var))
        if not ok:
            bad.append(f'{os.path.relpath(path, ROOT)}:{node.lineno}')
    return bad


def test_every_call_site_hands_its_connection_back_in_a_finally():
    files = glob.glob(os.path.join(ROOT, 'routers', '*.py')) + glob.glob(os.path.join(ROOT, 'modules', '*.py'))
    bad = [b for f in files for b in _unclosed(f)]
    assert not bad, ('these take a pooled connection and do not close it in a finally: '
                     'each strands a slot of the pool for good -- ' + ', '.join(bad))


def test_every_wrapper_hands_its_connection_back_when_its_setup_fails():
    for path in glob.glob(os.path.join(ROOT, 'routers', '*.py')):
        tree = ast.parse(_src(path))
        for fn in ast.walk(tree):
            if not (isinstance(fn, ast.AsyncFunctionDef) and fn.name == '_conn'):
                continue
            takes = [n for n in ast.walk(fn) if isinstance(n, ast.Assign) and _is_conn_call(n.value)]
            if not takes or not any(isinstance(n, ast.If) for n in fn.body):
                continue        # no setup between taking it and returning it
            var = takes[0].targets[0].id
            guarded = any(isinstance(t, ast.Try) and any(
                _closes(h.body, var) for h in t.handlers) for t in ast.walk(fn))
            assert guarded, f'{os.path.relpath(path, ROOT)}: _conn() strands its connection if its setup raises'


def _lease_class():
    tree = ast.parse(_src(PS))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == '_Lease')
    ns = {}
    exec(compile(ast.Module(body=[cls], type_ignores=[]), PS, 'exec'), ns)
    return ns['_Lease']


def test_a_lease_passes_everything_through_and_close_returns_it_once():
    Lease = _lease_class()
    released = []

    class Pool:
        async def release(self, c):
            released.append(c)

    class Conn:
        async def fetchval(self, q):
            return 42

        async def close(self):
            raise AssertionError('a pooled connection must be released, never closed')

    real = Conn()
    lease = Lease(Pool(), real)
    assert asyncio.run(lease.fetchval('select 42')) == 42
    asyncio.run(lease.close())
    asyncio.run(lease.close())      # a second close (a nested finally) must not release twice
    assert released == [real]


def test_the_pool_is_bounded_and_acquire_cannot_hang():
    src = _src(PS)
    assert 'max_size=_POOL_MAX' in src and 'pool.acquire(timeout=_ACQUIRE_TIMEOUT)' in src
    assert 'asyncpg.connect(' not in src[src.index('async def _conn('):src.index('def _slug(')], \
        '_conn() must take from the pool, not open its own connection'
