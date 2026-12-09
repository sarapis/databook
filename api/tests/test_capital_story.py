"""The Capital Program storyscroller on /projects/about (sub/capital-story).

Source-level guards for the properties a browser cannot cheaply pin. What only
a browser can answer — that the pinned scenes drive, that nothing scrolls
sideways, that collapse/replay persist — is `scripts/headless/verify_capital_story.py`.

⚠ Every scan here strips Blade comments first: the comments in the partial
quote the very hooks and strings these tests look for.
"""
import io
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SB = os.path.join(ROOT, 'app/resources/views/sub/capital-story.blade.php')
PAGE = os.path.join(ROOT, 'app/resources/views/capital.blade.php')
JS = os.path.join(ROOT, 'app/public/js/capital-story.js')
DS_JS = os.path.join(ROOT, 'app/public/js/digital-services-storyboard.js')


def _read(p):
    return io.open(p, encoding='utf-8').read()


def _markup():
    """Blade comments AND whole-line `//` comments inside @php blocks stripped.
    The comments explaining why a figure is computed quote that figure, which
    is exactly what the typed-figure scan searches for. Whole lines only, never
    `//` mid-line — a URL in a string carries one."""
    src = re.sub(r'\{\{--.*?--\}\}', '', _read(SB), flags=re.S)
    return re.sub(r'^[ \t]*//[^\n]*\n', '', src, flags=re.M)


def _body():
    """Markup with the <style> block removed, so a selector's hook must be
    carried by an element and not merely mentioned by the rule that styles it."""
    return re.sub(r'<style>.*?</style>', '', _markup(), flags=re.S)


def _style_block():
    m = re.search(r'<style>(.*?)</style>', _markup(), re.S)
    assert m, 'the storyscroller has no <style> block — the narrow-width rules are gone'
    return re.sub(r'/\*.*?\*/', '', m.group(1), flags=re.S)


def test_the_story_opens_the_capital_page_above_its_container():
    """The DS Overview opens with its storyboard @included BEFORE the
    .inner_container; this page does the same, and loads the behaviour file
    with the filemtime cache-buster every other script on the site uses."""
    page = re.sub(r'\{\{--.*?--\}\}', '', _read(PAGE), flags=re.S)
    inc = page.find("@include('sub.capital-story'")
    box = page.find('<div class="inner_container">')
    assert inc > -1, 'capital.blade.php no longer includes the storyscroller'
    assert box > -1 and inc < box, 'the storyscroller is not above the page container'
    assert "['capital' => $capital ?? null]" in page, (
        'the include no longer hands the Overview payload to the story, so its '
        'figures cannot be read from it')
    assert re.search(r"asset\('js/capital-story\.js'\)\s*\}\}\?v=\{\{\s*filemtime", page), (
        'capital-story.js is not loaded with the ?v=filemtime cache-buster')


def test_the_rail_starts_hidden_so_a_js_failure_cannot_leave_it_over_the_page():
    """Same rule as the DS storyboard: the rail is position:fixed, nothing in
    the flow can move it, so the no-JS state must be "no rail"."""
    mk = _body()
    i = mk.index('data-rail-dot')
    j = mk.rindex('<nav', 0, i)
    tag = mk[j:mk.index('>', j) + 1]
    assert 'display: none' in tag, 'the rail nav no longer starts hidden: ' + tag


def test_both_pinned_scenes_sit_below_the_site_chrome():
    """⚠ Measured before the offset existed: pinned at top: 0, the opener's
    eyebrow and the persistent stage row sat behind the site's sticky header
    and submenu (100px) at every scroll position. Both scenes offset by the
    same two tokens the site's own scroll-padding uses."""
    tags = re.findall(r'<div data-cs-sticky[^>]*>', _body())
    assert len(tags) == 2, 'expected two pinned scenes, found %d' % len(tags)
    for t in tags:
        assert 'top: calc(var(--db-header-h) + var(--db-submenu-h))' in t, (
            'a pinned scene is no longer offset by the chrome: ' + t)
        assert 'height: calc(100vh - var(--db-header-h) - var(--db-submenu-h))' in t, (
            'a pinned scene no longer subtracts the chrome from its height: ' + t)


def test_the_six_figures_are_read_from_the_payload_never_typed():
    """The DS storyboard's lesson: 38 typed figures drifted from the data they
    described. Every money figure the Overview endpoint serves is read from it
    here — the bars, the amounts, the populations, the plan and tracked counts."""
    src = _markup()
    assert not re.search(r'data-groww="\d', src), 'a bar width is typed instead of computed'
    for typed in ('$201.6B', '$427.1B', '$309.0B', '$30.4B', '$87.8B', '$70.7B',
                  '9,213 projects', '11,650 projects', '6,507 projects', '12,929', '17,024'):
        assert typed not in src, 'a served figure is typed into the partial: ' + typed
    assert "['money']['measures']" in src, 'the bars no longer read the served measures'
    assert '$csBarPct(' in src, 'bar widths are no longer computed from the served values'
    assert "['in_current_plan']" in src, 'the plan count is no longer read from the payload'


