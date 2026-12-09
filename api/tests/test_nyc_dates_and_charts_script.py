"""The dashboard's deadlines run on New York's date, and the spending-charts
generator runs on its own (owner, 2026-10-09)."""
import datetime
import importlib.util
import os
import subprocess
import sys

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


md = _load('mydashboard_nyc', 'modules/mydashboard.py')


class _Clock(datetime.datetime):
    """datetime whose now() is a fixed UTC instant, converted like the real one."""
    FIXED = datetime.datetime(2026, 10, 10, 2, 0, tzinfo=datetime.timezone.utc)   # 10 pm Oct 9 in NYC

    @classmethod
    def now(cls, tz=None):
        return cls.FIXED.astimezone(tz) if tz else cls.FIXED.replace(tzinfo=None)


def test_today_is_new_yorks_date_not_utcs(monkeypatch):
    monkeypatch.setattr(md.datetime, 'datetime', _Clock)
    assert md.nyc_today() == datetime.date(2026, 10, 9)


def test_a_solicitation_due_today_in_new_york_stays_in_do_next_after_8pm(monkeypatch):
    """At 02:00 UTC on Oct 10 it is still Oct 9 in New York: a solicitation due
    Oct 9 is due today, not past (UTC's date dropped it from 8 pm Eastern)."""
    monkeypatch.setattr(md.datetime, 'datetime', _Clock)
    row = {'kind': 'upcoming', 'id': '03227Y0084', 'title': 'Zerto application',
           'decision': {'date': '2026-10-09', 'months_away': 0.0, 'basis': 'responses due'}}
    assert md.opportunity_items([row], md.nyc_today()), 'due today in NYC must stay listed'
    assert not md.opportunity_items([row], datetime.date(2026, 10, 10)), 'the UTC date would drop it'


def test_the_dashboard_router_takes_today_from_the_one_owner():
    src = open(os.path.join(ROOT, 'routers', 'review.py')).read()
    assert 'md.nyc_today()' in src
    start = src.index('md.opportunity_items(')
    window = src[max(0, start - 3000):start]
    assert 'datetime.date.today()' not in window, 'the dashboard ranks by UTC date again'


def test_the_spending_charts_script_imports_its_modules_when_run_alone():
    """#707's deploy order ran it standalone and it died: ModuleNotFoundError: postgrex."""
    code = ("import runpy, sys; sys.argv=['x']; "
            "g = runpy.run_path('generate_spending_charts.py', run_name='not_main'); "
            "import importlib.util as u; print('ok' if u.find_spec('postgrex') else 'missing')")
    env = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
    r = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 0 and 'ok' in r.stdout, r.stderr[-800:]
