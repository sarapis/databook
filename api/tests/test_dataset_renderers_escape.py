"""City text in the dataset tables' FUNCTION renderers is printed as text (review 2026-11-20 M18).

`app/app/Custom/*Datasets.php` hand DataTables a JS function per computed column
(`data: function (r) {…}`). DataTables puts whatever such a function returns into the cell
as HTML, and the page-wide default escape (`db-tables.js`) only covers columns that read a
NAMED field. So every renderer must escape the source text it interpolates (`escHtml`) and
offer a source link only when it is http(s) (`httpHref`), both in `public/js/script.js`.

This test EXECUTES every renderer in those files with node: each one runs on a row whose
every field holds markup and a `javascript:` address, against the real helpers from
script.js, and its output may hold neither. A renderer added without the escape fails here;
`test_the_guard_catches_a_renderer_that_prints_a_field_raw` proves the check bites.
"""
import glob
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
CUSTOM = os.path.join(ROOT, 'app', 'app', 'Custom')
SCRIPT_JS = os.path.join(ROOT, 'app', 'public', 'js', 'script.js')

# Our own ids, never City text: a renderer may print them as they are.
OWN_IDS = ('wegov-org-id', 'wegov_org_id', 'org_id')
# The helpers the renderers call, executed from script.js itself.
HELPERS = ('escHtml', 'httpHref', 'slug', 'toFin', 'toFinShortK', 'commaThousands', 'dbDateShown', 'toDashDate',
           'usToDashDate', 'toUsDateNowrap', 'censusEstimate')
# The date helper every page loads in its head (sub/head.blade.php): the date formatters call it.
DB_DATE_JS = os.path.join(ROOT, 'app', 'public', 'js', 'db-date.js')

pytestmark = pytest.mark.skipif(not shutil.which('node'), reason='node not installed')


def _php_strings(src):
    """Every single-quoted PHP string outside comments, as its value. A string joined to a
    PHP expression (`'…r["' . $c[1] . '"]…'`) is read with the expression as `FIELD`."""
    out, i, n = [], 0, len(src)
    while i < n:
        c = src[i]
        if c == '#' or src.startswith('//', i):
            i = src.find('\n', i)
            i = n if i < 0 else i
        elif src.startswith('/*', i):
            i = src.find('*/', i) + 2
        elif c == '"':
            i += 1
            while i < n and src[i] != '"':
                i += 2 if src[i] == '\\' else 1
            i += 1
        elif c == "'":
            buf = []
            while True:
                i += 1
                while src[i] != "'":
                    if src[i] == '\\' and src[i + 1] in "\\'":
                        buf.append(src[i + 1])
                        i += 2
                    else:
                        buf.append(src[i])
                        i += 1
                i += 1
                joined = re.match(r"\s*\.\s*\$\w+(?:\[[^\]]*\])*\s*\.\s*'", src[i:])
                if not joined:
                    break
                buf.append('FIELD')
                i += joined.end() - 1
            out.append(''.join(buf))
        else:
            i += 1
    return out


def renderers(files=None):
    """[(file, js source)] for every function renderer in the dataset files."""
    out = []
    for path in files or sorted(glob.glob(os.path.join(CUSTOM, '*Datasets.php'))):
        with open(path, encoding='utf-8') as fh:
            for s in _php_strings(fh.read()):
                if re.match(r'\s*function\s*\(\s*r\s*\)', s):
                    out.append((os.path.basename(path), s))
    return out


def _helpers_js():
    with open(SCRIPT_JS, encoding='utf-8') as fh:
        js = fh.read()
    parts = []
    for name in HELPERS:
        m = re.search(r'^function ' + name + r'\(.*?^\}', js, re.S | re.M)
        assert m, f'{name} is gone from script.js'
        parts.append(m.group(0))
    with open(DB_DATE_JS, encoding='utf-8') as fh:
        parts.insert(0, 'var window = globalThis;\n' + fh.read())
    return '\n'.join(parts)