def test_a_missing_payload_removes_whole_clauses_never_leaves_holes():
    """A sentence with a hole where a number was reads as broken; a clause that
    is present or absent as a whole reads as honest. Each computed phrase has a
    prose fallback, and the bar chart is replaced by a sentence, not by bars
    drawn from a typed copy."""
    src = _markup()
    assert 'The six figures are not available right now.' in src
    assert "'Every project in the current plan'" in src, 'the Stage 4 pill lost its no-data fallback'
    assert "'Every page reads one table of projects" in src, "beat 11's spine line lost its no-data fallback"
    assert re.search(r"\$csPlan \? number_format\(\$csPlan\) \. ' projects · ' : ''", src), (
        "the whole-picture card no longer drops its projects clause as a whole")


def test_every_narrow_width_selector_has_something_to_match():
    """A rule with no target is inert and reads as a fix — this repo has
    measured that twice. Every hook the phone rules key on must be carried by
    an element outside the <style> block."""
    body = _body()
    css = _style_block()
    hooks = re.findall(r'\[(data-[a-z0-9-]+)(?:=[^\]]*)?\]', css)
    assert hooks, 'the narrow-width block styles nothing'
    js = _read(JS)
    for h in sorted(set(hooks)):
        # `data-open` is a STATE the JS toggles on tap, never authored in the
        # markup; it must be set somewhere or the clamp can never open.
        if h == 'data-open':
            assert "setAttribute('data-open'" in js, 'nothing sets data-open, so a clamped paragraph can never expand'
            continue
        assert re.search(r'<[^>]*\s' + re.escape(h) + r'[\s=>]', body), (
            'the narrow-width block styles [%s] and nothing in the markup carries it' % h)
    assert 'max-width: 719.98px' in css, 'the phone breakpoint moved off the 720 the JS uses'
    assert re.search(r'MOBILE\s*=\s*720\b', _read(JS)), 'the JS breakpoint moved off 720'


def test_the_story_remembers_its_collapse_under_its_own_key():
    """Two storyboards on one site persist separately: collapsing the Digital
    Services one must not hide the capital one, and vice versa."""
    mine = re.search(r"SKIP_KEY\s*=\s*'([^']+)'", _read(JS)).group(1)
    theirs = re.search(r"SKIP_KEY\s*=\s*'([^']+)'", _read(DS_JS)).group(1)
    assert mine == 'capStorySkipped'
    assert mine != theirs
    mk = _body()
    for hook in ('data-cs-skip', 'data-cs-replay', 'data-cs-collapsed', 'data-cs-full'):
        assert hook in mk, 'the collapse control lost its %s element' % hook


def test_no_blade_directive_is_glued_to_a_word_character():
    """`expire before 2030@else` compiles only the @endif and 500s the page. The
    partial composes every conditional phrase in @php, so no directive should
    ever follow a word character directly."""
    src = _markup()
    glued = re.findall(r'[A-Za-z0-9]@(?:if|else|elseif|endif|foreach|endforeach|for|endfor|php|endphp)\b', src)
    assert not glued, 'a Blade directive is glued to a word character: %s' % glued


def test_the_handoffs_open_items_are_still_flagged_not_silently_resolved():
    """Two things the handoff left open are transcribed as reviewed and marked
    in the source, so the next reader sees a decision waiting rather than a
    choice already made: the petition URL and the MTA figure. (The third, the
    'four stages' headline, was decided by the owner 2026-09-28: five.)"""
    raw = _read(SB)
    assert raw.count('href="#petition"') == 2, 'the petition placeholder is no longer on both buttons'
    assert 'open item 1' in raw and 'open item 2' in raw, (
        "a handoff open item lost its flag in the source")
    assert 'four stages' not in _markup(), 'the story counts five stages; a beat still says four'


def test_the_story_takes_its_colours_from_the_tokens():
    """2026-10-27: the story's 629 hex colours became var(--db-*) (SVG fill/stroke attributes
    take var() in Chromium, WebKit and Firefox). One colour has no token: the coral on the
    navy band. A new hex anywhere in the markup or its script fails here."""
    hexes = re.findall(r'#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b(?![0-9a-zA-Z_-])', _markup())
    assert set(h.lower() for h in hexes) <= {'#ff8a7a'}, sorted(set(hexes))
    js = _read(JS)
    assert not re.findall(r"'#[0-9a-fA-F]{3,6}'", js)
    assert 'var(--db-primary)' in _markup() and "var(--db-brand)" in js
