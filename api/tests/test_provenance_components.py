"""Guards for the provenance components (docs/VOLUNTEER-ANNOTATION-PLAN.md §5.4, §6.1).

The rules here are the ones that turn into a security or honesty defect the day
real data flows through these components, so they are pinned before any does:
  * a volunteer note is text a stranger wrote: rendered ESCAPED, never raw, and
    its source link must not pass search reputation (`nofollow ugc`);
  * attribution is anonymous unless the contributor opted in;
  * every mark carries a WORD as well as an icon and colour (colour is never the
    only signal), and a mark never links to an explainer page that does not exist;
  * the CSS uses tokens only, so the parity-pinned token file is not bypassed.
"""
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
COMP = os.path.join(ROOT, 'app', 'resources', 'views', 'components', 'db')
CSS = os.path.join(ROOT, 'app', 'public', 'css', 'databook-components.css')


def _read(*p):
    with io.open(os.path.join(*p), encoding='utf-8') as fh:
        return fh.read()


def _code(src):
    return re.sub(r'\{\{--.*?--\}\}', ' ', src, flags=re.S)


def test_a_volunteer_note_renders_escaped_never_raw():
    src = _code(_read(COMP, 'volunteer-note.blade.php'))
    assert '{!!' not in src, 'the volunteer note renders stranger-written text unescaped'
    assert '{{ trim((string) $slot) }}' in src, \
        'the note body must be cast to a string and escaped, not echoed as an HtmlString'


def test_a_volunteer_source_link_carries_no_search_reputation():
    src = _code(_read(COMP, 'volunteer-note.blade.php'))
    link = re.search(r'<a href="\{\{ \$source \}\}"[^>]*>', src)
    assert link and 'nofollow' in link.group(0) and 'ugc' in link.group(0), \
        'a contributed source link would pass our search reputation to any site'


def test_a_volunteer_source_link_is_http_or_https_only():
    """`javascript://host/%0Aalert(1)` has a host, so a host check alone
    renders it as a live link."""
    src = _code(_read(COMP, 'volunteer-note.blade.php'))
    assert "in_array($scheme, ['http', 'https'], true)" in src


def test_attribution_is_anonymous_unless_opted_in():
    src = _code(_read(COMP, 'volunteer-note.blade.php'))
    # The owner's wording (2026-09-30): "a Databook User".
    assert "$credit ?: 'a Databook User'" in src


def test_every_tier_has_a_word_and_an_icon():
    src = _code(_read(COMP, 'provenance-mark.blade.php'))
    for tier in ('derived', 'ai', 'reviewed', 'volunteer'):
        m = re.search(rf"'{tier}'\s*=>\s*\['([^']+)',\s*'(bi-[a-z-]+)',\s*'([^']+)'\]", src)
        assert m, f'the {tier} tier lost its word, icon or meaning'
    assert '<span class="db-prov-word">{{ $word }}</span>' in src, \
        'the tier word is no longer rendered (colour would be the only signal)'


def test_a_mark_never_links_to_an_explainer_that_does_not_exist():
    for name in ('provenance-mark.blade.php', 'provenance-legend.blade.php'):
        src = _code(_read(COMP, name))
        assert "/about/provenance'" not in src and 'url(\'/about/provenance' not in src, \
            f'{name} hardcodes the explainer URL; link it only via Route::has'
        assert "Route::has('about.provenance')" in src


def test_the_provenance_css_uses_tokens_only():
    css = _read(CSS)
    block = css[css.index('PROVENANCE — where a displayed VALUE came from'):]
    block = block[:block.index('.db-signin-fine')]
    literals = re.findall(r'#[0-9a-fA-F]{3,8}\b|rgba?\(', block)
    assert not literals, f'colour literals in the provenance CSS: {literals}'


