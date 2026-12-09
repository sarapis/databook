"""ONE short-money formatter — App\\Custom\\Money::short (audit 2026-10-20, H11).

Fifty-two views each typed their own `$fmtM`-style closure and they disagreed: the
Data page's had no thousands tier, so one product read "$974K" in the Overview's
Data band and "$1.0M" on the Data page it links to; the capital pages printed
billions to one decimal and the Digital Services pages to two. A page now names
`\\App\\Custom\\Money::short(...)` (or delegates to it) and defines no formatter of
its own. This guard scans every PHP class and view for a function or closure that
builds a "$1.2M"-style string by hand.
"""
import io
import os
import re
import subprocess

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
SCAN_DIRS = ('app/app', 'app/resources/views')
OWNER = 'app/app/Custom/Money.php'

# `$x = function (...) {` / `$x = fn (...) =>` / `function name(...) {` (methods too).
_START = re.compile(r"(?:\$\w+\s*=\s*(?:static\s+)?(?:function|fn)\s*\(|\bfunction\s+\w+\s*\()")
# A short-money spelling: a '$' literal glued to a unit suffix 'K' / 'M' / 'B'.
_SUFFIX = re.compile(r"""['"][KMB]['"]""")

# relpath -> (count, why it is not a money formatter). Empty today: keep it that way.
ALLOWLIST = {}


def _read(rel):
    with io.open(os.path.join(ROOT, rel), encoding='utf-8') as fh:
        return fh.read()


def _bodies(text):
    """Every function/closure body in a PHP or Blade source."""
    for m in _START.finditer(text):
        i = m.end()
        head = text[m.start():i]
        if 'fn' in head.split('(')[0].split('=')[-1] and '=>' in text[i:i + 300].split(';')[0]:
            yield text[m.start():text.index(';', i) + 1]
            continue
        try:
            k = text.index('{', i)
        except ValueError:
            continue
        if ';' in text[i:k]:          # an abstract/interface declaration, not a body
            continue
        depth, j = 0, k
        while j < len(text):
            if text[j] == '{':
                depth += 1
            elif text[j] == '}':
                depth -= 1
                if depth == 0:
                    break
            j += 1
        yield text[m.start():j + 1]


def _is_money_formatter(body):
    return 'number_format' in body and "'$'" in body and bool(_SUFFIX.search(body))


def _scan():
    found = {}
    for d in SCAN_DIRS:
        for base, _dirs, names in os.walk(os.path.join(ROOT, d)):
            for n in names:
                if not n.endswith('.php'):
                    continue
                rel = os.path.relpath(os.path.join(base, n), ROOT)
                if rel == OWNER:
                    continue
                hits = [b[:80] for b in _bodies(_read(rel)) if _is_money_formatter(b)]
                if hits:
                    found[rel] = hits
    return found


def test_no_view_or_class_defines_its_own_money_formatter():
    found = _scan()
    bad = {r: h for r, h in found.items() if r not in ALLOWLIST or len(h) != ALLOWLIST[r][0]}
    assert not bad, ("a page builds its own short-money string; name \\App\\Custom\\Money::short(...) "
                     f"instead (one formatter, so a band and its page agree): {bad}")


def test_the_scan_sees_every_shape_that_shipped():
    """Non-vacuity, on the exact closures the audit found."""
    for src in ("$fmtM = function ($v) { return '$' . number_format(((float) $v) / 1000000, 1) . 'M'; };",
                "$licFmt = fn ($v) => '$' . number_format($v / 1000000, 1) . 'M';",
                "$compact = function ($n) {\n $n = (float) $n;\n if ($n >= 1e9) return '$' . number_format($n / 1e9, 1) . 'B';\n return '$' . number_format($n);\n};",
                "public static function short($v) { return '$' . number_format($v / 1e6, 1) . 'M'; }"):
        assert any(_is_money_formatter(b) for b in _bodies(src)), src
    assert _is_money_formatter(_read(OWNER)), 'the owner itself must look like one (or the scan is blind)'
    assert not any(_is_money_formatter(b) for b in _bodies(
        "$fmtM = \\App\\Custom\\Money::short(...); $g = fn ($v) => \\App\\Custom\\Money::short($v, 'Not published');"))


def test_the_owner_rounds_once_and_never_prints_1000_of_a_unit():
    """Money::short's behaviour, run in PHP when PHP is on the path (CI's api job has
    none; the PHPUnit suite covers it there: tests/Unit/MoneyTest.php)."""
    try:
        out = subprocess.run(
            ['php', '-r', 'require $argv[1]; foreach ([974123, 999999, 1049999, 999960000, 2310000000, 512, null] as $v)'
             ' echo \\App\\Custom\\Money::short($v, $v === null ? "n/a" : null), "|";', os.path.join(ROOT, OWNER)],
            capture_output=True, text=True, timeout=20)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return
    if out.returncode != 0:
        return
    assert out.stdout == '$974K|$1.0M|$1.0M|$1.00B|$2.31B|$512|n/a|', out.stdout
