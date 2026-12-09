"""A web-estate site's NAME is never a block page's <title> (owner, 2026-11-04).

The index's "Site" column showed the <title> the scanner received, so 49 of 243 hosts
were named "IIS Windows Server", "Access Denied", "403 - Forbidden", "Attention
Required! | Cloudflare" and the like. `modules/webestate.title_kind` is the one owner
of "this is not a name"; `site_name` is the one owner of the fallback chain:
curated -> the page's own title / og:site_name / application-name / <h1> -> a real
browser's title -> the Internet Archive's latest capture -> the host name alone.
"""

import csv
import importlib.util
import os
import re

import pytest

HERE = os.path.dirname(__file__)
ROOT = os.path.realpath(os.path.join(HERE, '..', '..'))
_spec = importlib.util.spec_from_file_location('webestate', os.path.join(ROOT, 'api', 'modules', 'webestate.py'))
we = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(we)

SEED = os.path.join(ROOT, 'api', 'seed', 'web_estate_site_names.csv')


def _read(rel):
    return open(os.path.join(ROOT, rel), encoding='utf-8').read()


# Every title on the 2026-11-01 scan that was a refusal, an error or a default page.
NOT_NAMES = [
    'IIS Windows Server', 'IIS7', 'Access Denied', '403 - Forbidden: Access is denied.',
    '401 - Unauthorized: Access is denied due to invalid credentials.',
    'Attention Required! | Cloudflare', 'Just a moment...', 'Vercel Security Checkpoint',
    'Radware Captcha Page', 'Radware Page', 'Error', '404 - Page Not Found',
    '503 Service Temporarily Unavailable', '503 Error - Message', 'System Maintenance',
    'HTTP Error 500.30 - ASP.NET Core app failed to start',
    'Microsoft Azure App Service - Welcome', 'ACCESS HRA HomePage Redirect',
    'Email confirmation - Redirection Page', 'Redirecting...', 'Index Page', 'Login', 'Home',
    'Home Page -', 'OK', 'Loading...', 'ArcGIS', 'Power BI', 'Apache Tomcat/10.1.19', 'Sign in to your account', '', None, '   ',
]

REAL_NAMES = [
    ('NYC Tree Map', 'NYC Tree Map'),
    ('Remote Support Portal | Powered by BOMGAR', 'Remote Support Portal'),
    ('Home - Centre 360', 'Centre 360'),
    ('Sign In | EC3', 'EC3'),
    ('Home | Notify NYC', 'Notify NYC'),
    ('NYCSCA Official Website > Home', 'NYCSCA Official Website'),
    ('GOAT &#8211; Geographic Online Address Translator', 'GOAT – Geographic Online Address Translator'),
    ('Home - Government Publications Portal', 'Government Publications Portal'),
    ('NYC CITYSTORE\n       &ndash; NYC CityStore', 'NYC CITYSTORE'),
    ('Welcome |\n        DCAS Citywide Learning and Development (Studio)',
     'DCAS Citywide Learning and Development (Studio)'),
    ('New York City Department of Parks &amp; Recreation', 'New York City Department of Parks & Recreation'),
]


@pytest.mark.parametrize('t', NOT_NAMES)
def test_a_refusal_error_or_default_page_title_is_not_a_name(t):
    assert we.title_kind(t) is not None, t


@pytest.mark.parametrize('t,want', REAL_NAMES)
def test_a_real_title_is_a_name_cleaned_without_inventing_words(t, want):
    assert we.title_kind(t) is None
    got = we.clean_name(t)
    assert got == want
    # every word in the name is in the decoded title
    import html
    src = html.unescape(html.unescape(t)).lower()
    assert all(w.lower() in src for w in re.findall(r'\w+', got))


def _host(title=None, status='200', **sig):
    return {'host': 'a000-x.nyc.gov', 'title': title, 'http_status': status, 'name_signals': sig}


def test_the_chain_curated_first():
    h = _host('NYC Tree Map')
    assert we.site_name(h, {'a000-x.nyc.gov': 'Curated'})['source'] == 'curated'


def test_a_good_page_title_is_the_name():
    n = we.site_name(_host('Home | Notify NYC'))
    assert (n['name'], n['source'], n['field']) == ('Notify NYC', 'page', 'title')


def test_a_block_title_falls_back_to_the_pages_own_site_name_then_h1():
    n = we.site_name(_host('Access Denied', scan={'h1': 'Access Denied', 'og_site_name': 'BIS'}))
    assert (n['name'], n['field']) == ('BIS', 'og_site_name')
    n = we.site_name(_host('IIS Windows Server', scan={'h1': 'Housing Connect'}))
    assert (n['name'], n['field']) == ('Housing Connect', 'h1')


