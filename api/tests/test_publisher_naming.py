"""No reader-visible text calls the merged unit a "product family" (Group H, 2026-10-20).

The owner named it: the page stays "Products", the unit a reader sees is a PUBLISHER
(the company that makes the product, not the reseller), and a family page's table is
"Product lines". "family" stays in code, keys and URLs (FamilyRank, `?family=`,
`/products/{slug}`), never in what a reader reads.

Scans every Blade view and PHP class in the app, the MCP server's strings (tool
descriptions and answers are read by agents and shown to people), and the agent guide.
Reader-visible means: Blade/HTML text and string literals with a space in them, after
comments are removed. A key (`'family'`, `$fam['family']`), an identifier (`$family`,
`FamilyRank`, `product-family`, `font-family`) is never a hit.
"""
import io
import os
import re
import tokenize

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))

# "family"/"families" as a WORD: not part of an identifier, key, CSS or URL segment.
WORD = re.compile(r"(?<!->)(?<![\w$'\"\-_.\\/])famil(?:y|ies)(?![\w\-_/])", re.I)

# ⚠ ALLOWED, each for a reason. A new entry needs one too.
ALLOWED = [
    # "Budget-line family" is the capital budget's own term (a group of budget lines), not
    # the software unit this rule is about.
    ('budgetLineA.blade.php', 'budget-line family'),
    ('budgetLineFamilyA.blade.php', ''),
    ('capitalproject.blade.php', 'Budget-line family'),
    ('Projects.php', 'budget-line family'),
    # PLUTO's land use 01, "One & Two Family Buildings": housing, in the City's own words (the /map).
    ('MapPage.php', 'two family buildings'),
    # Google Fonts' query parameter.
    ('sub/head.blade.php', 'fonts.googleapis.com'),
    ('layouts/shared.blade.php', 'fonts.googleapis.com'),
    # Query-string parameters (`?family=`), which stay as they are: URLs do not change.
    ('ProcurementController.php', '&family='),
    ('digital-reform-licenses.blade.php', "'?family='"),
]


def _strip(s):
    keep_lines = lambda m: "\n" * m.group(0).count("\n")
    s = re.sub(r"\{\{--.*?--\}\}", keep_lines, s, flags=re.S)
    s = re.sub(r"<!--.*?-->", keep_lines, s, flags=re.S)
    s = re.sub(r"/\*.*?\*/", keep_lines, s, flags=re.S)
    s = re.sub(r"(?m)^[ \t]*//[^\n]*", "", s)
    s = re.sub(r"(?<=[;{}),])[ \t]*//[^\n]*", "", s)
    return s


def _app_files():
    for base in ('app/resources/views', 'app/app'):
        for d, _, fs in os.walk(os.path.join(ROOT, base)):
            for f in fs:
                if f.endswith('.php'):
                    yield os.path.join(d, f)


def _allowed(path, line):
    rel = os.path.relpath(path, ROOT)
    return any(rel.endswith(f) and (not frag or frag.lower() in line.lower()) for f, frag in ALLOWED)


def app_hits():
    hits = []
    for path in _app_files():
        for i, line in enumerate(_strip(open(path, encoding='utf-8').read()).splitlines(), 1):
            if WORD.search(line) and not _allowed(path, line):
                hits.append(f"{os.path.relpath(path, ROOT)}:{i}: {line.strip()[:140]}")
    return hits


def python_string_hits(path):
    """String literals (and f-string text) with a space in them. An `Args:` entry
    naming the `family` PARAMETER is code, not prose."""
    src = open(path, encoding='utf-8').read()
    kinds = {tokenize.STRING, getattr(tokenize, 'FSTRING_MIDDLE', tokenize.STRING)}
    hits = []
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type in kinds and ' ' in tok.string:
            s = re.sub(r"\n\s+family:", "\n", tok.string)
            s = re.sub(r"\b(SELECT|FROM|WHERE)\b.*", "", s, flags=re.S)   # SQL is not prose
            for m in WORD.finditer(s):
                hits.append(f"{os.path.relpath(path, ROOT)}:{tok.start[0]}: …{s[max(0, m.start() - 50):m.end() + 30]!r}")
    return hits


def test_no_view_or_app_string_calls_the_merged_unit_a_family():
    hits = app_hits()
    assert not hits, "reader-visible 'family' (say 'publisher' / 'product line'):\n" + "\n".join(hits[:20])


def test_the_mcp_tools_say_publisher():
    hits = python_string_hits(os.path.join(ROOT, 'api', 'mcp_server.py'))
    assert not hits, "\n".join(hits[:20])


def test_the_agent_guide_says_publisher():
    for p in ('api/seed/agent-guide-procurement.md', 'app/resources/data/agent-guide-procurement.md'):
        txt = open(os.path.join(ROOT, p), encoding='utf-8').read()
        prose = re.sub(r"`[^`]*`", "", txt)            # tool names and routes are code
        assert not WORD.search(prose), p
        assert '**publisher**' in txt


def test_the_scanner_finds_what_it_must():
    """A guard that finds nothing proves nothing: the scanner flags visible text and
    PHP/JS strings, and passes keys, identifiers, CSS and comments."""
    must = ['<h2>Products in this family</h2>', "$x = 'Top ' . $n . ' families';", '<th>Family</th>',
            "label: 'Largest product families'"]
    never = ["$fam['family']", '$family', 'FamilyRank::rank(', "route('x.product-family')",
             'font-family: x;', '{{-- a family note --}}', '// the family rule', "['families' => 1]"]
    for s in must:
        assert WORD.search(_strip(s)), s
    for s in never:
        assert not WORD.search(_strip(s)), s