RUNNER = r"""
const SRC = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const OWN = %(own)s;
// Two rows. In each, every field holds the mark several times over, so a renderer that
// slices a field, or splits it on ";", still finds the mark in each piece; our own ids are
// numbers. One row's mark is markup (an element, and both quotes to break out of an
// attribute), the other's a javascript: address.
const rowOf = (mark, bare) => new Proxy({}, {get: (t, k) => typeof k !== 'string' ? undefined
    : OWN.includes(k) ? (bare ? undefined : 170010056)
    : bare && /date/i.test(k) ? '' : Array(8).fill(mark).join(';')});
// (`!` because slug() drops it and escHtml keeps it: a raw `!"` is a quote that closed an
// attribute early, an escaped one reads `!&quot;`.) The `bare` row takes the other branch
// of a renderer that links only when it has our id or a date: no id, no dates.
const rows = [rowOf('<!"\'>'), rowOf('<!"\'>', true), rowOf('javascript:qq')];
// Then one row per field the renderer reads, holding ONLY that field (every other field
// missing), so a fallback branch taken when a link field is empty runs too (review
// 2026-11-22 S2: CROL ShortTitle's `return t` ran only when nothing resolved). A renderer
// that cannot run on such a row (it splits a field that is missing) is skipped for it.
const only = (k, mark) => new Proxy({}, {get: (t, key) => key === k ? Array(8).fill(mark).join(';') : undefined});
const bad = [];
for (const [where, src] of SRC) {
    const keys = [...new Set([...src.matchAll(/r\[\s*["']([^"']+)["']\s*\]/g)].map(m => m[1]))]
        .filter(k => !OWN.includes(k));
    const single = keys.flatMap(k => [only(k, '<!"\'>'), only(k, 'javascript:qq')]);
    for (const row of rows.concat(single)) {
        let out;
        const isSingle = !rows.includes(row);
        try { out = String((0, eval)('(' + src + ')')(row)); }
        catch (e) { if (isSingle) continue; bad.push([where, src.slice(0, 160), 'threw ' + e]); break; }
        if (out.includes('<!') || out.includes('!"') || out.includes("!'")
            || /href\s*=\s*["']?\s*javascript:/i.test(out)) {
            bad.push([where, src.slice(0, 160), out.slice(0, 200)]);
            break;
        }
    }
}
console.log(JSON.stringify(bad));
"""


