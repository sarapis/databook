"""A Calculated / AI / Reviewed mark a reader clicks must open onto an explanation where
one is expected (owner, 2026-10-21: "If I click on Calculated on the score column nothing
happens").

components/db/provenance-mark.blade.php renders an EMPTY slot as a plain label: no panel,
nothing opens. That is right for a mark whose explanation sits beside it, and wrong for:
  - a mark in a TABLE HEADER (<th>): it speaks for a whole column of figures, and the
    header is the only place a reader can ask how they were made;
  - a mark on a SCORE or RATING: a number Databook made up from parts, which means
    nothing until its parts are shown;
  - a mark on a HEADLINE STAT (`<x-db.stat>`, or a `db-stat-label`/`db-stat-value`
    div): the page's lead figures, which a reader quotes, so the mark must say how
    each was counted (#954's follow-ups: the workforce stats, a master's Paid).
This scans every view for those two and fails on one with an empty slot.

Also pinned: the Opportunities rating's explainer states the module's own numbers
(modules/opportunities.py), so the panel cannot drift from the rule.
"""
import importlib.util
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views')
TAG = re.compile(r'<x-db\.provenance-mark\b')
CLOSE = '</x-db.provenance-mark>'
SCORE_WORDS = re.compile(r'\b(scores?|ratings?|rated)\b', re.I)

# ALLOWLIST: (view, the first 60 characters of the line) of an empty mark that matches the
# class on purpose. Empty today: every table-header and score/rating mark has a panel.
ALLOWED = set()


def _read(path):
    return io.open(path, encoding='utf-8').read()


def _tag_end(src, start):
    """Index just past the opening tag's '>' (attribute values may hold '>' inside quotes)."""
    i, q = start, None
    while i < len(src):
        ch = src[i]
        if q:
            if ch == q:
                q = None
        elif ch in '"\'':
            q = ch
        elif ch == '>':
            return i + 1
        i += 1
    raise AssertionError('unterminated provenance-mark tag')


def marks(src):
    """[(offset, has_panel)] for every provenance mark in one view's source."""
    out = []
    for m in TAG.finditer(src):
        end = _tag_end(src, m.start())
        if src[end - 2] == '/':
            out.append((m.start(), False))
            continue
        close = src.find(CLOSE, end)
        assert close != -1, 'a provenance-mark with no closing tag'
        out.append((m.start(), src[end:close].strip() != ''))
    return out


def in_table_header(src, at):
    before = src[:at]
    opened = max((x.start() for x in re.finditer(r'<th[\s>]', before)), default=-1)
    closed = before.rfind('</th>')
    return opened > closed


def labels_a_score(src, at):
    """The mark's own line, before it (the label it sits beside), or the heading/label
    element it sits in, names a score or rating."""
    line_start = src.rfind('\n', 0, at) + 1
    if SCORE_WORDS.search(re.sub(r'<[^>]*>|\{\{.*?\}\}', ' ', src[line_start:at])):
        return True
    # A heading, label or stat label still OPEN where the mark sits (it spans lines).
    heads = [x for x in re.finditer(r'<(h[1-6]|label)\b|class="[^"]*db-stat-label', src[:at])]
    if not heads:
        return False
    h = heads[-1]
    inside = src[h.start():at]
    if re.search(r'</(h[1-6]|label|div)>', inside):
        return False
    return bool(SCORE_WORDS.search(re.sub(r'<[^>]*>|\{\{.*?\}\}', ' ', inside)))


def in_headline_stat(src, at):
    before = src[:at]
    opened = max((x.start() for x in re.finditer(r'<x-db\.stat\b(?!-)', before)), default=-1)
    if opened > before.rfind('</x-db.stat>'):
        return True
    div = max((x.start() for x in re.finditer(r'class="[^"]*db-stat-(label|value)\b', before)), default=-1)
    return div > before.rfind('</div>')


