"""The site glossary (/glossary, owner 2026-10-18): one owner of every term's wording
(App\\Custom\\Glossary); pages link terms with <x-db.term slug="…"> or Glossary::href('…')."""
import glob
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
GLOSSARY = io.open(os.path.join(ROOT, 'app', 'app', 'Custom', 'Glossary.php'), encoding='utf-8').read()
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views')


def _slugs():
    body = GLOSSARY[GLOSSARY.index('const TERMS = ['):GLOSSARY.index('public static function get(')]
    return set(re.findall(r"^        '([a-z0-9-]+)' => \[", body, re.M))


def test_every_term_has_a_name_a_short_definition_and_a_body():
    body = GLOSSARY[GLOSSARY.index('const TERMS = ['):GLOSSARY.index('public static function get(')]
    entries = re.split(r"^        '[a-z0-9-]+' => \[", body, flags=re.M)[1:]
    assert len(entries) == len(_slugs()) >= 15
    for e in entries:
        assert "'term'" in e and "'short'" in e and "'body'" in e


def test_every_linked_term_and_every_see_also_exists():
    slugs = _slugs()
    linked = set()
    for path in glob.glob(os.path.join(VIEWS, '**', '*.blade.php'), recursive=True):
        src = io.open(path, encoding='utf-8').read()
        linked |= set(re.findall(r'<x-db\.term slug="([^"]+)"', src))
        linked |= set(re.findall(r"Glossary::(?:href|get)\('([^']+)'\)", src))
    linked |= set(re.findall(r"Glossary::(?:href|get)\('([^']+)'\)", io.open(
        os.path.join(ROOT, 'app', 'app', 'Custom', 'AuthorizedLimit.php'), encoding='utf-8').read()))
    linked |= set(re.findall(r"Glossary::TERMS\['([^']+)'\]", io.open(
        os.path.join(ROOT, 'app', 'app', 'Custom', 'AuthorizedLimit.php'), encoding='utf-8').read()))
    see = set(s for block in re.findall(r"'see'\s*=>\s*\[([^\]]*)\]", GLOSSARY) for s in re.findall(r"'([a-z0-9-]+)'", block))
    assert 'registered-amount' in linked, 'the registered-amount note no longer links its term'
    assert not (linked - slugs), f'links to undefined terms: {linked - slugs}'
    assert not (see - slugs), f'see-also to undefined terms: {see - slugs}'


def test_the_glossary_has_a_route_and_a_footer_link_and_names_the_former_term():
    routes = io.open(os.path.join(ROOT, 'app', 'routes', 'web.php'), encoding='utf-8').read()
    assert "Route::get('/glossary', [\\App\\Http\\Controllers\\GlossaryController::class, 'index'])->name('glossary');" in routes
    layout = io.open(os.path.join(VIEWS, 'layout.blade.php'), encoding='utf-8').read()
    assert "route('glossary')" in layout[layout.index('<footer'):]
    assert 'authorized limit (former name)' in GLOSSARY and 'requirements contract' in GLOSSARY.lower()


# --- Beyond procurement (2026-10-18): budget, capital, civil service, places -------------

def _entries():
    body = GLOSSARY[GLOSSARY.index('const TERMS = ['):GLOSSARY.index('public static function get(')]
    parts = re.split(r"^        '([a-z0-9-]+)' => \[", body, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


def _php_str(s):
    return s.replace("\\'", "'")


def test_every_term_has_a_topic_and_every_topic_has_terms():
    topics = re.findall(r"^        '([a-z-]+)'\s+=> '[^']+',$", GLOSSARY[GLOSSARY.index('const TOPICS = ['):], re.M)
    entries = _entries()
    used = {}
    for slug, e in entries.items():
        m = re.search(r"'topic' => '([a-z-]+)'", e)
        assert m and m.group(1) in topics, f'{slug} has no topic, or one the page does not list'
        used.setdefault(m.group(1), []).append(slug)
    assert set(used) == set(topics), f'a topic with no terms: {set(topics) - set(used)}'
    for t in ('budget', 'capital', 'civil-service', 'places'):
        assert len(used[t]) >= 4, t


def test_glossary_capital_terms_quote_the_publisher():
    """The capital measures' wording is DCP's, owned by modules/capitalmoney.py: the
    glossary quotes it, never paraphrases it."""
    import importlib.util
    spec = importlib.util.spec_from_file_location('capitalmoney_real', os.path.join(ROOT, 'api', 'modules', 'capitalmoney.py'))
    cm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cm)
    e = _entries()
    assert _php_str(cm.NOT_A_FUNNEL_NOTE) in _php_str(e['capital-money-measures'])
    planned = next(m for m in cm.MEASURES if m['key'] == 'planned_usd')
    assert _php_str(planned['definition']) in _php_str(e['planned-commitments'])


def test_the_subject_pages_link_their_terms_in_running_text():
    want = {
        'finances/budget.blade.php': ['adopted-budget', 'modified-budget', 'budget-committed', 'budget-spent', 'budget-stage'],
        'finances/partials/budget-explorer.blade.php': ['budget-stage', 'personal-services', 'otps', 'budgeted-position', 'financial-plan', 'unit-of-appropriation'],
        'finances/revenue.blade.php': ['recognized-revenue'],
        'civil-service/titles.blade.php': ['position-schedule', 'civil-list', 'civil-service-title', 'title-in-use', 'eligible-list'],
        'projects.blade.php': ['capital-commitment-plan', 'capital-money-measures'],
        'building.blade.php': ['pluto'],
    }
    for view, slugs in want.items():
        src = io.open(os.path.join(VIEWS, view), encoding='utf-8').read()
        for s in slugs:
            assert f'<x-db.term slug="{s}">' in src, f'{view} no longer links {s}'


def test_the_page_is_grouped_by_topic():
    ctl = io.open(os.path.join(ROOT, 'app', 'app', 'Http', 'Controllers', 'GlossaryController.php'), encoding='utf-8').read()
    assert "'topics'    => Glossary::byTopic()" in ctl and "'topicNames' => Glossary::TOPICS" in ctl
    page = io.open(os.path.join(VIEWS, 'glossary.blade.php'), encoding='utf-8').read()
    assert '@foreach ($topics as $topic => $group)' in page and 'id="topic-{{ $topic }}"' in page