def run(found):
    prog = _helpers_js() + '\n' + RUNNER % {'own': json.dumps(OWN_IDS)}
    res = subprocess.run(['node', '-e', prog], input=json.dumps(found), capture_output=True,
                         text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


def test_every_dataset_renderer_prints_city_text_as_text():
    found = renderers()
    assert len(found) > 150, f'only {len(found)} renderers found: the extraction broke'
    bad = run(found)
    assert bad == [], 'renderers that print a field as markup or a non-http(s) link:\n' + \
        '\n'.join(f'  {w}: {s} -> {o}' for w, s, o in bad)


def test_the_guard_catches_a_renderer_that_prints_a_field_raw(tmp_path):
    """The check bites: the shapes the review found (CROLDatasets ShortTitle, Auctions'
    URL as an href) and a multi-line renderer printing a local copy of a field."""
    php = tmp_path / 'FakeDatasets.php'
    php.write_text("""<?php
        'flds' => [
            'function (r) { return `<a href="${r["URL"]}" target="_blank">${escHtml(r["Title"])}</a>` }',
            'function (r) { var t = r["ShortTitle"] || ""; return `${t} <a href="/x">View</a>` }',
            'function (r) { var t = r["ShortTitle"] || ""; if (r["resolved_ctr_id"]) return `${escHtml(t)} <a href="/c/${escHtml(r["resolved_ctr_id"])}">View</a>`; return t; }',
            'function (r) {
                var code = r["AdditionalDescription1"].split(";")[2];
                return `<a href="/t/${escHtml(code)}">${code}</a>`;
            }',
            'function (r) { return r["wegov-org-id"] ? `<a href="/o/${r["wegov-org-id"]}">${escHtml(r["Agency"])}</a>` : r["Agency"] }',
            'function (r) { return `<a href="/o/${r["wegov-org-id"]}">${escHtml(r["wegov-org-name"])}</a>` }',
            # 'function (r) { return r["commented out"] }',
        ],""", encoding='utf-8')
    found = renderers([str(php)])
    assert len(found) == 6, 'the commented-out renderer is not read'
    bad = run(found)
    assert [b[1] for b in bad] == [s[:160] for _, s in found[:5]], \
        'each raw field is caught, the fallback branches too (S2: only when no link field is set); our own id beside an escaped name is not'


def test_a_real_link_and_plain_text_still_read_as_they_did():
    """The escape changes nothing for ordinary rows: the Auctions title links to its
    https address, and a name with an ampersand reads as one."""
    src = [s for f, s in renderers() if f == 'AuctionsDatasets.php' and 'Title' in s][0]
    prog = _helpers_js() + '\nconsole.log((' + src + ')({URL: "https://x.org/a?b=1&c=2", Title: "Parks & Rec"}))'
    out = subprocess.run(['node', '-e', prog], capture_output=True, text=True, check=True).stdout.strip()
    assert out == '<a href="https://x.org/a?b=1&amp;c=2" target="_blank">Parks &amp; Rec</a>'


# ── Row expanders (review 2026-11-22 S3) ────────────────────────────────────────────────
# A view's `details(d)` builds the child row DataTables opens under a row, as an HTML
# string: every City field it splices in must go through escHtml (a money figure through
# toFin, which prints digits only). Our own ids may go in as they are.
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views')
# A field between two string pieces: `'…' + d["X"] + '…'` (arithmetic inside toFin is not).
RAW_SPLICE = re.compile(r"""['"]\s*\+\s*d\[\s*["']([^"']+)["']\s*\]\s*\+\s*['"]""")


def raw_splices(src):
    return [m.group(1) for m in RAW_SPLICE.finditer(src) if m.group(1) not in OWN_IDS]


def expander_views(root=VIEWS):
    out = []
    for path in sorted(glob.glob(os.path.join(root, '**', '*.blade.php'), recursive=True)):
        with open(path, encoding='utf-8') as fh:
            src = fh.read()
        if re.search(r'function\s+(?:\w*[dD]etails)\s*\(', src):
            out.append((os.path.relpath(path, root), src))
    return out


def test_no_row_expander_splices_a_city_field_raw():
    views = expander_views()
    names = {v for v, _ in views}
    for must in ('orgsection.blade.php', 'noticessection.blade.php', 'auctions.blade.php',
                 'distsection.blade.php', 'distprojectsection.blade.php', 'titlesection.blade.php',
                 'orgproject.blade.php', 'mProject.blade.php', 'budgetLineA.blade.php'):
        assert must in names, f'{must} no longer has a row expander: the scan lost it'
    bad = {v: raw_splices(src) for v, src in views if raw_splices(src)}
    assert bad == {}, f'row expanders putting City fields into HTML unescaped: {bad}'


def test_the_expander_guard_catches_a_raw_field():
    assert raw_splices("""'<tr><td>X:</td><td>'+d["Explanation"]+'</td></tr>'""") == ['Explanation']
    assert raw_splices("""'<td>' + d['comm_no'] + '</td>'""") == ['comm_no']
    assert raw_splices("""'<td>'+escHtml(d["Explanation"])+'</td>'""") == []
    assert raw_splices("""'<a href="/o/' +d["wegov-org-id"]+ '">'""") == []


def test_the_org_contract_work_table_escapes_its_cells():
    with open(os.path.join(VIEWS, 'orgsection.blade.php'), encoding='utf-8') as fh:
        src = fh.read()
    block = src[src.index("$('#ocw-body')") - 900:src.index("$('#ocw-body')")]
    for field in ('c.agency', 'c.contract_title', 'c.ctr_id', 'c.start_date', 'c.end_date'):
        assert re.search(r'escHtml\(\s*' + re.escape(field), block), f'{field} goes into #ocw-body raw'
