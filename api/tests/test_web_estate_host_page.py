"""The web-estate host page and the Digital tab it lives on (owner, 2026-10-01).

`/o/{id}-{slug}/digital/estate/{host}` shows what one host runs. It is PUBLIC, so
it may carry nothing the gated security subpage exists to hold: no version
string, no raw Server / X-Powered-By value, no CSP/HSTS/XFO flag. The tab itself
was renamed `digital-services` -> `digital`; the old spelling only redirects.
"""

import importlib.util
import os
import re

HERE = os.path.dirname(__file__)
ROOT = os.path.realpath(os.path.join(HERE, '..', '..'))


def _read(rel):
    return open(os.path.join(ROOT, rel), encoding='utf-8').read()


def _webestate():
    spec = importlib.util.spec_from_file_location(
        '_webestate_for_host_page', os.path.join(ROOT, 'api', 'modules', 'webestate.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _function(src, header):
    i = src.index(header)
    j = src.find('\n@router.', i + 1)
    return src[i:j if j > 0 else len(src)]


OCE = _read('api/routers/oce.py')
HOST_FN = _function(OCE, 'async def get_digital_reform_web_estate_host(')
VIEW = _read('app/resources/views/org_digital_host.blade.php')
ORG = _read('app/app/Http/Controllers/Organizations.php')
WEB = _read('app/routes/web.php')


def test_the_host_endpoint_selects_no_security_field():
    sec = _webestate().SECURITY_HOST_FIELDS
    cols = re.search(r'_WEB_ESTATE_HOST_COLS = \(\s*((?:"[^"]*"\s*)+)\)', OCE).group(1)
    named = set(re.findall(r'\b[a-z_]+\b', cols + ' ' + ' '.join(re.findall(r'"(SELECT[^"]*)"', HOST_FN))))
    leaked = sorted(set(sec) & named)
    assert not leaked, f'the public host endpoint selects security fields: {leaked}'
    assert 'version' not in named, 'a component version is the gated posture, never public'
    assert 'web_estate_host_security' not in HOST_FN
    # non-vacuity: the columns the page needs ARE selected
    assert {'host', 'page_kind', 'component', 'evidence'} <= named


def test_the_host_page_reads_no_security_field():
    for f in ('has_csp', 'has_hsts', 'has_xfo', "['server']", "['powered_by']", "['version']",
              "['header_details']", "['versions']"):
        assert f not in VIEW, f'the public host page reads {f}'


def test_the_ladder_has_one_owner_per_language_and_they_agree():
    """api/modules/webestate owns the ladder for the api; App\\Custom\\WebEstateLabels
    for the views. They must name the same grades in the same order."""
    we = _webestate()
    assert we.PUBLISHED_EVIDENCE == ('runtime', 'header', 'form-action', 'tag-src')
    php = _read('app/app/Custom/WebEstateLabels.php')
    ev = php[php.index('public const EVIDENCE = ['):php.index('];', php.index('public const EVIDENCE = ['))]
    assert re.findall(r"^\s*'([a-z-]+)'\s*=>", ev, re.M) == list(we.EVIDENCE_RANK)
    pub = re.search(r"public const PUBLISHED = \[([^\]]*)\]", php).group(1)
    assert tuple(re.findall(r"'([a-z-]+)'", pub)) == we.PUBLISHED_EVIDENCE
    assert not set(we.NEVER_SHOWN_EVIDENCE) & set(we.EVIDENCE_RANK)


def test_the_views_take_their_words_from_the_owner():
    tab = _read('app/resources/views/org_digital_services.blade.php')
    for view in (VIEW, tab):
        assert 'WebEstateLabels::' in view
        assert "'csp-declared' =>" not in view and "'oss-library' =>" not in view, 'a local copy of the labels'
    assert '$strong = \\App\\Custom\\WebEstateLabels::PUBLISHED;' in VIEW


def test_the_tab_lists_as_running_only_what_a_publishable_grade_supports():
    fn = _function(OCE, 'async def get_digital_reform_agency_web_estate(')
    assert 'webestate.PUBLISHED_EVIDENCE' in fn and '"components_weak": weak' in fn
    assert re.search(r'if best in webestate\.PUBLISHED_EVIDENCE:\s*comps\.append', fn)
    # hosts on a running row count only hosts with a publishable grade
    assert 'FILTER (WHERE c.evidence IN ({pub_sql})) AS hosts' in fn


def test_the_host_page_lives_on_the_org_digital_tab():
    assert "Route::get('/o/{id}-{orgslug}/digital/estate/{host}', [Organizations::class, 'orgDigitalHost'])" in WEB
    assert 'research.digital-reform.host' not in WEB
    for d in ('app/app', 'app/resources/views'):
        for root, _, files in os.walk(os.path.join(ROOT, d)):
            for f in files:
                if f.endswith('.php'):
                    assert 'research.digital-reform.host' not in open(os.path.join(root, f), encoding='utf-8').read(), f


def test_a_host_of_another_org_redirects_and_an_unattributed_one_is_404():
    fn = ORG[ORG.index('public function orgDigitalHost('):]
    fn = fn[:fn.index('\n\t}\n') + 3]
    assert "abort(404)" in fn and "!$hostOrg" in fn
    assert re.search(r"\$hostOrg !== \(int\) \$id\)\s*\{\s*return redirect\(", fn)


def test_the_old_section_name_only_redirects():
    """Nothing builds a `digital-services` org URL any more; the one place that
    names the old key is the 301 that sends it to `digital`."""
    hits = []
    for d in ('app/app', 'app/resources/views'):
        for root, _, files in os.walk(os.path.join(ROOT, d)):
            for f in files:
                if not f.endswith('.php'):
                    continue
                p = os.path.join(root, f)
                for n, line in enumerate(open(p, encoding='utf-8'), 1):
                    if re.search(r"""['"]digital-services['"]""", line):
                        # The Workspace's Digital Services PROJECT (WorkspaceNav::PROJECTS, owner
                        # 2026-10-08) has the same slug: /my/projects/digital-services, never an org URL.
                        if f == 'WorkspaceNav.php' and line.strip() == "public const DS_PROJECT = 'digital-services';":
                            continue
                        hits.append((os.path.relpath(p, ROOT), n, line.strip()))
    assert [h[0] for h in hits] == ['app/app/Http/Controllers/Organizations.php'], hits
    i = ORG.index("if ($section === 'digital-services')")
    assert "'section' => 'digital']" in ORG[i:i + 400] and ', 301)' in ORG[i:i + 400]


def test_an_estate_only_tab_fetches_no_band_payload():
    fn = ORG[ORG.index('protected function orgDigitalServices('):]
    i = fn.index('hasContracts($id)')
    assert i < fn.index('digitalReformViewData('), 'the estate-only return must come before any band fetch'
    tab = _read('app/resources/views/org_digital_services.blade.php')
    # the band scripts would throw on an estate-only page with no payload
    j = tab.index("@section('scripts')")
    assert '@if (!$estateOnly)' in tab[j:] and tab[j:].index('@if (!$estateOnly)') < tab[j:].index('contracts-book-js')
