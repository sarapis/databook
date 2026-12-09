"""No page may present AI output as the City's own record, or reviewed data as
unreviewed.

Found by the Digital Services provenance audit (2026-09-25,
docs/PROVENANCE-AUDIT-DIGITAL-SERVICES.md on feat/admin-sections) and checked by
hand against the code:
  * `license_product` / `license_purpose` are written by the classifier
    (classify_digital_contracts.py: "the product/platform name", "what the
    software is used for, one short phrase") -- yet the family page badged them
    "named on a contract" and headed them "What the contracts themselves say";
  * "confirmed technology contract" described an AI classification;
  * the call-centers page printed EVERY hand-classified row as "placed outside
    by hand".
Each phrase below is the exact wording that shipped, so reintroducing any of them
fails here.
"""
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views')

# The misleading phrasings, and what each one misstated.
BANNED = {
    'named on a contract': 'an AI-extracted product name presented as a City field',
    'what the contracts themselves say': 'AI-written purposes presented as the contracts\' own words',
    'confirmed technology contract': 'an AI classification presented as confirmed',
    'descriptions new york city recorded': 'AI-written purposes presented as City descriptions',
    'tags are ai-assigned and unreviewed': 'curated function tags described as unreviewed',
}


def _views():
    for base, _, files in os.walk(VIEWS):
        for fn in files:
            if fn.endswith('.blade.php'):
                p = os.path.join(base, fn)
                yield os.path.relpath(p, VIEWS), io.open(p, encoding='utf-8').read()


def _visible(src):
    """Template text a reader can see: Blade and HTML comments removed, so a
    comment that QUOTES a retired phrase (to explain why it went) is allowed."""
    src = re.sub(r'\{\{--.*?--\}\}', ' ', src, flags=re.S)
    src = re.sub(r'<!--.*?-->', ' ', src, flags=re.S)
    src = re.sub(r'^\s*//.*$', ' ', src, flags=re.M)
    return re.sub(r'\s+', ' ', src).lower()


def test_the_scan_sees_the_digital_services_views():
    names = [n for n, _ in _views()]
    # ⚠ A scan over nothing passes; assert it looked where the phrases lived.
    assert 'procurement/digital-reform-license-family.blade.php' in names
    assert len(names) >= 100


def test_no_view_presents_ai_output_as_source_or_curated_as_unreviewed():
    hits = []
    for name, src in _views():
        text = _visible(src)
        for phrase, why in BANNED.items():
            if phrase in text:
                hits.append(f'{name}: "{phrase}" -- {why}')
    assert not hits, '\n'.join(hits)


def test_the_family_products_are_labelled_as_ai():
    src = _visible(io.open(os.path.join(
        VIEWS, 'procurement', 'digital-reform-license-family.blade.php'),
        encoding='utf-8').read())
    assert 'ai-identified from the contract' in src
    assert 'what our ai classifier read each contract as buying it for' in src


def test_the_call_centers_count_is_of_the_outside_half_only():
    src = io.open(os.path.join(VIEWS, 'procurement',
                               'digital-reform-call-centers.blade.php'),
                  encoding='utf-8').read()
    assert "empty($r['inside']) && !empty($r['reviewed'])" in src, \
        'the "placed outside by hand" count no longer filters to the outside half'
    sentence = src[src.index('placed there by hand') - 200:src.index('placed there by hand')]
    assert '$reviewedOutside' in sentence and "$out['contracts']" in sentence, \
        'the sentence prints a count or denominator that is not the outside half'


def test_no_view_calls_a_trusted_volunteers_unchecked_contribution_reviewed():
    """Owner, 2026-10-08: a trusted volunteer's correction or note publishes at
    once, and the public read sets `reviewed_at` only when a reviewer looked
    (annotate._overlay_entries). Every volunteer mark prints its review line
    through ONE component, which says "Not yet" without it; nothing prints
    "Reviewed" over a date it did not check."""
    hits = []
    for name, src in _views():
        if name == os.path.join('components', 'db', 'volunteer-checked.blade.php'):
            continue
        if re.search(r"<dt>Reviewed</dt>\s*<dd>\{\{\s*\$\w+\['reviewed_at'\]", src):
            hits.append(name)
        if 'contributed and reviewed</span>' in src:
            hits.append(f'{name}: an unconditional "contributed and reviewed"')
    assert not hits, '\n'.join(hits)
    checked = io.open(os.path.join(VIEWS, 'components', 'db', 'volunteer-checked.blade.php'),
                      encoding='utf-8').read()
    assert "@if (!empty($item['reviewed_at']))" in checked and 'Not yet' in checked
    note = io.open(os.path.join(VIEWS, 'components', 'db', 'volunteer-note.blade.php'),
                   encoding='utf-8').read()
    assert 'Volunteer note &middot; reviewed</div>' not in note, \
        'the note eyebrow says reviewed only when it was'
