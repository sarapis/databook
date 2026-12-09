"""/procurement stops waiting for /oce/dashboard/stats well before the smoke's cap.

Until 2026-10-19 the page waited up to 90 s for the stats call while
scripts/frontend-smoke.sh gives each page 40 s, so under CI load /procurement read
`000` (main failed it twice that evening, at 22:30 and 22:39 UTC). And its fallback
printed "0" in every tile: a slow api read as "0 contracts".

Measured with a fake api that holds /oce/dashboard/stats for 60 s, the page through
the app's HTTP kernel: before 60.1 s with "0" tiles; after 10.1 s, "—" tiles and
"not available right now". Warm, prod answers the call in 0.005 s from its cache.
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


CTRL = _read("app", "app", "Http", "Controllers", "ProcurementController.php")
VIEW = _read("app", "resources", "views", "procurement", "index.blade.php")
SMOKE = _read("scripts", "frontend-smoke.sh")


def _index():
    body = CTRL[CTRL.index("public function index(Request $request)"):]
    return body[:body.index("\n    public function ")]


def test_the_page_waits_less_than_the_smoke_allows_a_page():
    wait = int(re.search(r"public const STATS_WAIT = (\d+);", CTRL).group(1))
    cap = int(re.search(r"--max-time (\d+)", SMOKE).group(1))
    assert wait <= 15, "a visitor should not wait longer than the page's other calls"
    assert wait < cap / 2, f"STATS_WAIT {wait}s must sit well under the smoke's {cap}s per page"
    assert "DatabookAPI::reqOCE('/oce/dashboard/stats', self::STATS_WAIT)" in _index()


def test_a_failed_call_is_unavailable_never_zero():
    body = _index()
    assert "$statsUnavailable = !$stats || !is_array($stats);" in body
    assert "'statsUnavailable' => $statsUnavailable," in body
    assert "not available right now" in VIEW
    # No tile formats the raw stat: each goes through the unavailable-aware $tile().
    assert not re.search(r"number_format\(\$stats\['(contracts|vendors|solicitations|agencies)'\]\)", VIEW)
    assert VIEW.count("$tile('") == 4 and "$na ? '—' :" in VIEW
