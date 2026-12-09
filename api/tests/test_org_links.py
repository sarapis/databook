"""Org header links are absolute, and a non-numeric org id is a 404, not an outage.

⚠ Measured on prod 2026-09-30: `/organization/{junk}` answered the "briefly
unavailable" 503 to crawlers (23 of 179 requests in 24h: `www.UNDC.org`,
`@snpnyc`, `tel:311`, ...). Two causes:
  1. the org header printed stored values straight into href; 99 of 1,757 filled
     links have no scheme, so on a /organization/{id} page they were RELATIVE;
  2. the api answers a non-numeric id with 422, DatabookAPI::req returns false,
     and fetchOrg treated false as an outage (503 + Retry-After).
"""
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
HELPER = os.path.join(ROOT, 'app', 'app', 'Custom', 'OrgLinks.php')
CONTROLLER = os.path.join(ROOT, 'app', 'app', 'Http', 'Controllers', 'Organizations.php')
HEADER = os.path.join(ROOT, 'app', 'resources', 'views', 'sub', 'orgheader.blade.php')
PROFILE = os.path.join(ROOT, 'app', 'resources', 'views', 'organization.blade.php')

# (field, stored value, expected href) — the shapes found in wegov_orgs
CASES = [
    ("url", "https://www.nyc.gov/site/hra", "https://www.nyc.gov/site/hra"),
    ("url", "http://www.bryantpark.org", "http://www.bryantpark.org"),
    ("url", "www.UNDC.org", "https://www.UNDC.org"),
    ("url", "nyc.gov/ccrb", "https://nyc.gov/ccrb"),
    ("url", "www.NYC.gov/html/hra", "https://www.NYC.gov/html/hra"),
    ("url", "161bid.com", "https://161bid.com"),
    ("url", "  www.chinatown.nyc\n", "https://www.chinatown.nyc"),
    ("url", "170030013", None),                                   # an org id, not a link
    ("url", "Prospect Heights Democrats for Reform", None),      # a name
    ("url", "", None),
    ("url", None, None),
    ("url", "javascript:alert(1)", None),
    ("twitter", "@snpnyc", "https://twitter.com/snpnyc"),
    ("twitter", "\ntwitter.com/uaw", "https://twitter.com/uaw"),
    ("twitter", "https://twitter.com/NYCMayor", "https://twitter.com/NYCMayor"),
    ("facebook", "\nfacebook.com/uaw.union", "https://facebook.com/uaw.union"),
]


def _php(cases):
    if shutil.which("php") is None:
        pytest.skip("php unavailable")
    script = (f"require {json.dumps(HELPER)};"
              "$in = json_decode(stream_get_contents(STDIN), true); $out = [];"
              "foreach ($in as $c) $out[] = \\App\\Custom\\OrgLinks::href($c[0], $c[1]);"
              "echo json_encode($out);")
    p = subprocess.run(["php", "-r", script], input=json.dumps([[f, v] for f, v, _ in cases]),
                       capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def test_every_stored_shape_becomes_an_absolute_link_or_nothing():
    got = _php(CASES)
    for (f, v, want), g in zip(CASES, got):
        assert g == want, (f, v, g)
        assert g is None or re.match(r"^https?://", g), g   # never relative


def test_the_header_renders_url_twitter_facebook_through_the_helper():
    src = open(HEADER, encoding="utf-8").read()
    assert "@elseif (in_array($f, ['url', 'twitter', 'facebook']))" in src
    assert "\\App\\Custom\\OrgLinks::href($f, $org[$f] ?? null)" in src
    # the generic branch still serves mailto:/tel:/maps, whose prefixes make them absolute
    assert 'href="{{ $pp[1] }}{{ $org[$f] }}"' in src
    prof = open(PROFILE, encoding="utf-8").read()
    assert "OrgLinks::href('twitter', $org['twitter'])" in prof
    assert 'href="{{ $org[\'twitter\'] }}"' not in prof


def test_the_url_twitter_facebook_icons_have_no_prefix_so_they_need_the_helper():
    """If someone gives them a prefix again, the helper's branch is the one to revisit."""
    src = open(os.path.join(ROOT, 'app', 'app', 'Custom', 'OrgsDatasets.php'), encoding="utf-8").read()
    for f in ("url", "twitter", "facebook"):
        assert re.search(rf"'{f}' => \['[a-z0-9-]+', ''\]", src), f


def test_a_non_numeric_org_id_is_a_404_before_any_api_call():
    src = open(CONTROLLER, encoding="utf-8").read()
    fn = src[src.index("protected function fetchOrg($id)"):src.index("protected static function vendorActivity")]
    assert "if (!preg_match('~^[0-9]+$~', (string)$id))\n\t\t\tabort(404);" in fn
    assert fn.index("abort(404)") < fn.index('DatabookAPI::req("/get/orgs/profile/')


def test_a_project_page_with_a_malformed_org_id_still_renders():
    src = open(CONTROLLER, encoding="utf-8").read()
    assert "($orgId && ctype_digit((string)$orgId)) ? $this->fetchOrg($orgId) : null" in src


def test_a_digits_only_org_id_postgres_cannot_hold_is_a_404_before_any_api_call():
    """⚠ DATABOOK-API-3F: `/organization/2800000000` is all digits, so it passes
    the check above, and the api answers it 422 (wegov_orgs.id is an int4 —
    tests/test_int_id_range.py). `req` returns false on a 422, which fetchOrg
    would turn into the 503 + Retry-After. It must be a 404 first."""
    src = open(CONTROLLER, encoding="utf-8").read()
    fn = src[src.index("protected function fetchOrg($id)"):src.index("protected static function vendorActivity")]
    cond = "(strlen((string)$id) > 10 || (int)$id < 1 || (int)$id > 2147483647)"
    guard = f"if {cond}\n\t\t\tabort(404);"
    assert guard in fn
    assert fn.index(guard) < fn.index('DatabookAPI::req("/get/orgs/profile/')
    if shutil.which("php") is None:
        return
    for value, rejected in (("2800000000", True), ("99999999999999999999999", True),
                            ("0", True), ("2147483647", False), ("170010040", False)):
        p = subprocess.run(["php", "-r", f"$id = {json.dumps(value)}; echo {cond} ? 'y' : 'n';"],
                           capture_output=True, text=True, timeout=30)
        assert p.returncode == 0, p.stderr
        assert (p.stdout == "y") == rejected, (value, p.stdout)
