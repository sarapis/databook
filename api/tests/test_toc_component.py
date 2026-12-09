"""A page's contents (jump links) is ONE component: <x-db.toc>.

WHY IT EXISTS (2026-10-19). Five pages hand-wrote `<nav class="db-toc">` and a sixth,
/procurement/data-sources, built its own two-column card with page-local CSS. Measured
on the hand-written ones: the highlight was the first link, hard-coded, wherever the
reader was; nothing rendered below `md`; and the sticky offset was a fixed 108px against
pinned chrome of 56px (project site), 101px (capital project) or 145px (a procurement
profile, whose breadcrumb rides in the chrome), so the sidebar slid under the breadcrumb.
The component owns the markup, the mobile disclosure and js/db-toc.js, which measures
what pins and highlights the current section. Living reference: /styleguide#toc.
"""
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views')
COMPONENT = os.path.join(VIEWS, 'components', 'db', 'toc.blade.php')
JS = os.path.join(ROOT, 'app', 'public', 'js', 'db-toc.js')
CSS = os.path.join(ROOT, 'app', 'public', 'css', 'databook-components.css')

# The pages that have a contents list today. A page may join; none may leave quietly.
USERS = [
    'procurement/contract_profile.blade.php',
    'procurement/vendor_profile.blade.php',
    'procurement/solicitation_profile.blade.php',
    'procurement/digital-reform-license-family.blade.php',
    'procurement/data_sources.blade.php',
    'about/methods.blade.php',
    'capitalproject.blade.php',
    'styleguide.blade.php',
]


def _read(path):
    with open(path, encoding='utf-8') as fh:
        return fh.read()


def _views():
    for d, _, files in os.walk(VIEWS):
        for f in files:
            if f.endswith('.blade.php'):
                p = os.path.join(d, f)
                yield os.path.relpath(p, VIEWS), _read(p)


def test_no_view_hand_writes_the_contents_markup():
    hand = [rel for rel, src in _views()
            if rel != 'components/db/toc.blade.php'
            and re.search(r'class="[^"]*\bdb-toc(-mobile)?\b', src)]
    assert not hand, f"write <x-db.toc :items=…/> instead of the markup: {hand}"


def test_the_pages_with_contents_use_the_component_once():
    for rel in USERS:
        n = len(re.findall(r'<x-db\.toc\s', _read(os.path.join(VIEWS, rel))))
        assert n == 1, f"{rel} renders <x-db.toc> {n} times, not once"
    total = sum(len(re.findall(r'<x-db\.toc\s', src)) for rel, src in _views() if rel != 'components/db/toc.blade.php')
    assert total == len(USERS), (
        f"{total} <x-db.toc> uses against {len(USERS)} listed pages: add the new page to USERS")


def test_the_contents_column_is_never_hidden_on_mobile():
    # The column holds the mobile disclosure; `d-none` on it is how the old sidebars left
    # a phone with no contents at all.
    for rel in USERS:
        lines = _read(os.path.join(VIEWS, rel)).splitlines()
        for i, line in enumerate(lines):
            if '<x-db.toc' in line:
                wrapper = lines[i - 1]
                assert 'd-none' not in wrapper, f"{rel}:{i}: the contents column is hidden below md: {wrapper.strip()}"


def test_the_component_escapes_labels_and_renders_both_forms():
    src = _read(COMPONENT)
    assert 'e($tocLabel)' in src and 'e($tocId)' in src, "labels and ids must be escaped"
    assert 'class' in src and "'db-toc d-none d-md-block'" in src, "the sidebar is md-and-up"
    assert '<details class="db-toc-mobile d-md-none"' in src, "below md it is a closed disclosure"
    assert ' open' not in src.split('<details', 1)[1].split('>', 1)[0], "the disclosure must start closed"
    assert '@once' in src and "js/db-toc.js" in src, "the behaviour script is loaded, once"


def test_the_script_measures_the_pinned_chrome_and_marks_the_current_section():
    js = _read(JS)
    assert "--db-pinned-h" in js and ".db-chrome" in js, "the script must measure what pins"
    assert "aria-current" in js and "is-active" in js, "the current section must be marked for screen readers too"
    assert "addEventListener('scroll'" in js and 'passive: true' in js


def test_the_sticky_offset_and_the_jump_offset_read_the_measured_height():
    css = _read(CSS)
    toc = css[css.index('.db-toc {'):]
    toc = toc[:toc.index('}')]
    top = re.search(r'(?:^|[;{\s])top:\s*([^;]+);', toc)
    assert 'sticky' in toc and top and 'var(--db-pinned-h' in top.group(1), (
        f".db-toc's sticky `top` must read the measured --db-pinned-h: {toc}")
    for rule in ('html {', 'html:has(.db-analysis-bar:not([hidden])) {'):
        body = css[css.index(rule):]
        body = body[:body.index('}')]
        assert 'var(--db-pinned-h' in body, f"{rule} ignores the measured height: {body}"