def test_a_non_2xx_pages_title_is_never_used_even_if_it_reads_like_a_name():
    # a816-evital answered 503 with "Email confirmation - Redirection Page"; an error
    # page's title belongs to the error page.
    n = we.site_name(_host('Independent Budget Office', status='503'))
    assert n['name'] is None


def test_a_refused_host_takes_the_browsers_title_then_the_archive():
    n = we.site_name(_host('Access Denied', status='403',
                           browser={'title': 'DOB NOW Public Portal', 'captured': '2026-11-02'}))
    assert (n['name'], n['source']) == ('DOB NOW Public Portal', 'browser')
    arch = {'found': True, 'captured': '2026-05-19', 'title': 'Housing Connect',
            'replay': 'https://web.archive.org/web/20260519192816/https://a806-housingconnect.nyc.gov/'}
    n = we.site_name(_host('403 - Forbidden: Access is denied.', status='403',
                           browser={'title': 'IIS Windows Server'}, archive=arch), scanned='2026-11-01')
    assert (n['name'], n['source'], n['captured']) == ('Housing Connect', 'archive', '2026-05-19')
    assert n['url'].startswith('https://web.archive.org/web/')


def test_an_archived_block_page_or_an_old_capture_is_not_a_name():
    blocked = {'found': True, 'captured': '2026-01-01', 'title': 'Access Denied', 'h1': 'Access Denied'}
    assert we.site_name(_host(None, status='000', archive=blocked), scanned='2026-11-01')['name'] is None
    old = {'found': True, 'captured': '2014-03-01', 'title': 'Old Name'}
    assert we.site_name(_host(None, status='000', archive=old), scanned='2026-11-01')['name'] is None


def test_an_archive_link_must_be_the_archives_own():
    arch = {'found': True, 'captured': '2026-05-19', 'title': 'X Portal', 'replay': 'javascript:alert(1)'}
    n = we.site_name(_host(None, status='000', archive=arch), scanned='2026-11-01')
    assert n['name'] == 'X Portal' and n['url'] is None


def test_with_nothing_usable_the_host_name_stands_alone():
    n = we.site_name(_host('IIS Windows Server', scan={'h1': 'Welcome'}))
    assert n == {'name': None, 'source': None, 'field': None, 'captured': None, 'url': None}


def test_the_curated_seed_is_reviewed_and_every_name_is_usable():
    rows = list(csv.DictReader(open(SEED, newline='')))
    assert rows, 'the curated list is empty'
    names = we.load_curated_names(SEED)
    assert len(names) == len(rows)
    for r in rows:
        assert r['why'].strip(), f"{r['host']}: every curated name says why"


def test_a_bad_curated_row_is_an_error_not_a_skip(tmp_path):
    p = tmp_path / 'n.csv'
    p.write_text('host,name,why\na.nyc.gov,Access Denied,oops\n')
    with pytest.raises(ValueError):
        we.load_curated_names(str(p))


def test_only_marked_sources_carry_a_tier_and_the_sites_own_name_carries_none():
    assert set(we.NAME_SOURCE_TIER) == {'curated', 'archive'}
    assert set(we.NAME_SOURCE_TIER.values()) <= {'derived', 'reviewed'}


def test_the_loader_sets_the_name_through_the_one_owner():
    src = _read('api/load_web_estate.py')
    assert 'webestate.site_name(' in src and 'webestate.load_curated_names(' in src
    for c in we.NAME_FIELDS:
        assert re.search(r'\b%s text\b' % c, src), f'web_estate_host has no {c} column'


def test_every_public_endpoint_reads_the_name_and_survives_a_table_without_it():
    oce = _read('api/routers/oce.py')
    assert "to_jsonb({rel}) ->> '{c}'" in oce, 'name columns are read through to_jsonb'
    for fn in ('async def get_digital_reform_web_estate(', 'async def get_digital_reform_web_estate_host(',
               'async def get_digital_reform_agency_web_estate('):
        i = oce.index(fn)
        body = oce[i:oce.find('\n@router.', i + 1)]
        assert '_we_name_cols(' in body or '_WEB_ESTATE_HOST_SELECT' in body, fn


def test_no_view_shows_the_raw_title_as_the_sites_name():
    idx = _read('app/resources/views/procurement/digital-reform-web-estate.blade.php')
    host = _read('app/resources/views/org_digital_host.blade.php')
    assert "$h['title']" not in idx, 'the index shows the raw <title>'
    assert "web-estate-site-name" in idx and "web-estate-site-name" in host
    assert "'No page title'" not in host
    part = _read('app/resources/views/procurement/partials/web-estate-site-name.blade.php')
    assert "$wsTier === 'reviewed'" in part and "$wsTier === 'derived'" in part, \
        'the mark is chosen by the payload\'s name_tier, not by the view'
    assert 'tier="ai"' not in part
    mcp = _read('api/mcp_server.py')
    assert "r.get('title') or 'no page title'" not in mcp
