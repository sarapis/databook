"""The shared <head> (app/resources/views/sub/head.blade.php) loads only what pages use (#1331, 2026-11-18).

Every script in it is synchronous and blocks the first paint of every page. js/app.js was a 2026-02
dev build of lodash and axios, 610 KB unminified (116 KB brotli), loaded first on every page while no
view or script called either: on a slow phone (1.6 Mbps, 4x CPU) removing it brought first paint
0.5-0.8 s sooner on all seven page types measured.
"""
import io
import os
import re
import subprocess

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))


def _read(*p):
    return io.open(os.path.join(ROOT, *p), encoding='utf-8').read()


def test_no_page_loads_the_unused_lodash_axios_bundle():
    head = _read('app', 'resources', 'views', 'sub', 'head.blade.php')
    assert not re.search(r"<script[^>]+js/app\.js", head), 'js/app.js blocks every page and nothing uses it'
    assert not os.path.exists(os.path.join(ROOT, 'app', 'public', 'js', 'app.js'))


def test_nothing_reaches_for_lodash_or_axios_without_loading_them():
    """If a page starts using `_.` or `axios`, it must load them itself, never via the shared head."""
    out = subprocess.run(['git', 'grep', '-nE', r'(^|[^A-Za-z0-9_$.])(axios\.|_\.[a-zA-Z]+\()', '--',
                          'app/resources/views', 'app/public/js'], cwd=ROOT, capture_output=True, text=True).stdout
    assert not out.strip(), out
