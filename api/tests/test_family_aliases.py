"""One family per folded key, and a retired family slug always resolves (Group H, P-a).

Measured 2026-10-20: 14 pairs of families differed only by a space (`Elastic Search` /
`Elasticsearch`, `Q-Matic` / `Qmatic`, `Bomgar/BeyondTrust` / `BOMGAR Beyond Trust`…),
and `OpenText LiquidOffice` escaped its own curated row, because the builder's norm()
keeps spaces. Folding them retires slugs, and nothing remembered where a retired slug
went: the only fallback was a spelling match that misses curated family names.

⚠ conftest.py replaces `modules` with a MagicMock, so familyslug is loaded BY PATH.
"""
import importlib.util
import os
import re

HERE = os.path.dirname(__file__)
API = os.path.realpath(os.path.join(HERE, '..'))
ROOT = os.path.realpath(os.path.join(API, '..'))

_spec = importlib.util.spec_from_file_location('familyslug_p', os.path.join(API, 'modules', 'familyslug.py'))
fs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fs)
assert callable(fs.fold_key) and not hasattr(fs.fold_key, 'assert_called')


def _src(*p):
    return open(os.path.join(ROOT, *p), encoding='utf-8').read()


# The 14 measured pairs, plus the curated-row escape. Each must be ONE key.
MEASURED_PAIRS = [
    ('Deep Freeze', 'DeepFreeze'), ('Articulate 360', 'Articulate360'),
    ('PrinterLogic', 'Printer Logic'), ('LawManager', 'Law Manager'), ('XMedius', 'X-Medius'),
    ('PC Law/Time Matters', 'PCLaw / Time Matters'), ('S-Docs', 'SDOCS'), ('Blue Coat', 'BlueCoat'),
    ('Bomgar/BeyondTrust', 'BOMGAR Beyond Trust'), ('OfficeSpace Software', 'Office Space Software'),
    ('Qmatic', 'Q-Matic'), ('ExploreLearning', 'Explore Learning'), ('Elastic Search', 'Elasticsearch'),
    ('OpenText Content Suite', 'Open Text Content Suite'),
    ('OpenText LiquidOffice', 'OpenText Liquid Office'),
]


def test_every_measured_space_pair_folds_to_one_key():
    for a, b in MEASURED_PAIRS:
        assert fs.fold_key(a) == fs.fold_key(b), (a, b)


def test_the_key_still_separates_different_products():
    assert fs.fold_key('Quest') != fs.fold_key('Quest Toad')
    assert fs.fold_key('Oracle') != fs.fold_key('Oracle CRM')


def test_the_builder_groups_and_matches_curated_rows_on_the_folded_key():
    src = _src('api', 'build_license_families.py')
    assert 'return familyslug.fold_key(norm(s))' in src
    assert 'by_norm[family_key(r["p"])]' in src, "grouping must use the folded key"
    assert 'out[family_key(raw)]' in src, "curated rows must be keyed on the folded key"
    # product_norm keeps norm() per spelling: the product-class overrides key on it.
    assert 'records.append([raw, norm(raw),' in src
    assert 'familyslug.canonical_names(fam_info)' in src, \
        "two family NAMES sharing a key (curated vs auto) must fold onto one"


def test_canonical_names_prefers_curated_then_most_contracts():
    got = fs.canonical_names({'Elasticsearch': (False, 9), 'Elastic Search': (False, 1)})
    assert got == {'Elasticsearch': 'Elasticsearch', 'Elastic Search': 'Elasticsearch'}
    got = fs.canonical_names({'OpenText LiquidOffice': (False, 5), 'OpenText Liquid Office': (True, 1)})
    assert set(got.values()) == {'OpenText Liquid Office'}
    # deterministic on a tie
    a = fs.canonical_names({'Q-Matic': (False, 2), 'Qmatic': (False, 2)})
    b = fs.canonical_names(dict(reversed(list({'Q-Matic': (False, 2), 'Qmatic': (False, 2)}.items()))))
    assert a == b


PREV = [('Elastic Search', 'elastic-search', 1), ('Elasticsearch', 'elasticsearch', 9),
        ('Admins Software', 'admins-software', 3), ('Gone Product', 'gone-product', 1),
        ('Microsoft 365', 'microsoft', 50)]
NEW = {'Elastic Search': 'elasticsearch', 'Elasticsearch': 'elasticsearch',
       'Admins Software': 'unidentified', 'Microsoft 365': 'microsoft'}


def test_an_absorbed_slug_points_at_the_family_that_took_its_products():
    got = fs.compute_aliases(PREV, NEW, {}, {'unidentified'})
    assert got['elastic-search'] == 'elasticsearch'
    assert 'microsoft' not in got, "a live slug is never an alias"
    assert 'gone-product' not in got, "a slug whose products vanished has nowhere to go"
    assert 'admins-software' not in got, "a generic bucket is never a redirect target"


def test_the_majority_of_old_products_decides_and_ties_are_deterministic():
    prev = [('A1', 'a', 1), ('A2', 'a', 5)]
    assert fs.compute_aliases(prev, {'A1': 'x', 'A2': 'y'}) == {'a': 'y'}
    prev = [('A1', 'a', 2), ('A2', 'a', 2)]
    assert fs.compute_aliases(prev, {'A1': 'y', 'A2': 'x'}) == {'a': 'x'}


def test_existing_aliases_are_kept_repointed_without_chains_and_dropped_when_live_again():
    # keefe was retired earlier into `elastic-search`; this rebuild retires that too.
    existing = {'keefe-old': 'elastic-search', 'came-back': 'elasticsearch', 'dead': 'nowhere'}
    new = dict(NEW, **{'Came Back': 'came-back'})
    got = fs.compute_aliases(PREV, new, existing, {'unidentified'})
    assert got['keefe-old'] == 'elasticsearch', "an alias whose target retired is re-pointed, never chained"
    assert 'came-back' not in got, "a slug that is live again is no longer an alias"
    assert 'dead' not in got, "an alias that cannot be followed is dropped"
    assert all(v in set(new.values()) for v in got.values()), "every alias lands on a live slug"


def test_the_builder_writes_aliases_from_the_table_it_replaces_in_one_transaction():
    src = _src('api', 'build_license_families.py')
    assert 'CREATE TABLE IF NOT EXISTS license_family_alias' in src
    body = src[src.index('async with conn.transaction():'):]
    i_prev = body.index('SELECT product_raw, slug, family, contracts FROM license_family')
    i_alias = body.index('INSERT INTO license_family_alias')
    i_trunc = body.index('TRUNCATE license_family')
    assert i_prev < i_alias < i_trunc, "aliases must be computed from the old table before it is truncated"


def test_the_family_endpoint_follows_an_alias_before_it_404s_and_mcp_follows_moved_to():
    router = _src('api', 'routers', 'licenses.py')
    body = router[router.index('async def family(slug: str):'):]
    body = body[:body.index('"no such family"')]
    assert 'await _alias_target(slug, data["rows"])' in body
    assert 'FROM license_family_alias WHERE old_slug = $1' in router
    mcp = _src('api', 'mcp_server.py')
    res = mcp[mcp.index('async def _ds_resolve_family'):]
    res = res[:res.index('lic = await _ds_get("/oce/licenses")')]
    assert '.get("moved_to")' in res, "the MCP family tools must follow a retired slug"


def test_the_weekly_check_measures_both_on_prod():
    src = _src('api', 'site_consistency.py')
    assert 'def no_two_families_differ_only_by_spacing_or_punctuation' in src
    assert 'def every_retired_family_slug_redirects_to_a_live_family' in src
    assert re.search(r'FROM license_family_alias', src)
