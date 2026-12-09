"""No page shows a reader the word "ceiling" for a master agreement's figure.

Owner decision 2026-09-29: the term is "registered amount" — the most agencies may
buy through the agreement, neither spend nor money on top of committed. Data keys
(`['ceiling']`, `ceiling_total`, `d.ceiling`, `$ceilTotal`) keep their names; only
words on the page changed (48 of them across 15 views).
"""
import glob
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views')


def _visible_ceilings(src):
    masked = re.sub(r'\{\{--.*?--\}\}', lambda m: re.sub(r'[^\n]', ' ', m.group(0)), src, flags=re.S)
    for n, (line, ml) in enumerate(zip(src.split('\n'), masked.split('\n')), 1):
        if ml.strip().startswith('//'):
            continue
        for m in re.finditer(r'\bceilings?\b', line, re.I):
            i, j = m.span()
            if ml[i:j] != m.group(0):
                continue                                          # a Blade comment
            prev = line[i - 1] if i else ''
            nxt = line[j] if j < len(line) else ''
            if prev in "_$.'\"[" or nxt in "_'\"](":
                continue                                          # a key, variable or property
            if re.search(r'(id|class|name)="[^"]*$', line[:i]):
                continue                                          # an attribute value
            yield n, line.strip()[:120]


def test_no_view_shows_a_reader_the_word_ceiling():
    views = sorted(glob.glob(os.path.join(VIEWS, '**', '*.blade.php'), recursive=True))
    assert len(views) > 100, f'only {len(views)} views scanned — the guard is not looking'
    offenders = [f'{os.path.relpath(p, VIEWS)}:{n}: {t}'
                 for p in views for n, t in _visible_ceilings(io.open(p, encoding='utf-8').read())]
    assert not offenders, 'say "registered amount":\n  ' + '\n  '.join(offenders)


def test_the_guard_finds_a_planted_ceiling():
    """The scan must see a real one, or it proves nothing."""
    assert list(_visible_ceilings('<td>a ceiling of $5M</td>'))
    assert not list(_visible_ceilings("{{ $fmtM($r['ceiling']) }} {{-- ceiling --}}"))


def test_the_api_sentences_a_page_shows_say_authorized_limit():
    """Some sentences are built in the api, not the views: the Renewal Review Queue's
    "Vendor lock-in" reason read "…of master-agreement ceilings citywide" on prod
    after the views were renamed (2026-09-29)."""
    src = io.open(os.path.join(ROOT, 'api', 'routers', 'oce.py'), encoding='utf-8').read()
    code = '\n'.join(l for l in src.split('\n') if not l.lstrip().startswith('#'))
    strings = re.findall(r'f?"([^"\n]*)"', code)
    worded = [s for s in strings if re.search(r'\bceilings?\b', s) and ' ' in s.strip()]
    assert not worded, f'api strings that read "ceiling" to a person: {worded}'


# ---- 2026-10-18 (owner): "authorized limit" renamed "registered amount" site-wide ----
# 804 of the 1,166 technology master agreements are requirements contracts, whose registered
# amount is an estimate of need, not a cap; "authorized limit" read as a cap. The glossary
# (App\Custom\Glossary) names the former term once, on purpose.

def _visible(src, pattern):
    masked = re.sub(r'\{\{--.*?--\}\}', lambda m: re.sub(r'[^\n]', ' ', m.group(0)), src, flags=re.S)
    out = []
    for n, (line, ml) in enumerate(zip(src.split('\n'), masked.split('\n')), 1):
        if ml.strip().startswith(('//', '*', '#')):
            continue
        for m in re.finditer(pattern, line, re.I):
            if ml[m.start():m.end()] == m.group(0):
                out.append((n, line.strip()[:120]))
    return out


def test_no_view_shows_a_reader_the_words_authorized_limit():
    offenders = []
    for path in glob.glob(os.path.join(VIEWS, '**', '*.blade.php'), recursive=True):
        for n, line in _visible(io.open(path, encoding='utf-8').read(), r'\bauthorized limits?\b'):
            offenders.append(f'{os.path.relpath(path, VIEWS)}:{n}: {line}')
    assert not offenders, '\n'.join(offenders)


def test_no_view_calls_a_registered_amount_the_most_that_may_be_bought():
    """The cap wording went with the name: "the most that may be bought", "buying power",
    "headroom to buy against" all told readers a requirements contract's estimate was a cap."""
    offenders = []
    for path in glob.glob(os.path.join(VIEWS, '**', '*.blade.php'), recursive=True):
        src = io.open(path, encoding='utf-8').read()
        for pat in (r'the most that may be bought', r'the most agencies may buy', r'buying power', r'headroom to buy against'):
            for n, line in _visible(src, pat):
                offenders.append(f'{os.path.relpath(path, VIEWS)}:{n}: {line}')
    assert not offenders, '\n'.join(offenders)


def test_the_ai_surfaces_use_the_new_name_and_know_the_old_one():
    for rel in ('api/mcp_server.py', 'agent/scope.py'):
        src = io.open(os.path.join(ROOT, rel), encoding='utf-8').read()
        uses = [m.start() for m in re.finditer(r'authorized limit', src, re.I)]
        assert uses, f'{rel}: the agent must still recognise the former name in questions'
        for u in uses:
            assert 'formerly called' in src[max(0, u - 60):u], f'{rel}: "authorized limit" outside the former-name note'
        assert 'most that may be bought' not in src, rel