def offenders(views_root=VIEWS):
    bad = []
    for base, _dirs, names in os.walk(views_root):
        for n in names:
            if not n.endswith('.blade.php'):
                continue
            path = os.path.join(base, n)
            rel = os.path.relpath(path, views_root)
            if rel in ('components/db/provenance-mark.blade.php', 'components/db/provenance-legend.blade.php'):
                continue     # the component's own usage comment and the legend's key
            src = _read(path)
            for at, has_panel in marks(src):
                if has_panel:
                    continue
                why = ('a table header' if in_table_header(src, at) else
                       'a score or rating' if labels_a_score(src, at) else
                       'a headline stat' if in_headline_stat(src, at) else None)
                if not why:
                    continue
                line = src[src.rfind('\n', 0, at) + 1:].split('\n', 1)[0].strip()
                if (rel, line[:60]) in ALLOWED:
                    continue
                bad.append(f'{rel}:{src.count(chr(10), 0, at) + 1} ({why}): {line[:120]}')
    return bad


def test_a_mark_in_a_table_header_on_a_score_or_on_a_headline_stat_always_has_a_panel():
    bad = offenders()
    assert not bad, ('a provenance mark that opens onto nothing where a reader expects how the figure was made; '
                     'give it a panel (its slot):\n' + '\n'.join(bad))


def test_the_scan_sees_every_shape(tmp_path):
    """The guard is not vacuous: a header, a rating and two headline-stat marks with empty slots are found,
    a self-closing one and an empty pair alike, and a mark with a panel is not."""
    (tmp_path / 'x.blade.php').write_text(
        '<table><thead><tr><th>Rating <x-db.provenance-mark tier="derived" compact /></th>\n'
        '<th>Fit <x-db.provenance-mark tier="ai" compact><dl><dt>How</dt><dd>x</dd></dl></x-db.provenance-mark></th>'
        '</tr></thead></table>\n'
        '<h3 class="h5">Opportunity score <x-db.provenance-mark tier="derived"></x-db.provenance-mark></h3>\n'
        '<p>Penpot <x-db.provenance-mark :tier="$t === \'a\' ? \'ai\' : \'reviewed\'" /></p>\n'
        '<x-db.stat label="People paid" :sub="$s">{{ $n }} <x-db.provenance-mark tier="derived" /></x-db.stat>\n'
        '<x-db.stat-grid><x-db.stat label="Left">{{ $n }}</x-db.stat></x-db.stat-grid>\n'
        '<div class="db-stat-label">Paid through its orders <x-db.provenance-mark tier="derived" compact /></div>\n'
        '<div class="db-stat-sub">a note</div><p>Spent <x-db.provenance-mark tier="derived" /></p>\n', encoding='utf-8')
    got = offenders(str(tmp_path))
    assert len(got) == 4, got
    assert 'table header' in got[0] and 'score or rating' in got[1], got
    assert 'headline stat' in got[2] and 'headline stat' in got[3], got


def _opp():
    spec = importlib.util.spec_from_file_location('opp_mod', os.path.join(ROOT, 'api', 'modules', 'opportunities.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _fmt(x):
    return ('%.2f' % x).rstrip('0').rstrip('.')


def test_the_rating_explainer_states_the_modules_numbers():
    opp = _opp()
    text = _read(os.path.join(VIEWS, 'procurement', 'partials', 'opportunity-rating-explainer.blade.php'))
    part = opp.RATING_PART_MAX
    assert f'Up to {_fmt(part)} points, from the best candidate' in text
    oss = ', '.join(f'{k} {_fmt(part * w)}' for k, w in opp.OSS_WEIGHT.items())
    assert oss in text, oss
    assert (f'a strong opportunity {_fmt(part * opp.AI_CODING_WEIGHT["strong"])}, a possible one '
            f'{_fmt(part * opp.AI_CODING_WEIGHT["possible"])}') in text
    assert 0 < opp.AUTO_FACTOR < 1, 'a reviewed signal must always count more than an AI-suggested one'
    assert f'counts {round(opp.AUTO_FACTOR * 100)}%; a reviewed one counts in full' in text
    bands = ', '.join(f'{band} {pts}' for _lo, pts, band in opp.SIZE_BANDS)
    assert f'Up to {opp.SIZE_MAX} points, from committed money only: {bands}, less 0' in text, bands
    assert f'up to {opp.RATING_MAX - opp.SIZE_MAX} points' in text and f'Out of {opp.RATING_MAX}' in text
    for view in ('digital-reform-opportunities', 'digital-reform-opportunity'):
        src = _read(os.path.join(VIEWS, 'procurement', view + '.blade.php'))
        assert "@include('procurement.partials.opportunity-rating-explainer')</x-db.provenance-mark>" in src, view
