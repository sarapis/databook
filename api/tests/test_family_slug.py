"""An old product-family URL follows its spelling to the family that holds it now."""
import ast
import importlib.util
import os

HERE = os.path.dirname(__file__)
API = os.path.realpath(os.path.join(HERE, '..'))
ROOT = os.path.realpath(os.path.join(API, '..'))

_spec = importlib.util.spec_from_file_location('familyslug', os.path.join(API, 'modules', 'familyslug.py'))
fs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fs)

KEEFE = [
    {"product": "Keefe Group Commissary Software", "slug": "keefe-commissary-software"},
    {"product": "Keefe Commissary Software", "slug": "keefe-commissary-software"},
    {"product": "Microsoft 365", "slug": "microsoft"},
]


def test_the_folded_keefe_spelling_moves_to_the_family_that_holds_it():
    assert fs.moved_to(KEEFE, "keefe-group-commissary-software") == "keefe-commissary-software"


def test_an_unknown_or_ambiguous_slug_never_redirects():
    assert fs.moved_to(KEEFE, "no-such-product") is None
    two = KEEFE + [{"product": "Keefe Group Commissary-Software", "slug": "other-family"}]
    assert fs.moved_to(two, "keefe-group-commissary-software") is None


def test_a_live_slug_is_not_its_own_redirect():
    assert fs.moved_to(KEEFE, "keefe-commissary-software") is None


def test_the_slug_rule_matches_the_family_builder():
    tree = ast.parse(open(os.path.join(API, 'build_license_families.py'), encoding='utf-8').read())
    ns = {'re': __import__('re')}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == 'slugify':
            exec(compile(ast.Module([node], []), 'b', 'exec'), ns)
    for name in ("Keefe Group Commissary Software", "SoundThinking (ShotSpotter)", "", "  --  "):
        assert ns['slugify'](name) == fs.slugify(name)


def test_the_page_301s_to_the_moved_slug_and_the_api_reports_it():
    ctl = open(os.path.join(ROOT, 'app', 'app', 'Http', 'Controllers', 'ProcurementController.php'),
               encoding='utf-8').read()
    body = ctl[ctl.index('function digitalReformLicenseFamily'):]
    body = body[:body.index('abort(404')]
    assert "moved_to" in body and ", 301)" in body
    router = open(os.path.join(API, 'routers', 'licenses.py'), encoding='utf-8').read()
    assert "familyslug.moved_to(data[\"rows\"], slug)" in router


def test_a_generic_spelling_never_redirects_to_the_unidentified_bucket():
    rows = KEEFE + [{"product": "Administrative Software", "slug": "unidentified", "is_generic": True}]
    assert fs.moved_to(rows, "administrative-software") is None
