"""A count printed beside committed money comes from the same set; and committed money
and a registered amount are never joined with "+".

⚠⚠ Audit H7 (2026-10-20): Home read "1,240 ($2.68B) expire before 2030" and the Story
"$1.4B across 2,155 contracts". Each money figure is COMMITTED money, which is 0 on a
master agreement; each count included the masters (71 and 346). A reader divides one by
the other and gets a number that describes nothing. The fix serves the count of the set
the money covers (`committed_count`, `committed_active_count`, licences'
`committed_contracts`, `App\\Custom\\CommittedCount::split`).

THE RULE, over app/resources/views and app/app: in any statement that prints a committed
money key (`['committed']`, `['committed_total']`, `['committed_value']`, …), every count
key read beside it (`['count']`, `['active_count']`, `['contracts']`, …) must be a
committed-scoped count, or be read from a variable built by CommittedCount::split.
A statement is a line plus its PHP continuation lines (leading `.`, `?`, `:`), and the
next line (Blade prose wraps: the H7 sentence had its count and its money on two lines).

⚠ Audit P19: "$508.9M committed + $550.0M registered amount" invites the one sum
AuthorizedLimit exists to forbid. No PHP/Blade string beside a money word carries a
standalone "+".
"""
import os
import re

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
ROOT = os.path.dirname(API)
SCAN = ("app/resources/views", "app/app")

COMMITTED_MONEY = re.compile(
    r"\[\s*'(committed|committed_total|committed_value|committed_active_total|"
    r"committed_ended_total|committed_running_total|licenses_committed|expiring_committed)'\s*\]")
COUNT = re.compile(r"(\$\w+)((?:\[[^\]\n]*\])*?)\[\s*'(count|active_count|ended_count|contracts|"
                   r"total_count|expiring|expiring_contracts|n)'\s*\]")
SPLIT_SOURCE = re.compile(r"CommittedCount::split\(")

# (file, a substring of the flagged statement) -> why it may stay.
ALLOWED = {
    # A TABLE COLUMN with its own header ("Tech contracts"), not a count inside a money
    # cell or sentence: the contract count includes masters by the owner's #261 call
    # (masters stay counted; only the summing stops), and the page's lead states the
    # masters' registered amount apart. Flagged only because the next cell is money.
    ("app/resources/views/procurement/digital-reform-agencies.blade.php",
     "{{ number_format($r['contracts']) }}</td>"): "table column (#261)",
    # Same shape: the "Contracts" column of the vendors-by-country table, beside a
    # "Committed" column whose header help says it is ordinary contracts only.
    ("app/resources/views/procurement/digital-reform-vendors.blade.php",
     "{{ number_format($b['contracts']) }}</td>"): "table column (#261)",
}

MONEY_WORDS = re.compile(r"committed|registered|[Ll]imit|ceiling|\$pLim")


def _files():
    for base in SCAN:
        for dp, _, names in os.walk(os.path.join(ROOT, base)):
            for n in sorted(names):
                if n.endswith(".php"):
                    p = os.path.join(dp, n)
                    yield os.path.relpath(p, ROOT), open(p, encoding="utf-8").read()


def _statements(text):
    """(line_no, statement) — a line joined with its PHP continuation lines, plus one more."""
    lines = text.split("\n")
    out = []
    i = 0
    while i < len(lines):
        j = i
        while j + 1 < len(lines) and lines[j + 1].lstrip()[:1] in (".", "?", ":"):
            j += 1
        nxt = lines[j + 1] if j + 1 < len(lines) else ""
        out.append((i + 1, " ".join(lines[i:j + 1]) + " " + nxt))
        i += 1
    return out


def _safe_vars(text):
    """Variables built by CommittedCount::split, or from one (transitively)."""
    safe = set()
    assigns = re.findall(r"(\$\w+)\s*=(?!=)([^;]*);", text)
    for _ in range(4):
        for var, rhs in assigns:
            if SPLIT_SOURCE.search(rhs) or any(re.search(re.escape(s) + r"\b", rhs) for s in safe):
                safe.add(var)
    return safe


