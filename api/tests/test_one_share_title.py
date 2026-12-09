"""One og:title and one og:description per page (review 2026-12-04).

sub/head writes both, from the page's <title> and description. The article page also wrote its
own through @section('head'), so shares of an article carried two of each. sub/head now skips
its default when a view writes its own, and no view writes its own today.
"""
import glob
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views')
HEAD = os.path.join(VIEWS, 'sub', 'head.blade.php')


def test_no_view_writes_its_own_share_title_or_description():
    own = []
    for v in glob.glob(os.path.join(VIEWS, '**', '*.blade.php'), recursive=True):
        if v == HEAD:
            continue
        if re.search(r'property="og:(title|description)"', io.open(v, encoding='utf-8').read()):
            own.append(os.path.relpath(v, VIEWS))
    assert not own, f'og:title/og:description belong to sub/head only: {own}'


def test_the_head_skips_its_default_when_a_view_writes_one():
    head = io.open(HEAD, encoding='utf-8').read()
    for tag in ('og:title', 'og:description', 'og:image'):
        assert f"""@if (!preg_match('/property="{tag}"/i', $dbHeadBlock))""" in head, tag
