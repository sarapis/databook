"""The story-vs-Home figures check (scripts/headless/verify_story_figures.py).

The fixtures are the two pages' text as production rendered it on 2026-10-13, cut to
the sentences the check reads. That day Home's master-agreement card printed the
count with a PAYMENT (747) under "with a Checkbook figure" (986): PROD_HOME keeps
that defect, and the check must find it.
"""
import importlib.util
import os

import pytest

REPO = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
_spec = importlib.util.spec_from_file_location(
    'verify_story_figures', os.path.join(REPO, 'scripts', 'headless', 'verify_story_figures.py'))
v = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(v)

VIEWS = os.path.join(REPO, 'app', 'resources', 'views', 'procurement')

PROD_STORY = (
    "SPEND BY YEAR COMMITTED $9.2B 5,073 contracts. Databook has found 5,073 technology contracts with "
    "$9.2B committed, plus $10.1B in master-agreement registered amounts that are headroom, not spend. "
    "Software licenses alone come to $1.4B across 2,150 contracts covering 1,082 different products . "
    "New York City holds 1,166 master agreements worth a combined $16.3B in buying power — the most. "
    "Only 747 of the City's 1,166 master agreements show any payment under their own id at all, and "
    "only 986 carry a spending record of any kind — the rest are ceilings. The analysis Contracts → "
    "1,239 contracts ($2.7B committed) expire before 2030, and the index. Vendors → 1,012 vendors hold "
    "at least one technology contract.")
PROD_HOME = (
    "Technology contracts 5,073 1,343 not known to have ended · 3,730 ended Committed value, all time "
    "$9,225M $4,194M still running Vendors 1,012 Hold at least one contract classified as technology "
    "That counts. A further $10,107M is the registered amount on 202 master agreements. 1,239 of them "
    "($2.67B) expire before 2030. What the product is for. Covers $1.38B of $1.41B committed; 238 "
    "contracts carry no function. Largest publishers NICE $170.2M Axon $112.5M Top 8 of 1,082. "
    "Largest data products INRIX $13.8M Top 8 of 162. no agreement has payments by year under its own "
    "contract id, and the 747 with a Checkbook figure give only a lifetime total. 1,166 agreements, "
    "$16.32B of registered amount in total; 245 still running ($7.88B).")
FIXED_HOME = PROD_HOME.replace('the 747 with a Checkbook figure', 'the 986 with a Checkbook figure')


def _failed(story, home):
    return {name: detail for name, ok, detail in v.compare(story, home) if not ok}


def test_production_agreed_on_every_figure_but_the_mislabelled_count():
    # The mislabelled count's pair was retired with the story's sentence (audit M2,
    # 2026-10-20: "show any payment under their own id" was never true), so the old
    # production text now agrees on every pair that remains.
    assert _failed(PROD_STORY, PROD_HOME) == {}


# The wording since audit H2 (2026-10-20): each master count names its universe.
NEW_STORY = (
    "Databook has found 5,073 technology contracts with $9.2B committed, plus $10.1B in registered amounts "
    "on the 203 master agreements among them in PASSPort, which are not spend. Software licenses alone come "
    "to $1.4B across 2,150 contracts covering 1,082 different products . Databook counts 1,157 registered "
    "technology master agreements (193 in PASSPort, 964 registered only in Checkbook NYC) with a combined "
    "$18.9B in registered amounts — for most. 1,239 contracts ($2.7B committed) expire before 2030, and "
    "1,012 vendors hold at least one technology contract.")
NEW_HOME = FIXED_HOME.replace(
    '1,166 agreements, $16.32B of registered amount in total',
    '1,157 registered technology master agreements (193 in PASSPort, 964 registered only in Checkbook NYC), '
    '$18.86B of registered amount in total')


def test_the_new_wording_is_read_on_both_pages():
    results = v.compare(NEW_STORY, NEW_HOME)
    assert len(results) == len(v.PAIRS) and all(ok for _, ok, _ in results), results


def test_with_the_card_fixed_every_figure_agrees():
    results = v.compare(PROD_STORY, FIXED_HOME)
    assert len(results) == len(v.PAIRS) and all(ok for _, ok, _ in results)


@pytest.mark.parametrize('before, after, pair', [
    ('Technology contracts 5,073', 'Technology contracts 5,074', 'technology contracts'),
    ('all time $9,225M', 'all time $9,325M', 'committed, all time'),
    ('Top 8 of 1,082', 'Top 8 of 1,083', 'product families'),
    ('$16.32B of registered amount', '$16.42B of registered amount', "technology masters' registered amount, all"),
    ('($2.67B) expire', '($2.77B) expire', 'committed expiring before 2030'),
])
def test_a_drifted_figure_fails_by_name(before, after, pair):
    assert before in FIXED_HOME
    assert set(_failed(PROD_STORY, FIXED_HOME.replace(before, after))) == {pair}


def test_a_figure_missing_from_either_page_fails_never_skips():
    # An api that was down renders prose without the number: that is a failure.
    no_number = FIXED_HOME.replace('A further $10,107M is the registered amount on', 'Some master agreements')
    assert _failed(PROD_STORY, no_number) == {"technology masters' registered amount": 'not found on Home'}
    assert set(_failed('', FIXED_HOME)) == {name for name, *_ in v.PAIRS}


def test_the_product_count_is_read_from_the_products_band_not_the_data_band():
    # "Top 8 of 162" (data products) sits after the families: it must never be read.
    home = FIXED_HOME.replace('Top 8 of 1,082', '')
    assert 'product families' in _failed(PROD_STORY, home)


