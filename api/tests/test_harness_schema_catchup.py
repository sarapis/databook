"""deploy/authentik/dev/schema_catchup.py reads the contracts columns from the
loader's own DDL, so the harness catch-up can never lag a new column (2026-10-05:
#607 added pending_end_date, the harness lacked it, two checks broke)."""
import importlib.util
import os

REPO = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))


def _catchup():
    spec = importlib.util.spec_from_file_location(
        '_schema_catchup', os.path.join(REPO, 'deploy/authentik/dev/schema_catchup.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_it_knows_every_column_the_loader_writes():
    import ast
    src = open(os.path.join(REPO, 'api/data_scheduler.py'), encoding='utf-8').read()
    tree = ast.parse(src)
    cols = next(ast.literal_eval(n.value) for n in tree.body
                if isinstance(n, ast.Assign) and any(getattr(t, 'id', '') == '_CONTRACTS_COLS' for t in n.targets))
    names = [c for c, _ in _catchup().loader_columns()]
    assert names == cols, 'the DDL the catch-up reads and the loader\'s column list disagree'
    assert {'pending_end_date', 'pending_amount', 'row_end_date', 'registration_date'} <= set(names)


def test_every_column_has_a_type():
    assert all(t for _, t in _catchup().loader_columns())
