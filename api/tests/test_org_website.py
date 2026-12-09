"""An org's own website leads its Web estate band (owner, 2026-11-03).

Most agencies' site is a section of www.nyc.gov, never a host of its own in the scan,
so ACS's band read "No hosts" with no sign of acs's site. The url comes from the org
record, which is old in places: www1.nyc.gov aliases and Facebook pages.
"""

import importlib.util
import os
import re

HERE = os.path.dirname(__file__)
ROOT = os.path.realpath(os.path.join(HERE, '..', '..'))

_spec = importlib.util.spec_from_file_location('webestate_real', os.path.join(ROOT, 'api', 'modules', 'webestate.py'))
webestate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(webestate)


def _read(rel):
    return open(os.path.join(ROOT, rel), encoding='utf-8').read()


def test_city_aliases_become_the_shared_site():
    w = webestate.org_website('http://www1.nyc.gov/site/acs/index.page')
    assert w == {'url': 'https://www.nyc.gov/site/acs/index.page', 'host': 'www.nyc.gov', 'shared': True}
    assert webestate.org_website('nyc.gov/site/dsny')['host'] == 'www.nyc.gov'


def test_an_own_domain_is_kept_and_not_shared():
    w = webestate.org_website('https://council.nyc.gov/')
    assert w['host'] == 'council.nyc.gov' and w['shared'] is False
    assert webestate.org_website('www.nycedc.com')['url'] == 'https://www.nycedc.com/'


def test_social_pages_and_junk_are_not_a_website():
    for u in ('https://www.facebook.com/nycacs', 'https://m.facebook.com/x', 'twitter.com/nyc',
              '', None, 'not a url', 'mailto:x@nyc.gov', 'http://localhost:8080/'):
        assert webestate.org_website(u) is None, u


def test_the_endpoint_and_the_band_carry_it():
    oce = _read('api/routers/oce.py')
    assert '"website": website' in oce and 'webestate.org_website(' in oce
    view = _read('app/resources/views/org_digital_services.blade.php')
    assert "$estate['website']" in view and 'id="ds-estate-website"' in view
    # the card comes BEFORE the "No hosts" branch, so a host-less agency still shows it
    assert view.index('id="ds-estate-website"') < view.index('No hosts in the audit')
    assert 'DigitalServicesScope::estateHref($site[\'estate\'])' in view
    assert re.search(r'has not scanned NYC\.gov yet', view)