@pytest.mark.parametrize('a, b, same', [
    ('$9.2B', '$9,225M', True), ('$9.2B', '$9,250M', True), ('$9.2B', '$9,251M', False),
    ('$2.7B', '$2.67B', True), ('$1.4B', '$1.41B', True), ('$14M', '$13.8M', True),
    ('$974K', '$0.97M', True), ('$1.0M', '$1,000K', True), ('$9.2B', '$9.3B', False),
])
def test_money_agrees_at_the_coarser_pages_precision(a, b, same):
    assert v.agree('money', a, b) is same and v.agree('money', b, a) is same


def test_page_text_is_what_a_reader_sees():
    markup = ('<p>Databook has found <b>5,073</b>\n technology contracts</p><script>var x="Technology '
              'contracts 1";</script><style>.a{}</style>&mdash;')
    assert v.page_text(markup) == 'Databook has found 5,073 technology contracts —'


# Each pattern's words come from a template: a copy edit there must fail HERE, in CI,
# not on the live check the next time someone runs it.
ANCHORS = [
    ('partials/digital-services-storyboard.blade.php', [
        'technology contracts with', "' master agreements among them in PASSPort, which are not spend'",
        'Software licenses alone come to', "' different products", 'registered technology master agreements{{ $sbMaUniverse }} with a combined',
        'in registered amounts &mdash; for most of them', "' committed) expire before 2030'",
        "' vendors hold at least one technology contract.'", 'Databook has found']),
    ('digital-reform.blade.php', [
        '>Technology contracts</a>', 'Committed value, all time', 'is the registered amount on',
        'of them (', 'committed) expire before 2030', 'Hold at least one contract classified as technology']),
    ('partials/products-book.blade.php', ['What the product is for. Covers', 'committed;', 'Largest publishers',
                                          "Top {{ count($pb['families']) }} of"]),
    ('partials/agreements-book.blade.php', ['registered technology master agreements ({{ $agrUniverse }}),',
                                            'of registered amount in total;']),
    ('partials/agreements-year-card.blade.php', ['with a Checkbook figure']),
]


@pytest.mark.parametrize('path, phrases', ANCHORS)
def test_every_pattern_is_anchored_in_its_template(path, phrases):
    with open(os.path.join(VIEWS, path), encoding='utf-8') as fh:
        src = fh.read()
    assert [p for p in phrases if p not in src] == []


def test_the_checkbook_figure_count_is_tracked_never_drawn():
    with open(os.path.join(VIEWS, 'partials', 'agreements-year-card.blade.php'), encoding='utf-8') as fh:
        src = fh.read()
    assert "number_format($ab['tracked'] ?? 0) }} with a Checkbook figure" in src
    assert "$ab['drawn']" not in src


def test_the_storys_expiring_figure_is_the_contracts_pages_own_summary():
    # Home's Contracts band states $expiring['summary']; the story's sentence links to the
    # same page. The calendar's `in_queue_window` counts the window over another scope
    # and once read 603 against the summary's 602 in one cached payload.
    with open(os.path.join(VIEWS, 'partials', 'digital-services-storyboard.blade.php'), encoding='utf-8') as fh:
        src = fh.read()
    assert "$sbExp = ($expiring ?? [])['summary'] ?? [];" in src
    assert "($calendar ?? [])['in_queue_window']" not in src



class _Resp:
    def __init__(self, body): self.body = body
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self): return self.body.encode()


def _urlopen(answers):
    """A urlopen that raises or answers each of `answers` in turn; records the calls."""
    calls = []

    def fake(req, timeout=None):
        calls.append(req.full_url)
        a = answers[len(calls) - 1]
        if isinstance(a, BaseException):
            raise a
        return _Resp(a)
    return fake, calls


def _http(code):
    return v.urllib.error.HTTPError('https://databook.nyc/x', code, 'x', {}, None)


@pytest.mark.parametrize('flake', [v.urllib.error.URLError('timed out'), TimeoutError(), 'HTTP522'])
def test_fetch_tries_a_cloudflare_flake_again(monkeypatch, flake):
    # The box reaches databook.nyc through a distant Cloudflare location (Free plan): ~1 in 4
    # requests stalls or answers 52x (2026-10-29).
    flake = _http(522) if flake == 'HTTP522' else flake
    fake, calls = _urlopen([flake, 'page text'])
    monkeypatch.setattr(v.urllib.request, 'urlopen', fake)
    assert v.fetch('https://databook.nyc/x', 'r', pause=0) == 'page text' and len(calls) == 2


def test_fetch_gives_up_after_three_flakes(monkeypatch):
    fake, calls = _urlopen([TimeoutError(), _http(522), TimeoutError(), 'late'])
    monkeypatch.setattr(v.urllib.request, 'urlopen', fake)
    with pytest.raises(TimeoutError):
        v.fetch('https://databook.nyc/x', 'r', pause=0)
    assert len(calls) == 3


@pytest.mark.parametrize('code', [500, 404, 403])
def test_fetch_does_not_retry_the_sites_own_error(monkeypatch, code):
    fake, calls = _urlopen([_http(code), 'page text'])
    monkeypatch.setattr(v.urllib.request, 'urlopen', fake)
    with pytest.raises(v.urllib.error.HTTPError):
        v.fetch('https://databook.nyc/x', 'r', pause=0)
    assert len(calls) == 1