def mixed_denominators(text):
    """[(line, statement)] where a committed money key sits beside an any-kind count."""
    safe = _safe_vars(text)
    bad = []
    for no, st in _statements(text):
        if not COMMITTED_MONEY.search(st):
            continue
        for m in COUNT.finditer(st):
            if m.group(1) in safe:
                continue
            bad.append((no, st.strip()[:200]))
            break
    return bad


def plus_joined(text):
    """[(line, literal)]: a string literal with a standalone '+' on a line about money."""
    out = []
    lines = text.split("\n")
    for no, ln in enumerate(lines, 1):
        # The money words may sit on the next lines (an implode over a list).
        if not MONEY_WORDS.search(" ".join(lines[no - 1:no + 2])):
            continue
        for q in ("'", '"'):
            for m in re.finditer(q + r"([^" + q + r"\n\\]*)" + q, ln):
                # A literal holding the other quote is nested JS/HTML quoting
                # ('"' + x + '"'), not prose.
                # A spaced "+" (a separator), not a sign glued to a figure ('+' . $pct).
                if (re.search(r"(^|\s)\+\s|\s\+$", m.group(1))
                        and not re.search(r"['\"]", m.group(1))):
                    out.append((no, m.group(0)))
    return out


def test_a_count_beside_committed_money_is_from_the_same_set():
    bad = []
    for rel, text in _files():
        for no, st in mixed_denominators(text):
            if any(rel == f and snip in st for (f, snip) in ALLOWED):
                continue
            bad.append(f"{rel}:{no}: {st}")
    assert not bad, (
        "a count is printed beside COMMITTED money but counts master agreements too, whose "
        "figure is not in the money (audit H7). Print the committed count (`committed_count`, "
        "`committed_active_count`, `committed_contracts`) or read the pair through "
        "App\\Custom\\CommittedCount::split:\n  " + "\n  ".join(bad))


def test_committed_money_and_a_registered_amount_are_never_joined_with_a_plus():
    bad = [f"{rel}:{no}: {lit}" for rel, text in _files() for no, lit in plus_joined(text)]
    assert not bad, ('a "+" joins money figures on a page about committed money and registered '
                     'amounts (audit P19); state them apart ("; separately, "):\n  ' + "\n  ".join(bad))


def test_the_three_h7_sentences_read_the_same_set():
    rd = lambda p: open(os.path.join(ROOT, p), encoding="utf-8").read()
    assert "CommittedCount::split(" in rd("app/resources/views/procurement/digital-reform.blade.php")
    assert "CommittedCount::split(" in rd("app/resources/views/org_digital_services.blade.php")
    sb = rd("app/resources/views/procurement/partials/digital-services-storyboard.blade.php")
    assert "CommittedCount::split(" in sb and "$licStory['committed_contracts']" in sb


# --- the guard's own checks ----------------------------------------------------------

def test_the_guard_sees_the_shapes_it_exists_to_catch():
    h7_home = ("<strong>{{ number_format($expiring['summary']['count']) }}</strong>\n"
               "of them ({{ $fmtM($expiring['summary']['committed_value'] ?? 0) }}) expire before 2030.\n")
    assert mixed_denominators(h7_home)
    h7_story = ("$x = 'Software licenses come to '\n"
                "    . $sbB($licStory['committed']) . ' across '\n"
                "    . number_format($licStory['contracts']) . ' contracts';\n")
    assert mixed_denominators(h7_story)
    ok = ("@php $s = \\App\\Custom\\CommittedCount::split($sum); $q = $s ? ['n2' => $s['count']] : []; @endphp\n"
          "{{ number_format($s['count']) }} ({{ $fmtM($s['committed']) }})\n"
          "{{ number_format($stats['committed_count']) }} with {{ $fmtM($stats['committed_total']) }}\n")
    assert mixed_denominators(ok) == []
    assert plus_joined("return implode(' + ', [$committed . ' committed', $lim]);")
    assert plus_joined("{{ $pLim ? '+ ' . $pLim : '' }}")
    assert plus_joined("$modelNote = implode(' + ', $models);") == []
