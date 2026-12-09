"""A name or a building's address in normal case: ONE rule in three languages (owner, 2026-12-04).

"121 CENTRAL PARK WEST" reads "121 Central Park West" on every page, map, follow label and email, and an owner
"THE HENDRIK CONDOMINIUM" reads "The Hendrik Condominium" on /building and /owner as on /my/places. The rule is
api/modules/displaycase.py (name(), address()); its twins are App\\Custom\\DisplayCase::name/address (the pages,
through PlaceLabel / <x-db.place>) and js/db-display-case.js (the maps' DBMapShell.ui.place/name/address and the
address search). All three are pinned to one table of cases, app/tests/fixtures/display-case.json: this file runs
the Python and the JS against it (the app's DisplayCaseTest runs the PHP) and checks the twins' word lists are the
Python's, word for word. Display only: keys, lookups and search keep the City's spelling.
"""
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
API = os.path.join(ROOT, 'api')


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


DC = _load('_display_case_twins', 'modules/displaycase.py')


def _read(*p):
    return io.open(os.path.join(ROOT, *p), encoding='utf-8').read()


CASES = json.loads(_read('app', 'tests', 'fixtures', 'display-case.json'))
JS = os.path.join('app', 'public', 'js', 'db-display-case.js')
PHP = os.path.join('app', 'app', 'Custom', 'DisplayCase.php')


def test_the_python_rule_answers_every_shared_case():
    for kind in ('address', 'name'):
        for before, after in CASES[kind]:
            assert getattr(DC, kind)(before) == after, (kind, before)
    assert DC.address(None) is None and DC.name(None) is None


def test_the_shared_table_covers_the_owners_examples():
    addresses = dict(CASES['address'])
    assert addresses['121 CENTRAL PARK WEST'] == '121 Central Park West'
    assert addresses['W 72ND ST'] == 'W 72nd St' and addresses['12A ORCHARD ST'] == '12A Orchard St'
    assert dict(CASES['name'])['THE HENDRIK CONDOMINIUM'] == 'The Hendrik Condominium'
    assert len(CASES['address']) >= 20


def test_the_js_twin_answers_every_shared_case():
    if not shutil.which('node'):
        pytest.skip('node not installed')
    script = ("var window = {}; %s\nvar C = %s, bad = [];"
              "['address', 'name'].forEach(function (k) { C[k].forEach(function (c) {"
              " var got = window.DBDisplayCase[k](c[0]); if (got !== c[1]) bad.push([k, c[0], got, c[1]]); }); });"
              "bad.push(['null', window.DBDisplayCase.address(null), window.DBDisplayCase.name(null)]);"
              "console.log(JSON.stringify(bad));") % (_read(JS), json.dumps(CASES))
    out = json.loads(subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True).stdout)
    assert out == [['null', None, None]], out


def _list(src, name):
    m = re.search(name + r' = "([^"]*)"', src)
    assert m, name
    return m.group(1).split()


def test_the_twins_word_lists_are_the_pythons():
    want = {'NAME_ACRONYMS': sorted(DC.ACRONYMS),
            'NAME_ABBREVIATIONS': sorted(f'{k}={v}' for k, v in DC._ABBREVIATIONS.items()),
            'ADDRESS_WORDS': sorted(f'{k}={v}' for k, v in DC._ADDRESS_WORDS.items()),
            'NAME_SMALL': sorted(DC._SMALL)}
    for rel in (PHP, JS):
        src = _read(rel)
        for name, words in want.items():
            assert sorted(_list(src, name)) == words, (rel, name)


def test_every_owner_of_a_building_label_cases_through_the_one_rule():
    assert 'DisplayCase::address($a)' in _read('app', 'app', 'Custom', 'PlaceLabel.php')
    shell = _read('app', 'public', 'js', 'db-map-shell.js')
    assert 'window.DBDisplayCase' in shell and 'displayCase.address(a)' in shell
    assert 'NAME_ACRONYMS' not in shell, 'the maps read the one JS copy, js/db-display-case.js'
    assert "asset('js/db-display-case.js')" in _read('app', 'resources', 'views', 'sub', 'head.blade.php')
    addr = _read('app', 'public', 'js', 'db-address.js')
    assert 'DBDisplayCase.address' in addr and 'toLowerCase' not in addr, 'the address search has no title case of its own'
    # the api's building labels and DOB permit lines: never str.title() ("72Nd", "Mcdonald")
    assert 'fl.displaycase.address(' in _read('api', 'routers', 'follows.py')
    assert 'displaycase.address(" ".join(' in _read('api', 'modules', 'follows.py')
    assert '.strip().title()' not in _read('api', 'routers', 'follows.py')


# an owner-side name printed raw on the building or owner page: `{{ $ll['corp'] ?? '—' }}`
RAW_OWNER = re.compile(r"\{\{\s*\$(?:ll|corp|own\['landlord'\]|own\['corporate'\]|b\['assessment'\])\['(?:corp|head_officer|"
                       r"business_address|entity_name|ceo_name|registered_agent|owner)'\]")


def test_the_building_and_owner_pages_case_every_owner_name_and_business_address():
    for view in ('building.blade.php', 'owner.blade.php'):
        src = _read('app', 'resources', 'views', view)
        assert not RAW_OWNER.search(src), (view, RAW_OWNER.search(src).group(0))
        assert 'DisplayCase::name(' in src and 'DisplayCase::address(' in src, view
    assert 'DisplayCase::name(' in _read('app', 'app', 'Http', 'Controllers', 'Buildings.php'), "the owner page's title"


def test_the_guard_finds_a_raw_owner_name():
    assert RAW_OWNER.search("<dd>{{ $ll['corp'] ?? '—' }}</dd>")
    assert not RAW_OWNER.search("<dd>{{ \\App\\Custom\\DisplayCase::name($ll['corp'] ?? null) ?? '—' }}</dd>")


def test_the_districts_address_search_reads_the_one_rule():
    src = _read('app', 'resources', 'views', 'sub', 'address-districts-js.blade.php')
    assert 'DBDisplayCase.address' in src and 'toLowerCase' not in src
