"""Raw Blade output ({!! !!}) never lands inside a quoted string (review 2026-11-14, H1/H2).

The district, title, project-type, project-category, school and orgCharts pages printed a URL
built from a route parameter as `fapireq('{!! $url !!}', ...)`. A path segment holding `');`
left the JS string and ran on the origin of /admin. Two views were fixed by hand the week
before; the idiom was copied across a dozen more. So the rule is enforced on the IDIOM, for
every `{!!` in every view:

- inside a quoted string (a JS literal or an HTML attribute) it is never raw: a script takes
  `{{ Js::from($x) }}` (JSON, with < > & ' " hex-escaped), an attribute takes `{{ $x }}`;
- JSON is never printed raw: `{!! json_encode() !!}` does not escape `<!--` or quotes, `Js::from` does;
- a URL is never printed raw (plain-text email bodies apart: they are not HTML);
- a route parameter that goes into an API path is rawurlencode()d first.

Proved by reintroducing the bug: `fapireq('{!! $url !!}', ...)` back in distsection.blade.php
fails test_no_raw_output_sits_inside_a_quoted_string.
"""
import os
import re

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..", "..", "app")
VIEWS = os.path.join(ROOT, "resources", "views")

RAW = re.compile(r"\{!!.*?!!\}")
ESC = re.compile(r"\{\{.*?\}\}")


def _views():
    for dirpath, _, files in os.walk(VIEWS):
        for name in files:
            if name.endswith(".blade.php"):
                path = os.path.join(dirpath, name)
                with open(path, encoding="utf-8") as fh:
                    yield os.path.relpath(path, VIEWS), fh.read()


def raw_inside_quotes(line):
    """The raw outputs on one line that sit inside an open ' " or ` string."""
    hits = []
    for m in RAW.finditer(line):
        before = ESC.sub("", RAW.sub("", line[: m.start()]))
        quote = None
        for ch in before:
            if quote is None and ch in "'\"`":
                quote = ch
            elif ch == quote:
                quote = None
        if quote:
            hits.append(m.group(0))
    return hits


@pytest.mark.parametrize("line", [
    "fapireq('{!! $url !!}', function (resp) {",
    'ajax: function (url, cb) { fapireq("{!! $prjsUrl !!}", cb) },',
    '<a href="{!! route(\'projects\') !!}?{!! http_build_query($f) !!}">',
    "$('#f').find('[value*=\"{!! $v !!}\"]')",
    "var u = `${base}/{!! $id !!}`;",
])
def test_the_scanner_sees_the_old_sink(line):
    assert raw_inside_quotes(line), line


@pytest.mark.parametrize("line", [
    "fapireq({{ Js::from($url) }}, function (resp) {",
    "{!! $subview !!}",
    "<p>The site’s own counts ({!! $codes !!}) are measured.</p>",
    "<a href=\"{{ $u }}\">{!! $label !!}</a>",
])
def test_the_scanner_passes_the_safe_forms(line):
    assert not raw_inside_quotes(line), line


def test_there_are_views_to_scan():
    assert sum(1 for _ in _views()) > 300


def test_no_raw_output_sits_inside_a_quoted_string():
    bad = []
    for rel, src in _views():
        for i, line in enumerate(src.splitlines(), 1):
            if raw_inside_quotes(line):
                bad.append(f"{rel}:{i}: {line.strip()[:140]}")
    assert not bad, (
        "raw {!! !!} inside a quoted string: use {{ Js::from($x) }} in a script, "
        "{{ $x }} in an attribute:\n" + "\n".join(bad))


def test_no_view_prints_json_raw():
    bad = [f"{rel}: {m.group(0)[:100]}" for rel, src in _views()
           for m in RAW.finditer(src) if "json_encode" in m.group(0)]
    assert not bad, "print JSON with {{ Js::from($x) }} or @json($x):\n" + "\n".join(bad)


def test_no_html_view_prints_a_url_raw():
    url_ish = re.compile(r"(url|href)\b|url\(|Url\b|URL\b|Urls?\[|urls?\[", re.I)
    bad = []
    for rel, src in _views():
        if rel.startswith("emails" + os.sep) and rel.endswith("-text.blade.php"):
            continue    # a plain-text email body is not HTML
        for m in RAW.finditer(src):
            if url_ish.search(m.group(0)):
                bad.append(f"{rel}: {m.group(0)[:100]}")
    assert not bad, "a URL is printed with {{ }} or Js::from:\n" + "\n".join(bad)


def test_js_from_is_aliased_for_blade():
    with open(os.path.join(ROOT, "config", "app.php"), encoding="utf-8") as fh:
        assert "'Js' => Illuminate\\Support\\Js::class" in fh.read()


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


@pytest.mark.parametrize("controller,params", [
    ("Titles.php", ("id",)),
    ("Districts.php", ("id", "code")),
    ("Projects.php", ("tslug", "cslug")),
])
def test_route_parameters_reach_api_paths_encoded(controller, params):
    src = _read("app", "Http", "Controllers", controller)
    bad = []
    for i, line in enumerate(src.splitlines(), 1):
        if "DatabookAPI::" not in line:
            continue
        for p in params:
            if "{$%s}" % p in line or re.search(r"['\"] \. \$%s\b" % p, line):
                bad.append(f"{controller}:{i}: {line.strip()[:140]}")
    assert not bad, "rawurlencode() a route parameter before it goes into an API path:\n" + "\n".join(bad)


def test_district_routes_constrain_the_id_and_the_dead_xhr_is_gone():
    web = _read("routes", "web.php")
    for name in ("districtsPreset", "distProjectSection", "distSection"):
        line = next(l for l in web.splitlines() if f"->name('{name}')" in l)
        assert "'[A-Za-z0-9.-]+'" in line, name
    assert "[Organizations::class, 'orgChartsXHR']" not in web
    assert "function orgChartsXHR" not in _read("app", "Http", "Controllers", "Organizations.php")


def test_json_ld_is_printed_as_json_never_as_a_js_expression():
    """Js::from prints `JSON.parse('...')` for an array: right in a script, invalid JSON-LD, so search
    engines dropped the pages' structured data (#1260's own regression, caught in review). @json emits
    hex-escaped JSON, which is both valid JSON and safe inside <script>."""
    bad = []
    for rel, src in _views():
        for m in re.finditer(r'<script type="application/ld\+json">(.*?)</script>', src, re.S):
            if "Js::from" in m.group(1) or "{!!" in m.group(1):
                bad.append(f"{rel}: {m.group(1).strip()[:80]}")
    assert not bad, "print JSON-LD with @json($x):\n" + "\n".join(bad)
