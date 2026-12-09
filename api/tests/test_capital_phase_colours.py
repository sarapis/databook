"""Capital project PHASE colours have one owner: script.js's CAP_PHASES (#984).

⚠⚠ ONE COLOUR, ONE MEANING. Before #984 /projects coloured its pins by phase,
/districts by Ten-Year category, and three other capital maps drew every pin
grey: four meanings for one dot. #984 moved the table, its key
(`capPhaseLegendHTML`) and the feature adapter (`capSpineFeatures`) into
script.js. The project page still painted its one pin Construction green
whatever its phase until this guard found it.

What is asserted:
- the five phase colours are written in script.js's CAP_PHASES and nowhere else
  in the app's views, JS or PHP (two unrouted leftovers excepted, each proven
  unrouted here, so the exception cannot outlive them);
- no view assigns a pin a literal colour (`custom_color = '#…'`);
- each capital map reads the owner: /projects and /districts its adapter and
  key, the project page `capPhaseColor`.
"""
import os
import re

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, '..', '..'))
APP = os.path.join(ROOT, 'app')
VIEWS = os.path.join(APP, 'resources', 'views')
SCRIPT = os.path.join(APP, 'public', 'js', 'script.js')

# Unrouted: no controller renders the view and nothing calls the builder.
LEFTOVERS = {
    os.path.join(VIEWS, 'orgproject.blade.php'),
    os.path.join(APP, 'app', 'Custom', 'CapProjectsBuilder2024.php'),
}


def _read(p):
    with open(p, encoding='utf-8') as fh:
        return fh.read()


def _code(src):
    """Source with Blade, block and line comments removed: a guard must not read prose."""
    src = re.sub(r'\{\{--.*?--\}\}', '', src, flags=re.S)
    src = re.sub(r'/\*.*?\*/', '', src, flags=re.S)
    return re.sub(r'(?<![:\'"\\])//[^\n]*', '', src)


def _phases():
    m = re.search(r'var CAP_PHASES = \[(.*?)\];', _read(SCRIPT), flags=re.S)
    assert m, 'CAP_PHASES is not in script.js'
    rows = re.findall(r"\['([^']+)', '([^']+)', '(#[0-9a-fA-F]{6})'\]", m.group(1))
    assert len(rows) == 5, f'CAP_PHASES should hold the five standard phases: {rows}'
    return m, rows


def _app_files():
    for base, exts in ((VIEWS, ('.blade.php',)), (os.path.join(APP, 'public', 'js'), ('.js',)),
                       (os.path.join(APP, 'app'), ('.php',))):
        for dirpath, _dirs, files in os.walk(base):
            for fn in files:
                if fn.endswith(exts):
                    yield os.path.join(dirpath, fn)


def test_the_phase_colours_are_written_only_in_cap_phases():
    m, rows = _phases()
    colours = {c.lower() for _k, _l, c in rows}
    offenders, scanned = [], 0
    for p in _app_files():
        if p.endswith('.min.js') or p in LEFTOVERS:
            continue
        scanned += 1
        body = _code(_read(p)).lower()
        if p == SCRIPT:
            s = _code(_read(SCRIPT))
            body = (s[:s.index('var CAP_PHASES')] + s[s.index('var CAP_PHASES') + len(m.group(0)):]).lower()
        hit = sorted(c for c in colours if c in body)
        if hit:
            offenders.append(f'{os.path.relpath(p, ROOT)}: {hit}')
    assert scanned > 300, f'only {scanned} files scanned: the walk is not looking'
    assert not offenders, 'a phase colour written outside CAP_PHASES:\n' + '\n'.join(offenders)


def test_the_leftovers_excepted_above_are_still_unrouted():
    for p in LEFTOVERS:
        assert os.path.exists(p), f'{p} is gone: drop it from LEFTOVERS'
    calls = []
    for p in _app_files():
        if p in LEFTOVERS:
            continue
        body = _code(_read(p))
        if re.search(r"view\(\s*['\"]orgproject['\"]", body) or 'CapProjectsBuilder2024::' in body:
            calls.append(os.path.relpath(p, ROOT))
    assert not calls, f'a leftover is in use again; it must read CAP_PHASES: {calls}'


def test_no_view_paints_a_pin_a_literal_colour():
    offenders = []
    for dirpath, _dirs, files in os.walk(VIEWS):
        for fn in files:
            p = os.path.join(dirpath, fn)
            if not fn.endswith('.blade.php') or p in LEFTOVERS:
                continue
            if re.search(r"custom_color['\"\]]*\s*=\s*['\"]#", _code(_read(p))):
                offenders.append(fn)
    assert not offenders, f'a pin coloured with a literal, not its phase: {offenders}'


def test_each_capital_map_reads_the_owner():
    need = {
        'projects.blade.php': ('capSpineFeatures(', 'capPhaseLegendHTML('),
        'districts.blade.php': ('capSpineFeatures(', 'capPhaseLegendHTML('),
        'capitalproject.blade.php': ('capPhaseColor(PRJ_PIN_PHASE)',),
    }
    for fn, calls in need.items():
        body = _code(_read(os.path.join(VIEWS, fn)))
        for c in calls:
            assert c in body, f'{fn} no longer calls {c}'
    body = _code(_read(os.path.join(VIEWS, 'capitalproject.blade.php')))
    # one phase only when the id carries one agency project (defect 29, #789)
    assert re.search(r"PRJ_PIN_PHASE = @json\(\$severalAgencyProjects \? null : \(\$kf\['current_phase'\]", body)
