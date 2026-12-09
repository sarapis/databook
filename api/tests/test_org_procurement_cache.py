"""An organisation's procurement page never keeps a failed api call (review M11; fixed 2026-11-14 M4).

`Cache::remember("org_procurement_…", 86400, fn () => reqOCE(…))` stored reqOCE's `false` (a
timeout, a 503) for 24 hours, so one slow call showed "no procurement data" for a day. The fetch
now goes through `App\\Custom\\LastGood`, which keeps only a payload its validator accepts (the
api's answer, or its "Agency not found"); a failure serves the last good payload or the 503 page
and is retried after a minute. The same rule as the Digital Services pages' `_rememberValid`
(test_ds_cache_failures.py). This pins the controller to it; it fails on the code before #M4.
"""
import os
import re

ROOT = os.path.join(os.path.dirname(__file__), '..', '..')
CTRL = open(os.path.join(ROOT, 'app/app/Http/Controllers/Organizations.php')).read()
LAST_GOOD = open(os.path.join(ROOT, 'app/app/Custom/LastGood.php')).read()


def _procurement_fetch() -> str:
    i = CTRL.index('"org_procurement_"')
    return CTRL[CTRL.rindex('$data', 0, i):CTRL.index(';', CTRL.index('fn ($v)', i)) + 1]


def test_no_api_answer_in_the_controller_is_cached_with_cache_remember():
    assert 'Cache::remember(' not in CTRL, (
        'Cache::remember stores reqOCE\'s false like any value: cache only a validated payload '
        '(App\\Custom\\LastGood, or a Cache::put behind a check)')


def test_the_procurement_payload_is_kept_only_when_valid():
    fetch = _procurement_fetch()
    assert 'LastGood::fetch(' in fetch
    valid = fetch[fetch.index('fn ($v)'):]
    assert 'is_array($v)' in valid, 'the validator must refuse reqOCE\'s false'
    assert "isset($v['agency'])" in valid, 'a 503 body ({"detail": …}) must not pass as an answer'


def test_a_failure_is_the_unavailable_page_not_an_empty_profile():
    after = CTRL[CTRL.index('"org_procurement_"'):]
    assert re.search(r'if \(!is_array\(\$data\)\)\s*\\App\\Custom\\Unavailable::abort\(', after)


def test_last_good_keeps_a_rejected_value_only_for_the_retry_window():
    settle = LAST_GOOD[LAST_GOOD.index('private static function settle'):]
    assert 'if ($valid($value))' in settle
    # The long-lived copies are written only inside the valid branch.
    valid_branch = settle[settle.index('if ($valid($value))'):settle.index('$kept =')]
    assert '$freshTtl' in valid_branch and '$keepFor' in valid_branch
    rest = settle[settle.index('$kept ='):]
    assert '$keepFor' not in rest and '$freshTtl' not in rest and '$retryAfter' in rest
