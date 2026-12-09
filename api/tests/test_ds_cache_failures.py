"""A failed api answer is never cached for 24 hours in the Digital Services section.

⚠⚠ Measured 2026-09-24, deploying #436: `cache:clear` ran while the api was
still warming, the first visitor's `/oce/digital-reform/all` came back failed
(`DatabookAPI::reqOCE` returns `false`, and `Cache::remember` stores `false`),
and it was served for 24h: the Overview drew 5 of 7 charts and the Vendors
page lost its pie. Reproduced on the local stack (api stopped, one visit, api
started): 5/7 before the fix, 9/9 after, with 0 extra `/all` calls once warm.
"""

import os
import re

ROOT = os.path.join(os.path.dirname(__file__), '..', '..')
CTRL = open(os.path.join(ROOT, 'app/app/Http/Controllers/ProcurementController.php')).read()


def _fn(name):
    i = CTRL.index(f'function {name}(')
    j = CTRL.find('\n    public function ', i + 10)
    k = CTRL.find('\n    private ', i + 10)
    ends = [x for x in (j, k) if x > 0]
    return CTRL[i:min(ends)]


def test_the_section_caches_only_through_the_validating_helper():
    for fn in ('_overviewViewData', 'digitalReformViewData'):   # Home's and the story's data
        body = _fn(fn)
        assert 'Cache::remember(' not in body, f'{fn} caches with Cache::remember again'
        assert '_rememberValid(' in body


def test_a_rejected_payload_is_kept_for_a_minute_at_most():
    h = _fn('_rememberValid')
    assert '$valid($value) ? $ttl : $failTtl' in h
    assert re.search(r'int \$failTtl = (\d+)\)', h) and int(re.search(r'int \$failTtl = (\d+)\)', h).group(1)) <= 60
    assert "if ($hit !== null)" in h, 'a cached value must be served before refetching'


def test_the_all_payload_must_carry_stats_and_composition():
    v = _fn('digitalReformViewData')
    assert "isset($d['stats'], $d['composition'])" in v


def test_every_overview_block_rejects_an_unavailable_answer():
    body = _fn('_overviewViewData')
    for key in ('digital_reform_ma_ceiling', 'digital_reform_licenses_story_v5',
                'digital_reform_masters_story_v3', 'digital_reform_ov_products_v3'):
        i = body.index(f"'{key}'")
        block = body[i:body.index('});', i)]
        assert 'self::_served(' in block, f'{key} would cache an {{"available": false}} answer'
    served = _fn('_served')
    assert "($d['available'] ?? true) !== false" in served and "isset($d['detail'])" in served
