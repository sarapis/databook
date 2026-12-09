"""No SQL in the api SUMs contracts' money over master agreements by accident.

⚠⚠ THE CLASS (Digital Services audit, 2026-10-20, H1=C1, C2): a master agreement's
figure (`MA`/`MMA`, modules/contractkind) is a REGISTERED AMOUNT, not committed money.
`digitalscope.value_sql` / `Scope.value()` is current-else-award for EVERY contract,
masters included, so any new `SUM(sc.value('c'))` blends the two unless its author
remembers to split. Three surfaces did not: "Value by agency" drew OTI at $12.71B
($2.90B committed + $9.81B registered), the agency tab's "Expiring before 2030, by
year" drew $2.64B under a $1.04B committed tile, and the city expiring chart likewise.

THE RULE, enforced over every string literal in the WHOLE api and agent — api/routers/,
api/modules/, every top-level api/*.py (main.py, mcp_server.py, the build_* scripts that
write served tables) and agent/ — since audit B2 (2026-10-20) fixed the rest of the
site (/procurement, /procurement/agencies, the public v1 org summary, the contracts
explorer and its CSV, three licence build scripts): a
`SUM(…)` whose argument is contract money (`.value(`, `value_sql(`, `current_amount`,
`award_amount`, `contractgrain.VALUE`, or a local name assigned from one of those) must say which money it
means — `Scope.committed()` / `Scope.registered()` (`digitalscope.committed_sql` /
`registered_sql`), or a `FILTER (WHERE …)` naming the master rule
(`contractkind.sql_is_master` or a name assigned from it). Anything else is listed
below with the reason it may stay, and the count must match exactly, so a fixed
entry has to be removed (the list only shrinks) and a new blend fails here.

Also pinned: a contracts list's `amount` sort key orders by committed money (C3/C4).
"""
import ast
import os
import re

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
ROOT = os.path.dirname(API)
SCAN_DIRS = ("api/routers", "api/modules", "api", "agent")   # each non-recursive

# `\bVALUE\b` is contractgrain.VALUE (current-else-award), the money the explorer,
# vendor profile and MCP tools sum; B2 found the guard blind to it.
MONEY = re.compile(r"\.value\(|value_sql\(|current_amount|award_amount|\bVALUE\b")
SAFE = re.compile(r"\.committed\(|\.registered\(|committed_sql\(|registered_sql\(|sql_is_master")

# (file, function) -> number of money SUMs there that do not split by kind.
ALLOWED = {
    # LEGITIMATE. `stats.total` / `ended_total` (and `active_total` by subtraction)
    # are the grand totals the by-start-year series is reconciled against
    # (contracts-book's CEILING-PLUS-COMMITTED-OK); no page renders them as money —
    # test_ds_committed_not_blended.py pins that. The tiles read committed_total.
    ("api/routers/oce.py", "_stats"): 2,
    # LEGITIMATE. Orders the licence-family NAMES a vendor sells ("Sells: Microsoft,
    # Red Hat…"); the sum is never printed, and a reseller's master-only families
    # must still be named.
    ("api/routers/oce.py", "_vendors"): 1,
    # LEGITIMATE. The vendor profile's IN-APPROVAL money: rows with no contract_id
    # (`NOT REGISTERED`), which carry no master prefix to split on, stated beside
    # committed and registered amounts as "in approval", never added to either.
    ("api/routers/oce.py", "get_vendor"): 1,
    # LEGITIMATE. One contract's own amendments summed (GROUP BY contract_id): every
    # row of a group is the same contract, so no group mixes the two kinds.
    ("api/build_review_priority.py", "<module>"): 1,
    # LEGITIMATE, FROZEN. The DIGITAL_SCOPE=tag rollback list's one-time seed: the sum
    # is a selection threshold (> $100K) and an order for LIMIT 200, never printed or
    # stored. Re-running it would rewrite the rollback scope, so it is not touched.
    ("api/setup_vendor_tags.py", "setup"): 2,
}

# Contract-list `amount` sort keys that still order by raw award money: none since
# audit B2 moved the /procurement explorer and its CSV to `committed_sql`.
ALLOWED_SORTS = {}


def _balanced(s, i):
    depth = 0
    for j in range(i, len(s)):
        if s[j] == "(":
            depth += 1
        elif s[j] == ")":
            depth -= 1
            if depth == 0:
                return j
    return len(s) - 1


