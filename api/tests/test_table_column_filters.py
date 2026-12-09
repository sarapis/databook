"""Per-column table filters have ONE builder: `DBTable.columnFilters` (db-tables.js, #986/#988).

⚠⚠ WHY. About 16 views built their own filter row inside `initComplete`, three
ways: an unlabelled `<select class="filter">` whose only label was a
"- Column -" placeholder, option values pasted into HTML as strings, and three
different searches. Each copy drifted on its own. #986 and #988 moved every one
to the builder, which emits the design system's labelled `.db-field` with "All".

What is asserted, on view CODE (comments stripped):
- every view filtering by its dataset's `fltsCols` hands them to the builder;
- no view builds a select into the table toolbar, or the old placeholder;
- the builder still labels each field and escapes an exact match.

The publication-date pickers (`#pub_date_filter`, `filter-top`) are a different
control, one select outside the toolbar, and are not covered here.
"""
import os
import re

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, '..', '..'))
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views')
BUILDER = os.path.join(ROOT, 'app', 'public', 'js', 'db-tables.js')


def _read(p):
    with open(p, encoding='utf-8') as fh:
        return fh.read()


def _code(src):
    src = re.sub(r'\{\{--.*?--\}\}', '', src, flags=re.S)
    src = re.sub(r'/\*.*?\*/', '', src, flags=re.S)
    return re.sub(r'(?<![:\'"\\])//[^\n]*', '', src)


def _views():
    for dirpath, _dirs, files in os.walk(VIEWS):
        for fn in files:
            if fn.endswith('.blade.php'):
                p = os.path.join(dirpath, fn)
                yield os.path.relpath(p, VIEWS), _code(_read(p))


FLTS = re.compile(r"\{\{\s*\$details\['fltsCols'\]\s*\}\}")


def test_every_view_filtering_its_columns_uses_the_builder():
    users, offenders = 0, []
    for name, body in _views():
        if 'DBTable.columnFilters(' in body:
            users += 1
        for m in FLTS.finditer(body):
            head = body[max(0, m.start() - 400):m.start()]
            call = head.rfind('DBTable.columnFilters(')
            # the columns option of a builder call, not a hand-built .every() loop
            if call < 0 or ')' in re.sub(r'\([^()]*\)', '', head[call + len('DBTable.columnFilters('):]):
                offenders.append(name)
    assert users >= 20, f'only {users} views call DBTable.columnFilters: the walk is not looking'
    assert not offenders, f"fltsCols filtered outside DBTable.columnFilters: {sorted(set(offenders))}"


def test_no_view_builds_a_filter_select_into_the_toolbar():
    toolbar = re.compile(r"""appendTo\(\s*\$\(\s*['"]div\.toolbar \.row['"]\s*\)\s*\)""")
    placeholder = re.compile(r"""['"]-\s*['"]\s*\+\s*\$\(column\.header\(\)\)""")
    select_in = re.compile(r"""\$\(\s*['"]div\.toolbar \.row['"]\s*\)\.append\(\s*['"]<select""")
    offenders = [name for name, body in _views()
                 if toolbar.search(body) or placeholder.search(body) or select_in.search(body)]
    assert not offenders, f'a hand-built column filter (use DBTable.columnFilters): {offenders}'


def test_the_builder_labels_each_field_and_escapes_an_exact_match():
    src = _code(_read(BUILDER))
    fn = src[src.index('function columnFilters('):src.index('window.DBTable')]
    assert "$('<label></label>').attr('for', id)" in fn, 'each select needs its label'
    assert "opts.all || 'All'" in fn, 'the empty choice reads All'
    assert 'escapeRegex(v)' in fn, 'an exact match must escape the value'
    assert ".text(txt)" in fn and '.html(' not in fn, 'option text is set as text, never parsed'
