"""ONE date format site-wide, "March 31, 2030" (owner, 2026-12-04): one rule in three languages.

api/modules/datetext.py writes the api's sentences and emails; its twins are App\\Custom\\DateText (the pages) and
DBDate in app/public/js/db-date.js (the scripts). All three answer one table of cases,
app/tests/fixtures/date-text.json: this file runs the Python and the JS against it (the app's DateTextTest runs
the PHP).
"""
import importlib.util
import io
import json
import os
import shutil
import subprocess

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))


def _read(*p):
    return io.open(os.path.join(ROOT, *p), encoding='utf-8').read()


spec = importlib.util.spec_from_file_location('_datetext', os.path.join(ROOT, 'api', 'modules', 'datetext.py'))
DT = importlib.util.module_from_spec(spec)
spec.loader.exec_module(DT)

CASES = json.loads(_read('app', 'tests', 'fixtures', 'date-text.json'))
PY = {'date': DT.date, 'dateTime': DT.date_time, 'month': DT.month, 'monthDay': DT.month_day,
      'order': DT.order, 'sentence': DT.sentence}


def test_the_python_rule_answers_every_shared_case():
    bad = [(k, a, PY[k](a), b) for k in PY for a, b in CASES[k] if PY[k](a) != b]
    assert bad == []
    assert DT.date(None) is None and DT.order(None) == ''


def test_the_owners_example_is_in_the_table():
    assert dict(CASES['date'])['2030-03-31'] == 'March 31, 2030'
    assert dict(CASES['date'])['03/31/2030'] == 'March 31, 2030'


def test_python_dates_and_datetimes_are_read_too():
    import datetime as dt
    assert DT.date(dt.date(2030, 3, 31)) == 'March 31, 2030'
    assert DT.date_time(dt.datetime(2026, 12, 4, 15, 5, tzinfo=dt.timezone.utc)) == 'December 4, 2026, 10:05 am'
    # a datetime at midnight is a DATE, read as written (a midnight-UTC value is not the evening before)
    assert DT.month(dt.datetime(2028, 3, 1, tzinfo=dt.timezone.utc)) == 'March 2028'


def test_the_js_twin_reads_a_midnight_date_object_as_its_day():
    if not shutil.which('node'):
        pytest.skip('node not installed')
    script = ("var window = {}; %s\nconsole.log(JSON.stringify([window.DBDate.month(new Date('2028-03-01')),"
              " window.DBDate.date(new Date(Date.UTC(2026, 11, 4, 15, 5)))]));") % _read('app', 'public', 'js', 'db-date.js')
    out = json.loads(subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True).stdout)
    assert out == ['March 2028', 'December 4, 2026']


def test_the_js_twin_answers_every_shared_case():
    if not shutil.which('node'):
        pytest.skip('node not installed')
    script = ("var window = {}; %s\nvar C = %s, bad = [];"
              "['date','dateTime','month','monthDay','order','sentence'].forEach(function (k) { C[k].forEach(function (c) {"
              " var got = window.DBDate[k](c[0]); if (got !== c[1]) bad.push([k, c[0], got, c[1]]); }); });"
              "bad.push(['null', window.DBDate.date(null), window.DBDate.order(null)]);"
              "console.log(JSON.stringify(bad));") % (_read('app', 'public', 'js', 'db-date.js'), json.dumps(CASES))
    out = json.loads(subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True).stdout)
    assert out == [['null', None, '']], out


def test_every_page_loads_the_js_twin():
    assert "js/db-date.js" in _read('app', 'resources', 'views', 'sub', 'head.blade.php')
