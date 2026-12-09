"""The contact link has one owner, App\\Custom\\SiteLinks::CONTACT_URL.

https://wegov.nyc/contact returns 404 (checked 2026-09-24) and was still linked
from three dataset descriptions, while four views carried the working URL as a
literal. A literal in a second place is how the first one went stale unnoticed.
"""

import os
import re

APP = os.path.join(os.path.dirname(__file__), '..', '..', 'app')
URL = 'https://wegovnyc.notion.site/Contact-Us-54b075fa86ec47ebae48dae1595afc2c'


def _sources():
    for sub in ('app', 'resources/views', 'routes', 'config'):
        for root, _, files in os.walk(os.path.join(APP, sub)):
            for f in files:
                if f.endswith('.php'):
                    p = os.path.join(root, f)
                    yield os.path.relpath(p, APP), open(p, encoding='utf-8', errors='ignore').read()


def test_nothing_links_the_dead_contact_page():
    # a LINK (href), not a mention: SiteLinks' docblock names the dead URL on purpose
    hits = [p for p, s in _sources() if re.search(r'href=["\']https?://wegov\.nyc/contact', s)]
    assert hits == [], f'still linking the 404 contact page: {hits}'


def test_the_contact_url_is_written_once():
    srcs = list(_sources())
    assert len(srcs) > 100, 'non-vacuity: the app sources were not found'
    hits = [p for p, s in srcs if URL in s]
    assert hits == ['app/Custom/SiteLinks.php'], f'the contact URL is a literal outside SiteLinks: {hits}'


def test_every_former_contact_link_reads_the_constant():
    # CROLDatasets dropped its link (2026-10-30): the All notices description became one sentence
    # in <x-db.page-head>; test_nothing_links_the_dead_contact_page still covers the file.
    for p in ('app/Custom/OrgsDatasets.php', 'app/Custom/AuctionsDatasets.php',
              'resources/views/root.blade.php', 'resources/views/orgsChart.blade.php',
              'resources/views/orgsAll.blade.php'):
        assert 'SiteLinks::CONTACT_URL' in open(os.path.join(APP, p), encoding='utf-8').read(), p