def test_reviewed_is_its_own_purple_never_the_status_or_link_colours():
    """Owner decision 2026-09-28: not green (reads as "go"; a reviewer can confirm a
    bad finding) and not blue (the site's highlight/link colour)."""
    css = _read(CSS)
    block = css[css.index('PROVENANCE — where a displayed VALUE came from'):]
    block = block[:block.index('.db-signin-fine')]
    rules = [l for l in block.split('\n') if 'reviewed' in l and '{' in l]
    assert rules, 'no reviewed rules found — the scan looked at nothing'
    for rule in rules:
        assert '--db-success' not in rule and '--db-info' not in rule and '--db-accent' not in rule, \
            f'the Reviewed mark borrows a status/link colour: {rule.strip()}'
        assert '--db-reviewed' in rule, f'the Reviewed mark does not use its own tokens: {rule.strip()}'
    tokens = _read(os.path.join(ROOT, 'app', 'public', 'css', 'databook-tokens.css'))
    for t in ('--db-reviewed:', '--db-reviewed-bg:', '--db-reviewed-fg:', '--db-reviewed-border:'):
        assert t in tokens, f'{t} is not declared'


def test_volunteer_is_its_own_teal_never_the_link_colour():
    """Owner decision 2026-09-28: not blue — blue is the site's highlight/link colour."""
    css = _read(CSS)
    block = css[css.index('PROVENANCE — where a displayed VALUE came from'):]
    block = block[:block.index('.db-signin-fine')]
    rules = [l for l in block.split('\n') if ('volunteer' in l or 'db-vnote' in l) and '{' in l
             and ('color' in l or 'border' in l or 'background' in l)]
    assert len(rules) >= 5, f'the volunteer rules were not found: {rules}'
    for rule in rules:
        assert '--db-info' not in rule and '--db-accent' not in rule, \
            f'the Volunteer mark borrows the link/highlight blue: {rule.strip()}'
    # The rules that carry the TIER colour must use its own tokens (neutral rules,
    # such as the note's muted meta line, legitimately do not).
    for sel in ('.db-prov--volunteer > summary', 'span.db-prov--volunteer > .db-prov-label',
                '.db-prov--volunteer .db-prov-panel', '.db-vnote {', '.db-vnote-eyebrow'):
        rule = next((r for r in rules if r.strip().startswith(sel)), None)
        assert rule and '--db-volunteer' in rule, f'{sel} does not use the volunteer tokens: {rule}'


def test_a_page_that_can_render_an_ai_mark_carries_the_page_level_indicator():
    """Owner decision 2026-09-28: every page containing AI-generated content says so
    at the page level (sub.analysis-tag or sub.analysis-banner); the per-value marks
    then say WHICH values. A view that renders an AI mark, the legend (which shows
    one), or a mark whose tier is computed, may not omit it."""
    views = os.path.join(ROOT, 'app', 'resources', 'views')
    can_render_ai = re.compile(
        r'<x-db\.provenance-mark[^>]*\btier="ai"|<x-db\.provenance-legend|<x-db\.provenance-mark[^>]*:tier=')
    missing, seen = [], 0
    for base, _, files in os.walk(views):
        if os.sep + 'components' + os.sep in base + os.sep:
            continue
        for fn in files:
            if not fn.endswith('.blade.php'):
                continue
            src = _code(_read(base, fn))
            if can_render_ai.search(src):
                seen += 1
                if "@include('sub.analysis-tag'" not in src and "@include('sub.analysis-banner'" not in src:
                    missing.append(os.path.relpath(os.path.join(base, fn), views))
    assert seen, 'no view renders an AI mark — the scan looked at nothing'
    assert not missing, f'pages rendering AI marks without the page-level indicator: {missing}'


def test_a_panel_near_the_right_edge_opens_leftward():
    """Measured 2026-09-28 at 1024px: the Volunteer mark's panel ran 146px past the
    viewport. The component flips it; this pins both halves of the flip."""
    src = _code(_read(COMP, 'provenance-mark.blade.php'))
    assert "getBoundingClientRect().right > window.innerWidth" in src and "db-prov--flip" in src
    assert '.db-prov--flip .db-prov-panel { left: auto; right: 0; }' in _read(CSS)
