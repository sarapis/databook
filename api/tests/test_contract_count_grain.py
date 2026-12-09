"""No SQL counts or sums CONTRACTS over the raw `contracts` table, which holds one row per
AMENDMENT.

⚠⚠ THE CLASS (audit B2, 2026-10-20): `contracts` carries every amendment and change
order as its own row (63,022 rows for 43,359 contracts on prod, 2026-10-20), and each
amendment RESTATES the contract's figure. A `count(*)` over it counts amendments as
contracts and a `SUM(award_amount)` adds one contract up once per amendment. /procurement
read "63,022 Contracts", /procurement/agencies counted `DISTINCT ctr_id` (one per
amendment), the public v1 org summary counted rows, and the contracts explorer listed
each amendment as a contract. CLAUDE.md's rule: dedupe on coalesce(contract_id, ctid)
keeping the largest current_amount — `modules/contractgrain.current_sql()`.

THE RULE, over every SQL string literal in api/routers/, api/modules/, api/main.py,
api/mcp_server.py and agent/: a string that reads `FROM contracts` (the table itself, not
`contracts_*`) and aggregates contracts with it — `count(*)`, `count(1)`, a count of
`ctr_id`, or a SUM of contract money — must go through the contract grain (a `DISTINCT ON`,
`contractgrain.current_sql(` / `.KEY`, or `_CONTRACT_KEY`). Anything else is listed below
with its reason, by exact count, so the list only shrinks.
"""
import ast
import os
import re

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
ROOT = os.path.dirname(API)
SCAN = ("api/routers", "api/modules", "agent")
SCAN_FILES = ("api/main.py", "api/mcp_server.py")

RAW = re.compile(r"(?i)\bFROM\s+contracts\b(?!_)")
AGG = re.compile(r"(?i)\bcount\s*\(\s*(\*|1|(DISTINCT\s+)?(\w+\.)?ctr_id)\s*\)"
                 r"|\bsum\s*\([^)]*(current_amount|award_amount|\{[^}]*VALUE[^}]*\})")
GRAIN = re.compile(r"DISTINCT ON|current_sql\(|contractgrain\.KEY|_CONTRACT_KEY")

# (file, function) -> number of raw-grain aggregates there, and why each may stay.
ALLOWED = {
    # LEGITIMATE. A diagnostic that counts how many licence contracts HAVE several
    # rows (RAW-CONTRACTS-JOIN-OK in the source): the rows are what it measures.
    ("api/routers/licenses.py", "_load"): 1,
    # LEGITIMATE. An admin rename's impact: the number of ROWS the rename rewrites.
    ("api/routers/org_admin.py", "_rename_impact"): 1,
    # LEGITIMATE. A reviewer panel's title -> contract link: `n` > 1 withholds the
    # link as ambiguous (fails safe), and is never printed as a number of contracts.
    ("api/modules/reviewqueue.py", "_title_rows"): 1,
    # LEGITIMATE. Masters still in approval (audit M3): it GROUPS BY contract_id itself
    # (one row per contract, its largest figure) because "never registered" needs every
    # amendment row (`NOT bool_or(registered)`), which current_sql()'s one row cannot say.
    ("api/routers/oce.py", "get_digital_reform_masters"): 1,
}


def _files():
    for d in SCAN:
        for dp, _, names in os.walk(os.path.join(ROOT, d)):
            for n in sorted(names):
                if n.endswith(".py"):
                    p = os.path.join(dp, n)
                    yield os.path.relpath(p, ROOT), open(p, encoding="utf-8").read()
    for rel in SCAN_FILES:
        yield rel, open(os.path.join(ROOT, rel), encoding="utf-8").read()


def raw_grain_aggregates(text):
    """[(function, line, snippet)] for each SQL literal that aggregates the raw table."""
    tree = ast.parse(text)
    funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]

    def fn(line):
        best = None
        for f in funcs:
            if f.lineno <= line <= f.end_lineno and (best is None or f.lineno > best.lineno):
                best = f
        return best.name if best else "<module>"

    skip = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.JoinedStr):
            skip.update(id(v) for v in n.values)
    out = []
    for n in ast.walk(tree):
        if id(n) in skip:
            continue
        if not (isinstance(n, ast.JoinedStr) or (isinstance(n, ast.Constant) and isinstance(n.value, str))):
            continue
        seg = ast.get_source_segment(text, n) or ""
        if RAW.search(seg) and AGG.search(seg) and not GRAIN.search(seg):
            out.append((fn(n.lineno), n.lineno, re.sub(r"\s+", " ", seg)[:120]))
    return out


def test_no_sql_counts_or_sums_contracts_at_amendment_grain():
    got, detail = {}, []
    for rel, text in _files():
        for f, line, snip in raw_grain_aggregates(text):
            got[(rel, f)] = got.get((rel, f), 0) + 1
            detail.append((rel, f, f"{rel}:{line} in {f}(): {snip}"))
    new = {k for k, v in got.items() if v > ALLOWED.get(k, 0)}
    assert not new, (
        "SQL counts or sums CONTRACTS over the raw `contracts` table, one row per AMENDMENT "
        "(audit B2): go through contractgrain.current_sql() (each contract once):\n  "
        + "\n  ".join(d for rel, f, d in detail if (rel, f) in new))
    gone = {k: (v, got.get(k, 0)) for k, v in ALLOWED.items() if got.get(k, 0) < v}
    assert not gone, f"fixed (or moved) allowlisted aggregates: lower or remove {gone}"


def test_the_guard_sees_the_shapes_it_exists_to_catch():
    bad = '''
async def f():
    a = "SELECT count(*) as c FROM contracts"
    b = """SELECT agency, COUNT(DISTINCT c.ctr_id) AS n, SUM(c.award_amount) FROM contracts c GROUP BY 1"""
    c = f"SELECT count(*) as c FROM contracts {where_str}"
    d = f"SELECT SUM({contractgrain.VALUE}) FROM contracts WHERE agency = $1"
'''
    assert len(raw_grain_aggregates(bad)) == 4
    good = '''
async def f():
    a = f"SELECT count(*) FROM ({contractgrain.current_sql()}) c"
    b = "SELECT count(*) FROM contracts_staging"
    c = "SELECT COUNT(DISTINCT vendor_name) FROM contracts"
    d = f"SELECT count(DISTINCT {contractgrain.KEY}) FROM contracts"
    e = "SELECT * FROM (SELECT DISTINCT ON (contract_id) * FROM contracts ORDER BY 1) x"
'''
    assert raw_grain_aggregates(good) == []