def _aliases(tree, src):
    """Local names assigned from money / from the master rule (transitively)."""
    money, master = set(), set()
    pairs = []
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Assign) and len(n.targets) == 1):
            continue
        t = n.targets[0]
        if isinstance(t, ast.Name):
            pairs.append((t.id, n.value))
        # `reg, val = contractgrain.REGISTERED, contractgrain.VALUE` (B2: a tuple
        # assignment hid `val` from this guard until a mutation check found it).
        elif (isinstance(t, ast.Tuple) and isinstance(n.value, ast.Tuple)
              and len(t.elts) == len(n.value.elts)):
            pairs += [(e.id, v) for e, v in zip(t.elts, n.value.elts) if isinstance(e, ast.Name)]
    for _ in range(4):
        for target, value in pairs:
            seg = ast.get_source_segment(src, value) or ""
            names = {x.id for x in ast.walk(value) if isinstance(x, ast.Name)}
            if MONEY.search(seg) or names & money:
                money.add(target)
            if SAFE.search(seg) or names & master or any("master" in x.lower() for x in names):
                master.add(target)
    return money, master


def _strings(tree):
    """Every string literal / f-string, once (not the parts of an f-string, not docstrings)."""
    skip = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.JoinedStr):
            skip.update(id(v) for v in n.values)
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(n, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                skip.add(id(body[0].value))
    for n in ast.walk(tree):
        if id(n) in skip:
            continue
        if isinstance(n, ast.JoinedStr) or (isinstance(n, ast.Constant) and isinstance(n.value, str)):
            yield n


def _enclosing(tree):
    funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]

    def name(line):
        best = None
        for f in funcs:
            if f.lineno <= line <= f.end_lineno and (best is None or f.lineno > best.lineno):
                best = f
        return best.name if best else "<module>"
    return name


def unsplit_money_sums(text, rel):
    """[(function, line, snippet)] for each money SUM in `text` that does not say
    which money it means. `rel` names the file in the output."""
    tree = ast.parse(text)
    money, master = _aliases(tree, text)
    fn = _enclosing(tree)
    out = []
    for node in _strings(tree):
        seg = ast.get_source_segment(text, node) or ""
        for m in re.finditer(r"(?i)\bsum\s*\(", seg):
            end = _balanced(seg, m.end() - 1)
            arg = seg[m.end():end]
            if not (MONEY.search(arg) or any(re.search(r"\{%s\}" % re.escape(a), arg) for a in money)):
                continue
            filt = ""
            fm = re.match(r"(?:\s|\)|::\w+)*FILTER\s*\(", seg[end + 1:end + 200], re.I)
            if fm:
                start = end + 1 + fm.end() - 1
                filt = seg[start:_balanced(seg, start) + 1]
            said = arg + filt
            if (SAFE.search(said) or re.search(r"\{[^}]*master[^}]*\}", said, re.I)
                    or any(re.search(r"\{%s\}" % re.escape(a), said) for a in master)):
                continue
            out.append((fn(node.lineno), node.lineno, f"SUM({arg.strip()[:80]})"))
    return out


def unsplit_amount_sorts(text):
    """[(function, line)] for each `'amount': <expr>` sort key over raw award money."""
    tree = ast.parse(text)
    fn = _enclosing(tree)
    out = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Dict):
            continue
        for k, v in zip(n.keys, n.values):
            if isinstance(k, ast.Constant) and k.value == "amount":
                seg = ast.get_source_segment(text, v) or ""
                if (re.search(r"award_amount|current_amount|\.value\(", seg)
                        and not SAFE.search(seg)):
                    out.append((fn(n.lineno), n.lineno))
    return out


def _files():
    for d in SCAN_DIRS:
        for name in sorted(os.listdir(os.path.join(ROOT, d))):
            if name.endswith(".py") and os.path.isfile(os.path.join(ROOT, d, name)):
                rel = f"{d}/{name}"
                with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                    yield rel, f.read()


def _tally(found_by_file):
    got = {}
    for rel, items in found_by_file:
        for item in items:
            got[(rel, item[0])] = got.get((rel, item[0]), 0) + 1
    return got


