"""Readers' own load times go to GA4 (performance, 2026-10-31): web-vitals, one event per
metric, only where GA itself loads. The server-side timings (scripts/timing-rollup.sh) miss
Cloudflare and the reader's network; these include them."""
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", ".."))
HEAD = os.path.join(ROOT, "app", "resources", "views", "sub", "head.blade.php")


def _head():
    return io.open(HEAD, encoding="utf-8").read()


def _ga_block():
    src = _head()
    i = src.index("@unless (request()->is('my'")
    return src[i:src.index("@endunless", i)]


def test_the_library_is_pinned_with_its_integrity_hash():
    m = re.search(r'<script defer src="https://cdn\.jsdelivr\.net/npm/web-vitals@(\d+\.\d+\.\d+)/dist/web-vitals\.iife\.js"'
                  r' integrity="(sha384-[A-Za-z0-9+/=]+)" crossorigin="anonymous"', _head())
    assert m, "web-vitals must be an exact version with an SRI hash, as Bootstrap is"


def test_it_loads_only_where_ga_loads_never_on_the_workspace():
    block = _ga_block()
    assert "web-vitals@" in block and "function dbVital" in block
    assert _head().count("web-vitals@") == 1, "loaded outside the GA block"


def test_every_metric_goes_to_ga_as_its_own_event():
    block = _ga_block()
    for f in ("onTTFB", "onFCP", "onLCP", "onINP", "onCLS"):
        assert f"'{f}'" in block, f
    assert re.search(r"gtag\('event', m\.name,", block)
    assert "non_interaction: true" in block, "a vitals event must not count as engagement"
    assert "m.name === 'CLS' ? m.value * 1000" in block, "CLS is a fraction; `value` must be an integer"