# ---- 2026-12-02 (MCP overview): the MCP still printed "of authorized limits" ----
# get_master_agreements built the phrase from two f-string fragments ("…of authorized "
# "limits…"), so the per-line scan above never saw it, and its rows said "limit $50.0M".
# Scan the MCP's text with adjacent string literals joined, for the old name AND for a
# registered amount called a "limit" in what an agent reads.
_JOIN_LITERALS = re.compile(r'"\s*\n\s*(?:#[^\n]*\n\s*)*[rf]?"')
_LIMIT_WORDS = re.compile(r'(?:authorized limits?|running limits|\ba limit\b|\blimits (?:apart|are)\b|'
                          r'master-agreement limits|[|:] limit \{)', re.I)


_COMMENT = re.compile(r'(?m)(?:^\s*#.*$|\s#[^"\'\n]*$)')     # code comments are not read by an agent


def _mcp_limit_offenders(src):
    flat = _JOIN_LITERALS.sub('', _COMMENT.sub('', src))
    out = []
    for m in _LIMIT_WORDS.finditer(flat):
        before = flat[max(0, m.start() - 60):m.start()]
        if 'formerly called' in before:
            continue                                   # the one note naming the former term
        out.append(flat[max(0, m.start() - 40):m.end() + 20].replace('\n', ' '))
    return out


def test_the_mcp_never_calls_a_registered_amount_a_limit():
    src = io.open(os.path.join(ROOT, 'api', 'mcp_server.py'), encoding='utf-8').read()
    offenders = _mcp_limit_offenders(src)
    assert not offenders, 'MCP text calling a registered amount a limit:\n' + '\n'.join(offenders)


def test_the_mcp_limit_guard_sees_a_phrase_split_across_literals():
    planted = 'x = (f"{a} of authorized "\n           f"limits; {b} still running")\n'
    assert _mcp_limit_offenders(planted)
    assert _mcp_limit_offenders('f"ends {d} | limit {_ds_m(c)} | x"')
    assert not _mcp_limit_offenders('"a registered amount (formerly called its \\"authorized limit\\")"')


# ---- 2026-10-20 audit (H3, M7): the scan reached rendered Blade text only ----
# "the rest are ceilings with nothing visible drawn against them" was a PHP string the Story
# echoes (`$sbMaLine`), and the masters chart's JS said "Ceiling running in that year" and its
# note "Headroom live in each year". tests/pageprose.py yields prose wherever it lives in page
# code: HTML text, PHP and JS string literals in every view, and app/app/Custom/*.php strings
# (Glossary, AuthorizedLimit and HelpIcon text renders on pages). Data keys are never prose.
import importlib.util as _ilu

_spec = _ilu.spec_from_file_location('pageprose', os.path.join(os.path.dirname(__file__), 'pageprose.py'))
pageprose = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(pageprose)

CUSTOM = os.path.join(ROOT, 'app', 'app', 'Custom')
_CAP_WORDS = re.compile(r'\b(?:ceilings?|headroom)\b', re.I)


def _page_code_files():
    views = sorted(glob.glob(os.path.join(VIEWS, '**', '*.blade.php'), recursive=True))
    custom = sorted(glob.glob(os.path.join(CUSTOM, '*.php')))
    return views, custom


def _cap_word_offenders(paths):
    out = []
    for p in paths:
        src = io.open(p, encoding='utf-8').read()
        for n, text in pageprose.file_prose(p, src):
            for m in _CAP_WORDS.finditer(text):
                out.append(f'{os.path.relpath(p, ROOT)}:{n}: {m.group(0)!r} in {text.strip()[:110]!r}')
    return out


def test_no_page_code_shows_a_reader_ceiling_or_headroom():
    views, custom = _page_code_files()
    assert len(views) > 100 and len(custom) > 20, 'the guard is not looking at page code'
    offenders = _cap_word_offenders(views + custom)
    assert not offenders, 'say "registered amount" (PHP and JS strings render too):\n  ' + '\n  '.join(offenders)


def test_the_page_code_scan_sees_php_and_js_strings_and_skips_keys_and_comments():
    php = "@php\n  $x = 'Only 3 — the rest are ' . 'ceilings with nothing drawn';\n  // a ceiling in a comment\n  $y = $r['ceiling'];\n@endphp"
    js = "<script>\nconst d = { label: 'Ceiling running in that year', data: rows.map(r => +r.ceiling) };\n// headroom note\n</script>"
    found = [t for _, t in pageprose.view_prose(php + '\n' + js)]
    assert any('ceilings with nothing' in t for t in found), found
    assert any('Ceiling running' in t for t in found), found
    assert not any('comment' in t or 'headroom note' in t for t in found), found
    assert not any(t.strip() == 'ceiling' for t in found), 'a data key read as prose'
    assert pageprose.view_prose("datasets: [{ label: 'Headroom live' }]", js_only=True)
