"""Every Gemini batch job has a --dry-run that calls the model and writes NOTHING
(owner, 2026-10-01; Python stage 3 needs it to prove google-genai 2.x before the
monthly licence cron does it for real).

Enforced structurally: in each script, every database write (`.execute(`,
`.executemany(`, `.copy_*`) and every file opened for writing sits inside ONE guard
function, and that function's first statement is `if DRY_RUN: return`. A write
added anywhere else fails here, which is the only way a dry run can stay dry
without a database to run it against. `--limit` alone still writes.
"""
import ast
import os

import pytest

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# script -> the guard functions allowed to write
JOBS = {
    "classify_digital_contracts.py": {"_save"},
    "classify_license_purchases.py": {"_write"},
    "describe_license_families.py": {"_write"},
    "verify_license_identities.py": {"_write_report"},
    "classify_solicitations.py": {"_save"},
    "classify_ai_coding.py": {"_write"},          # read-only unless --apply (plan step 5)
}
WRITE_ATTRS = {"execute", "executemany", "copy_records_to_table", "copy_to_table", "copy_from_query"}


def _tree(name):
    return ast.parse(open(os.path.join(API, name), encoding="utf-8").read(), name)


def _writes(tree):
    """(enclosing function name, line) for every write call in the module."""
    found = []

    def visit(node, fn):
        for child in ast.iter_child_nodes(node):
            here = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else fn
            if isinstance(child, ast.Call):
                f = child.func
                if isinstance(f, ast.Attribute) and f.attr in WRITE_ATTRS:
                    found.append((fn, child.lineno))
                if isinstance(f, ast.Name) and f.id == "open":
                    mode = child.args[1] if len(child.args) > 1 else next(
                        (k.value for k in child.keywords if k.arg == "mode"), None)
                    if isinstance(mode, ast.Constant) and any(c in str(mode.value) for c in "wax+"):
                        found.append((fn, child.lineno))
            visit(child, here)

    visit(tree, None)
    return found


@pytest.mark.parametrize("name", sorted(JOBS))
def test_every_write_goes_through_the_dry_run_guard(name):
    writes = _writes(_tree(name))
    assert writes, f"{name}: found no writes at all -- the scan is broken, not the script clean"
    stray = [(fn, ln) for fn, ln in writes if fn not in JOBS[name]]
    assert not stray, f"{name}: writes outside {sorted(JOBS[name])} would run in a dry run: {stray}"


@pytest.mark.parametrize("name", sorted(JOBS))
def test_each_guard_returns_first_when_dry(name):
    fns = {n.name: n for n in ast.walk(_tree(name)) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    for g in JOBS[name]:
        first = fns[g].body[0]
        assert (isinstance(first, ast.If) and isinstance(first.test, ast.Name) and first.test.id == "DRY_RUN"
                and isinstance(first.body[0], ast.Return)), f"{name}: {g} must open with `if DRY_RUN: return`"


@pytest.mark.parametrize("name", sorted(JOBS))
def test_the_flag_is_parsed_and_sets_the_module_global(name):
    src = open(os.path.join(API, name), encoding="utf-8").read()
    main = src[src.index("async def main("):]
    assert '"--dry-run"' in main and "DRY_RUN = args.dry_run" in main
    assert "global MODEL, DRY_RUN" in main, "without `global`, main sets a local and the guard never fires"
    assert "DRY_RUN = False" in src