def test_every_money_sum_over_contracts_says_whether_it_is_committed_or_registered():
    found = [(rel, unsplit_money_sums(src, rel)) for rel, src in _files()]
    got = _tally(found)
    new = {k: v for k, v in got.items() if v > ALLOWED.get(k, 0)}
    detail = [f"{rel}:{line} in {f}(): {snip}" for rel, items in found
              for (f, line, snip) in items if (rel, f) in new]
    assert not new, (
        "A SUM over contracts' money blends master agreements' REGISTERED AMOUNT into "
        "committed money (audit H1/C2). Use sc.committed()/sc.registered() "
        "(digitalscope.committed_sql/registered_sql) or FILTER (WHERE [NOT] <sql_is_master>):\n  "
        + "\n  ".join(detail))
    gone = {k: (ALLOWED[k], got.get(k, 0)) for k in ALLOWED if got.get(k, 0) < ALLOWED[k]}
    assert not gone, (f"fixed (or moved) allowlisted sums: lower or remove their ALLOWED entries {gone}")


def test_the_scan_covers_the_whole_site():
    """B2's offenders lived in api/routers/public_v1.py and top-level build scripts; a
    guard over two directories only would not have seen half of them."""
    seen = {rel for rel, _ in _files()}
    for must in ("api/routers/oce.py", "api/routers/public_v1.py", "api/mcp_server.py",
                 "api/main.py", "api/build_license_procurement.py", "agent/civic_agent.py"):
        assert must in seen, must


def test_a_contracts_list_sorts_amount_by_committed_money():
    found = [(rel, unsplit_amount_sorts(src)) for rel, src in _files() if rel.startswith("api/routers")]
    got = _tally(found)
    assert got == ALLOWED_SORTS, (
        "a contracts list's `amount` sort orders by raw award money, so masters' registered "
        "amounts sort among committed rows and the order disagrees with the printed figure "
        f"(audit C3/C4). Use sc.committed('c'). got {got}, allowed {ALLOWED_SORTS}")


# --- the guard's own checks: it must see the shapes it exists to catch ------------

def test_the_guard_catches_a_blend_and_accepts_each_safe_spelling():
    bad = '''
async def f(sc):
    q = f"SELECT c.agency, SUM({sc.value('c')}) AS total FROM {sc.table()} c GROUP BY 1"
    money = f"({sc.value('c')})::float8"
    q2 = f"SELECT COALESCE(SUM({money}), 0) FROM contracts c"
    q3 = "SELECT SUM(award_amount) FROM contracts"
    q4 = f"SELECT agency, SUM({contractgrain.VALUE}) FROM ({contractgrain.current_sql()}) c GROUP BY 1"
    reg, val = contractgrain.REGISTERED, contractgrain.VALUE
    q5 = f"SELECT SUM({val}) FILTER (WHERE {reg}) FROM t c"
'''
    assert len(unsplit_money_sums(bad, "x")) == 5
    good = '''
async def f(sc):
    master = contractkind.sql_is_master('c.contract_id')
    money = f"({sc.value('c')})::float8"
    a = f"SELECT SUM({sc.committed('c')}), SUM({sc.registered('c')}) FROM t c"
    b = f"SELECT COALESCE(SUM({money}) FILTER (WHERE NOT {master}), 0) FROM t c"
    c = f"SELECT SUM({sc.value('c')}) FILTER (WHERE {contractkind.sql_is_master('c.contract_id')}) FROM t c"
    d = "SELECT SUM(check_amount) FROM spending"
'''
    assert unsplit_money_sums(good, "x") == []


def test_the_scope_helpers_exclude_and_isolate_masters():
    import importlib.util
    import sys
    import types
    spec = importlib.util.spec_from_file_location("_ck_real", os.path.join(API, "modules", "contractkind.py"))
    ck = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ck)
    sys.modules.setdefault("modules.errfmt", types.SimpleNamespace(exc_str=str))
    spec = importlib.util.spec_from_file_location("_ds_real", os.path.join(API, "modules", "digitalscope.py"))
    ds = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ds)
    pkg = sys.modules.get("modules")
    old = getattr(pkg, "contractkind", None)
    pkg.contractkind = ck
    try:
        committed = ds.committed_sql("derived", "c")
        registered = ds.registered_sql("derived", "c")
    finally:
        pkg.contractkind = old
    master = ck.sql_is_master("c.contract_id")
    assert committed == f"(CASE WHEN {master} THEN NULL ELSE coalesce(c.current_amount, c.award_amount) END)"
    assert registered == f"(CASE WHEN {master} THEN coalesce(c.current_amount, c.award_amount) ELSE NULL END)"
