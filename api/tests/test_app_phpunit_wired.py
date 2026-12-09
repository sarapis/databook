"""The Laravel PHPUnit suite must exist AND run in CI.

Until 2026-09-25 app/tests held two Laravel stubs and nothing ran them, so "the
app has PHP tests" was true and meant nothing. A suite that CI never runs is the
same failure in a new place: a check you never see run is not coverage.
"""
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))


def _read(*p):
    with io.open(os.path.join(ROOT, *p), encoding='utf-8') as fh:
        return fh.read()


def test_ci_runs_the_phpunit_suite_in_the_integration_job():
    ci = _read('.github', 'workflows', 'ci.yml')
    job = ci[ci.index('integration-smoke:'):ci.index('prod-smoke:')]
    assert 'scripts/app-tests.sh' in job, 'CI no longer runs the Laravel PHPUnit suite'
    assert 'databook-laravel' in job, 'PHPUnit must run in the app image, not a host PHP'


def test_the_suite_is_real_tests_not_the_framework_stubs():
    found = []
    for base, _, files in os.walk(os.path.join(ROOT, 'app', 'tests')):
        for fn in files:
            if fn.endswith('Test.php'):
                src = io.open(os.path.join(base, fn), encoding='utf-8').read()
                found.append((fn, len(re.findall(r'public function test', src))))
    assert ('ExampleTest.php', 1) not in found, 'the Laravel stub tests are back'
    assert sum(n for _, n in found) >= 5, f'the PHPUnit suite is nearly empty: {found}'


def test_the_runner_never_installs_into_the_checkout():
    sh = _read('scripts', 'app-tests.sh')
    assert 'cp -a /src /tmp/apptest' in sh and 'cd /tmp/apptest' in sh
    assert sh.index('cd /tmp/apptest') < sh.index('composer install'), \
        'composer would install dev deps into the mounted checkout'
