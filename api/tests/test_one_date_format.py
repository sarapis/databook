"""No view, class, script or api text formats a reader's date itself (owner, 2026-12-04: ONE format, "March 31, 2030").

The rule lives once per language: App\\Custom\\DateText (pages), DBDate in js/db-date.js (scripts),
api/modules/datetext.py (sentences, emails). Before it, the site printed "Mar 31, 2030", "31 Mar 2030",
"2030-03-31" and "03/31/2030", two of them on one page. A MACHINE date (an <input type=date> value, a URL, JSON,
a feed, a sitemap, a calendar file, a file name, a cache key) stays ISO: those formats are listed below, and
anything else needs the helper or a reasoned entry in EXEMPT.
"""
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
APP = os.path.join(ROOT, 'app')

# Formats a machine reads, or that hold no date a person reads as one.
MACHINE_PHP = {'Y', 'Y-m-d', 'Ymd', 'Y-m', 'Ym', 'Y-m-d H:i:s', 'Y-m-d H:i', 'Y-m-d\\TH:i', 'Y-m-d\\TH:i:s',
               'Y-m-d\\TH:i:sP', 'Y-m-d\\TH:i:s\\Z', 'Ymd\\THis\\Z', 'YmdHis', 'c', 'U', 'z', 'G', 'H', 'i', 'n', 'N',
               'j', 'w', 'g:i a', 'g:ia', 'H:i', '%r%a', 'D, d M Y H:i:s \\G\\M\\T', 'D, d M Y H:i:s O', 'r', 'u', 'v'}
# file -> {format: why}. Keep this short: a reader's date belongs in DateText.
EXEMPT_PHP = {
    'app/resources/views/rss.blade.php': {'D, d M Y H:i:s O': 'RSS pubDate is RFC 822 by the spec'},
    'app/resources/views/partials/org-news/meeting.blade.php': {
        'M': "a meeting's date tile: the month's three letters; the full date is beside it for screen readers",
        'D': "a meeting's date tile: the weekday's three letters"},
    # The News section's day tiles (owner, 2026-12-07): the weekday's three letters over the day's number; each tile's
    # title carries the full date (DateText::date).
    'app/resources/views/news.blade.php': {'D': "This week's day tile: the weekday's three letters"},
    'app/resources/views/news/calendar.blade.php': {'D': "the Calendar's day strip: the weekday's three letters"},
}

PHP_CALL = re.compile(r"""(?:->format|(?<![\w>$])date|->isoFormat|->translatedFormat|date_format)\(\s*(?:\$\w+\s*,\s*)?(['"])(.*?)\1""")


def _files(base, exts):
    for d, _, fs in os.walk(base):
        if '/vendor' in d or '/node_modules' in d or '/storage' in d:
            continue
        for f in fs:
            if f.endswith(exts):
                yield os.path.join(d, f)


def _rel(p):
    return os.path.relpath(p, ROOT)


def test_no_php_or_blade_formats_a_readers_date_itself():
    bad = []
    for p in list(_files(os.path.join(APP, 'app'), ('.php',))) + list(_files(os.path.join(APP, 'resources', 'views'), ('.php',))) \
            + list(_files(os.path.join(APP, 'routes'), ('.php',))):
        rel = _rel(p)
        if rel.endswith('Custom/DateText.php'):
            continue
        for n, line in enumerate(io.open(p, encoding='utf-8'), 1):
            for m in PHP_CALL.finditer(line):
                fmt = m.group(2).replace('\\\\', '\\')
                if fmt in MACHINE_PHP or fmt in EXEMPT_PHP.get(rel, {}):
                    continue
                bad.append(f'{rel}:{n}: {fmt!r}')
    assert bad == [], 'format a reader\'s date with App\\Custom\\DateText:\n' + '\n'.join(bad)


JS_BAD = re.compile(r"toLocaleDateString\(|\bmonth:\s*['\"](?:short|long|numeric|2-digit)['\"]|toLocaleString\([^)]*\bmonth\b")
EXEMPT_JS = {}


def test_no_script_formats_a_readers_date_itself():
    bad = []
    for p in list(_files(os.path.join(APP, 'public', 'js'), ('.js',))) + list(_files(os.path.join(APP, 'resources', 'views'), ('.php',))):
        rel = _rel(p)
        if rel.endswith('js/db-date.js') or '/vendor/' in rel or '.min.js' in rel:
            continue
        for n, line in enumerate(io.open(p, encoding='utf-8'), 1):
            if JS_BAD.search(line) and n not in EXEMPT_JS.get(rel, ()):
                bad.append(f'{rel}:{n}: {line.strip()[:120]}')
    assert bad == [], 'format a reader\'s date with DBDate (js/db-date.js):\n' + '\n'.join(bad)


# strftime / f-string specs that write a month name or a US date for a reader. strptime (reading) is fine.
PY_BAD = re.compile(r"""strftime\(\s*(['"])[^'"]*%(?:b|B|a|A|m/|-d|d\s)[^'"]*\1|\{[^{}:]+:[^{}]*%(?:b|B)[^{}]*\}""")
EXEMPT_PY = {
    # the unmapped-entities alert emailed to the ops address only (ALERT_TO): an ops timestamp, never a reader's date
    'api/data_scheduler.py': (1605,),
}


def test_no_api_text_formats_a_readers_date_itself():
    bad = []
    for base in ('api', 'agent'):
        for p in _files(os.path.join(ROOT, base), ('.py',)):
            rel = _rel(p)
            if '/tests/' in rel or rel.endswith('modules/datetext.py'):
                continue
            for n, line in enumerate(io.open(p, encoding='utf-8'), 1):
                if PY_BAD.search(line) and n not in EXEMPT_PY.get(rel, ()):
                    bad.append(f'{rel}:{n}: {line.strip()[:120]}')
    assert bad == [], 'write a reader\'s date with modules/datetext:\n' + '\n'.join(bad)
