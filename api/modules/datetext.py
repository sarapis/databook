"""Dates as a reader sees them: ONE format site-wide, "March 31, 2030" (owner, 2026-12-04).

The City publishes dates three ways (ISO "2030-03-31", "20300331", "03/31/2030"), and the site printed at least
seven ("Mar 31, 2030", "31 Mar 2030", "2030-03-31", "03/31/2030"…), sometimes two on one page. Every date a person
reads is now written by this rule: an api sentence or email here, a page through App\\Custom\\DateText, a script
through DBDate (app/public/js/db-date.js). The three are pinned to ONE table of cases,
app/tests/fixtures/date-text.json, by tests/test_date_text.py and the app's DateTextTest.

- date():      "March 31, 2030"
- date_time(): "March 31, 2030, 3:15 pm" (a date-only value stays "March 31, 2030")
- month():     "March 2030"
- month_day(): "March 31", only where the year is already on the line
- order():     "2030-03-31", the sort key a table orders a formatted date by (never shown)
- sentence():  every MM/DD/YYYY or YYYY-MM-DD inside a sentence written as date()

A date-only value is read as written (no time-zone shift); a timestamp with an offset is shown in New York time. A
value that does not parse is returned unchanged: it is still what the City published. DISPLAY only: never key,
compare, store or search on the result (machine dates stay ISO: inputs, URLs, JSON, feeds, sitemaps).
"""
from __future__ import annotations

import datetime as dt
import re
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
MONTHS = ("January", "February", "March", "April", "May", "June",
          "July", "August", "September", "October", "November", "December")

_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?\s*(Z|[+-]\d{2}(?::?\d{2})?)?)?$")
_COMPACT = re.compile(r"^(\d{4})(\d{2})(\d{2})$")
_US = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})(?:\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([AaPp][Mm])?)?$")
_YM = re.compile(r"^(\d{4})-(\d{2})$")
# Its own output read back ("March 31, 2030"), so a date a person or a model copies from a page is a date again.
_LONG = re.compile(r"^(" + "|".join(MONTHS) + r") (\d{1,2}), (\d{4})$")
# Inside a sentence: a whole MM/DD/YYYY or YYYY-MM-DD, not part of a longer number or id.
_IN_SENTENCE = re.compile(r"(?<![\w/-])(?:(\d{1,2})/(\d{1,2})/(\d{4})|(\d{4})-(\d{2})-(\d{2}))(?:(?:,?\s+|T)(\d{1,2}):(\d{2})(?::\d{2}(?:\.\d+)?([+-]\d{2}(?::?\d{2})?)?)?(?:\s*([AaPp][Mm])(?![A-Za-z])|(Z))?(?![\w:]))?(?![\w/-]|\.\d)")
# Left exactly as they are: a URL, a markdown link's target, and `code` (a value a reader or a model copies).
_KEEP = re.compile(r"https?://\S+|\]\([^)]*\)|`[^`]*`")


def _parse(value):
    """(date, time or None) in New York, or None when the value is not a date."""
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        if value.time() == dt.time(0):                  # a date object at midnight is a DATE: read as written
            return value.date(), None
        v = value.astimezone(NY) if value.tzinfo else value
        return v.date(), v.time()
    if isinstance(value, dt.date):
        return value, None
    s = str(value).strip()
    try:
        m = _ISO.match(s)
        if m:
            y, mo, d, hh, mm, ss, tz = m.groups()
            day = dt.date(int(y), int(mo), int(d))
            if hh is None:
                return day, None
            t = dt.datetime(day.year, day.month, day.day, int(hh), int(mm), int(ss or 0))
            if tz:
                mins = tz[1:].replace(":", "")
                off = 0 if tz == "Z" else (1 if tz[0] == "+" else -1) * (int(mins[:2]) * 60 + int(mins[2:4] or 0))
                t = t.replace(tzinfo=dt.timezone(dt.timedelta(minutes=off))).astimezone(NY).replace(tzinfo=None)
            return t.date(), t.time()
        m = _COMPACT.match(s)
        if m:
            return dt.date(int(m[1]), int(m[2]), int(m[3])), None
        m = _US.match(s)
        if m:
            mo, d, y, hh, mm, ss, ap = m.groups()
            day = dt.date(int(y), int(mo), int(d))
            if hh is None:
                return day, None
            h = int(hh)
            if ap:
                h = h % 12 + (12 if ap.lower() == "pm" else 0)
            return day, dt.time(h, int(mm), int(ss or 0))
        m = _LONG.match(s)
        if m:
            return dt.date(int(m[3]), MONTHS.index(m[1]) + 1, int(m[2])), None
        m = _YM.match(s)
        if m:
            return dt.date(int(m[1]), int(m[2]), 1), "month"
    except ValueError:
        return None
    return None


def _empty(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def date(value):
    """ "March 31, 2030"; a value that is not a date unchanged; None/"" -> None."""
    if _empty(value):
        return None
    p = _parse(value)
    if p is None or p[1] == "month":
        return value
    d = p[0]
    return f"{MONTHS[d.month - 1]} {d.day}, {d.year}"


def date_time(value):
    """ "March 31, 2030, 3:15 pm"; a date-only value as date()."""
    if _empty(value):
        return None
    p = _parse(value)
    if p is None or p[1] is None or p[1] == "month":
        return date(value)
    t = p[1]
    h = t.hour % 12 or 12
    return f"{date(p[0])}, {h}:{t.minute:02d} {'am' if t.hour < 12 else 'pm'}"


def month(value):
    """ "March 2030"."""
    if _empty(value):
        return None
    p = _parse(value)
    if p is None:
        return value
    return f"{MONTHS[p[0].month - 1]} {p[0].year}"


def month_day(value):
    """ "March 31", only where the line already gives the year."""
    if _empty(value):
        return None
    p = _parse(value)
    if p is None or p[1] == "month":
        return value
    return f"{MONTHS[p[0].month - 1]} {p[0].day}"


def order(value) -> str:
    """ "2030-03-31": the key a table sorts a formatted date by; "" when it is not a date."""
    if _empty(value):
        return ""
    p = _parse(value)
    return p[0].isoformat() if p else ""


def sentence(text):
    """Every whole MM/DD/YYYY (with the City's "10:00 AM" after it, if any) or YYYY-MM-DD (with a time, and an
    offset shown in New York time) in a text written as date() / date_time(); a URL, a markdown link's target and `code` are left as they are, and so is the rest."""
    if not text:
        return text

    def sub(m):
        try:
            if m.group(3):
                d = dt.date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
            else:
                d = dt.date(int(m.group(4)), int(m.group(5)), int(m.group(6)))
        except ValueError:
            return m.group(0)
        if m.group(7):
            h, mi, ap, tz = int(m.group(7)), int(m.group(8)), m.group(10), m.group(9) or m.group(11)
            if mi > 59 or h > (12 if ap else 23):
                return m.group(0)
            if tz:                                        # an instant: shown in New York time, as date_time() does
                return date_time(f"{d.isoformat()} {h:02d}:{mi:02d}:00{tz}")
            if ap:
                h = h % 12 + (12 if ap.lower() == "pm" else 0)
            if h or mi:                                   # midnight ("12:00:00 AM", "00:00") is a date-only stamp
                return date_time(dt.datetime(d.year, d.month, d.day, h, mi))
        return date(d)
    s, out, at = str(text), [], 0
    for k in _KEEP.finditer(s):
        out += [_IN_SENTENCE.sub(sub, s[at:k.start()]), k.group(0)]
        at = k.end()
    return "".join(out) + _IN_SENTENCE.sub(sub, s[at:])
