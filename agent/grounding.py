"""The grounding check: every figure in an answer must appear in a tool result.

The civic-AI agent answers from the Databook and govoss.cat MCP tools. A model
can still write a figure no tool returned: a misremembered total, a sum it did
itself, a number carried over from training. This check finds every figure in
the final answer (money, counts, percentages, dates, contract ids) and keeps a
sentence only when each of its figures is backed by something a tool returned
in that conversation. Unbacked sentences are removed and listed, never silently
rewritten.

⚠ Values, not strings. Tools print "$7,180.8M"; an answer may say "$7.18
billion". Money and counts are compared as numbers: the answer may ROUND a figure a
tool printed (to the precision it writes, and within 1%), never move it; dates and ids
are compared exactly. A count is backed only by a whole number a tool printed (never
by money, a decimal, a date's day or an id), a percentage only by a printed share
(review 2026-11-20 M13).

⚠ A derived figure is unbacked by design. "That is 29% of the total" is a sum the
model did itself; if no tool printed 29%, the sentence goes. The tools serve the
analysis's own figures precisely so the agent does not compute them.

Pure functions, no network or model calls, so it is tested on its own.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_SCALE = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mn": 1e6, "million": 1e6,
          "b": 1e9, "bn": 1e9, "billion": 1e9}

# $1,234.5M | $7.18 billion | $108,969 | $1.9M
_MONEY = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)\s*(k|m|mn|b|bn|thousand|million|billion)?\b", re.I)
# 12.5% | 48.7 percent
_PCT = re.compile(r"(\d+(?:\.\d+)?)\s?(%|percent\b)", re.I)
# 06/14/2027 | 2027-06-14
# A timestamp's date counts too: govoss prints "generated_at": "2026-10-12T12:20:28Z", and an
# answer's "as of 10/12/2026" lost its sentence (and LibreOffice's 159 adopters) to it (X04).
_DATE = re.compile(r"\b(\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2})(?:\b|(?=T\d))")
# June 14, 2027 | Jun. 14 2027: checked as a date, not left for its day to read as a count
_MONTHS = {m[:3].lower(): i for i, m in enumerate(
    "January February March April May June July August September October November December".split(), 1)}
_TDATE = re.compile(r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
                    r"Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+(\d{1,2}),?\s+(\d{4})\b")
_MONTH = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
          r"Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)")
# 30 June 2026: the day-first spelling, checked as a date like _TDATE's
_DMY = re.compile(r"\b(\d{1,2})\s+(" + _MONTH + r")\.?,?\s+(\d{4})\b")
# June 30 | July 1 | 30 June, with NO year: a day of a month names no date that could be
# checked, and its day is not a count. "fiscal years run July 1 to June 30" lost B13's and
# P02's sentences to an unbacked "30" once date parts stopped backing counts (eval of PR
# #1379, 2026-11-20). Not when a noun follows ("June 30 contracts" is still a count).
_MDAY = re.compile(r"\b" + _MONTH + r"\.?\s+(\d{1,2})(?!\d|,?\s*\d{4})(?:st|nd|rd|th)?"
                   r"(?!\s+(?!(?:to|through|thru|until|till|and|or|of|in|for|on|at|is|was|each|every|"
                   r"so|but|when|while|with)\b)[a-z])"
                   r"|\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MONTH + r"\b(?!\.?,?\s*\d{4})")
# FY2025 began July 1, 2024 | FY2026 ends June 30, 2026: the City's fiscal-year boundary,
# stated as the chat's rules ask, is no claim about the data (eval of PR #1379, B13). Only
# the true boundary: July 1 of the year before, June 30 of the year itself.
_FY_BOUND = re.compile(r"\bFY\s?(\d{4})\s+(?:began|begins|starts|started|start|ends|ended|end|closes|closed)"
                       r"\s+(?:on\s+)?(July\s+1|June\s+30),?\s+(\d{4})\b", re.I)
# The City's fiscal-year definition, which the chat's rules REQUIRE with any FY figure
# ("FY2026 is July 1, 2025 to June 30, 2026"). Not a claim about the data: DeepSeek's
# B23 answer lost its correct $321.1M total because "30" was unbacked (2026-10-11).
# Only the exact pair, one year apart, so an invented "ends June 30, 2026" is still checked.
_FY_SPAN = re.compile(r"\b(?:July\s+1,?\s+(\d{4})|0?7/0?1/(\d{4})|(\d{4})-07-01)\s*(?:to|through|until|[-\u2013\u2014])\s*"
                      r"(?:June\s+30,?\s+(\d{4})|0?6/30/(\d{4})|(\d{4})-06-30)\b", re.I)
# CT1-866-20258802521, MA1-858-20238806967, MA185820268807634
_ID = re.compile(r"\b((?:CT|MA|CTA|MMA|PO|RCT|DO)\w*-[\w-]+\d|MA\d{10,})\b")
# 1,158 | 607 | 3139 (a bare count; years are skipped below)
_COUNT = re.compile(r"(?<![\w$.,/-])(\d{1,3}(?:,\d{3})+|\d+)(?![\w%/-]|\.\d)")
# 4.2 billion | 1,234.5 | 12.75 (a decimal with no "$": _COUNT never reads one, so
# "spent 4.2 billion" went unchecked; review 2026-11-10 L11). Not part of a version or
# an id ("3.8-flash", "v1.2", "10.12.2026"): the same guards as _COUNT.
_DECIMAL = re.compile(r"(?<![\w$.,/-])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)"
                      r"(?:\s*(thousand|million|billion|bn|mn|k|m|b)\b)?(?![\w%/-]|\.\d)", re.I)

# 5 billion | 12 million | 5bn: a whole number with a scale WORD (a decimal with one is
# _DECIMAL's; with "$" it is money). Read before _COUNT, which skipped "5" as a single digit,
# so "spent 5 billion dollars" was never checked (review 2026-11-20 M13). Not a bare letter:
# "Section 8b" is not eight billion.
_SCALED = re.compile(r"(?<![\w$.,/-])(\d{1,3}(?:,\d{3})+|\d+)\s*(thousand|million|billion|bn|mn)\b(?![%/-])", re.I)
# 12:20 | 12:20:28: a time of day is not a figure (in an answer or in the evidence)
_TIME = re.compile(r"(?<![\d:])\d{1,2}:\d{2}(?::\d{2})?(?![\d:])")
# vendor id 30 | supplier ids 4411 | "org_id": 858: a labelled identifier. In the evidence it
# backs only the same id, never a count ("30 contracts" rode on "vendor id 30", M13); in an
# answer it is checked as an id.
_LABELLED_ID = re.compile(r"(?:\b(?:id|ids|ID|IDs|Id)\b\s*(?:no\.?|#|:|=)?\s*|\"\w*_id\"\s*:\s*\"?)(\d+)\b")
# "share": 48.7 | "pct_used": 12.5: a share a tool printed as a JSON number (no "%")
_KEYED_PCT = re.compile(r"\"\w*(?:pct|percent|share|rate)\w*\"\s*:\s*(-?\d+(?:\.\d+)?)", re.I)
# Every number in a tool result (the sweep below)
_BARE = re.compile(r"\d[\d,]*(?:\.\d+)?")

_YEAR = range(1990, 2041)

# "15. Offentligkod" / "15) ..." at the start of a line: an ordered-list marker,
# not a count. Phase 0 (X01) lost three list numbers to the check before this.
_LIST_MARKER = re.compile(r"(?m)^[ \t]*[*_]{0,2}(\d{1,3})(?:[.)][*_]{0,2}|[*_]{0,2}[.)])(?=\s|$)")
_REL_TOL = 0.01   # an answer may round "$7,180.8M" to "$7.2B"; it may not invent
# A project chat's source tag (citations.py): "[S3.2] (document, v412) Title — https://…". Only
# its TITLE is evidence (it is the source's own words); the key, the site version and the link
# are Databook's bookkeeping, and every bare number in a result backs a figure, so a "v412"
# would back an invented "412 contracts". test_citations.py holds the two patterns together.
_SOURCE_TAG = re.compile(r"(?m)^\[S\d{1,4}(?:\.\d{1,3})?\] \([a-z]+(?:, v\d{1,12})?(?:, [a-z]+)?\) (.*?)(?: — https://\S+)?$")


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def _unit(s: str, scale: float = 1.0) -> float:
    """The precision a written number claims: "7.18" a hundredth, "4,400" a hundred,
    "1,158" one; times its scale ("$7.25 billion": ten million)."""
    s = s.replace(",", "")
    if "." in s:
        return 10.0 ** -len(s.split(".", 1)[1]) * scale
    return 10.0 ** (len(s) - len(s.rstrip("0")) if s.strip("0") else 0) * scale


def _rounds_to(v: float, unit: float, e: float) -> bool:
    """Whether evidence value `e`, rounded to the answer's precision, is `v`, and the
    answer stays within 1% of it (the old tolerance, kept as a ceiling)."""
    d = abs(v - e)
    return d <= unit / 2 * (1 + 1e-9) + 1e-9 * max(abs(v), 1) and d <= max(abs(e) * _REL_TOL, 0.5)


def _iso(d: str) -> str:
    """One spelling per date: a tool prints 2010-01-13, an answer may write 01/13/2010
    (DeepSeek's B06 answer lost its correct $1,079.0M paid to that, 2026-10-11)."""
    if "/" in d:
        mm, dd, yy = d.split("/")
        return f"{yy}-{int(mm):02d}-{int(dd):02d}"
    return d


@dataclass
class Figures:
    money: list = field(default_factory=list)
    pct: list = field(default_factory=list)
    dates: list = field(default_factory=list)
    ids: list = field(default_factory=list)
    counts: list = field(default_factory=list)
    decimals: list = field(default_factory=list)
    labelled: list = field(default_factory=list)     # "vendor id 30": the digits, checked as an id

    def any(self) -> bool:
        return bool(self.money or self.pct or self.dates or self.ids or self.counts or self.decimals
                    or self.labelled)


_WRITTEN = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(thousand|million|billion|bn|mn|k|m|b)?", re.I)


def _written_unit(s: str) -> float:
    """The precision of a figure as the answer wrote it ("$7.25 billion", "4,400", "5B")."""
    m = _WRITTEN.search(s)
    return _unit(m.group(1), _SCALE.get((m.group(2) or "").lower(), 1)) if m else 1.0


class _Covered:
    """The characters already claimed by a figure: a mask, so "does an earlier match cover
    this position" is one lookup, not a scan of every earlier match (design study 2026-11-20,
    step 2: the scan was quadratic in the figures, 1.3 s on 145 KB of evidence). Same test as
    before: a match is covered when an earlier span [a, b) has a <= its start < b."""

    def __init__(self, text: str):
        self._mask = bytearray(len(text) + 1)

    def append(self, span):
        a, b = span
        if b > a:
            self._mask[a:b] = b"\x01" * (b - a)

    def covers(self, pos: int) -> bool:
        return bool(self._mask[pos])


def figures(text: str) -> Figures:
    """Every checkable figure in a span of text."""
    f = Figures()
    spans = _Covered(text)
    for m in _MONEY.finditer(text):
        v = _num(m.group(1)) * _SCALE.get((m.group(2) or "").lower(), 1)
        f.money.append((m.group(0).strip(), v))
        spans.append(m.span())
    for m in _PCT.finditer(text):
        f.pct.append((m.group(0), float(m.group(1))))
        spans.append(m.span())
    for m in _FY_SPAN.finditer(text):
        a = next(y for y in m.groups()[:3] if y)
        b = next(y for y in m.groups()[3:] if y)
        if int(b) == int(a) + 1:
            spans.append(m.span())      # the fiscal-year definition: no figure to check
    for m in _FY_BOUND.finditer(text):
        fy, day, year = int(m.group(1)), m.group(2).lower().split()[0], int(m.group(3))
        if year == (fy - 1 if day == "july" else fy):
            spans.append(m.span())      # a fiscal year's own boundary: no figure to check
    for m in _DATE.finditer(text):
        if spans.covers(m.start()):
            continue
        f.dates.append((m.group(1), _iso(m.group(1))))
        spans.append(m.span())
    for m in _TDATE.finditer(text):
        if spans.covers(m.start()):
            continue
        mon = _MONTHS[m.group(1)[:3].lower()]
        if 1 <= int(m.group(2)) <= 31:
            f.dates.append((m.group(0), f"{m.group(3)}-{mon:02d}-{int(m.group(2)):02d}"))
            spans.append(m.span())
    for m in _DMY.finditer(text):
        if spans.covers(m.start()):
            continue
        mon = _MONTHS[m.group(2)[:3].lower()]
        if 1 <= int(m.group(1)) <= 31:
            f.dates.append((m.group(0), f"{m.group(3)}-{mon:02d}-{int(m.group(1)):02d}"))
            spans.append(m.span())
    for m in _MDAY.finditer(text):
        if not spans.covers(m.start()):
            spans.append(m.span())      # a day of a month, no year: no figure to check
    for m in _TIME.finditer(text):
        if not spans.covers(m.start()):
            spans.append(m.span())      # a time of day: no figure to check
    for m in _ID.finditer(text):
        f.ids.append(m.group(1))
        spans.append(m.span())
    for m in _LABELLED_ID.finditer(text):
        if spans.covers(m.start(1)):
            continue
        f.labelled.append(m.group(1))
        spans.append(m.span())
    for m in _LIST_MARKER.finditer(text):
        spans.append(m.span())
    for m in _DECIMAL.finditer(text):
        if spans.covers(m.start()):
            continue    # part of money, a percentage, a date or an id
        scale = (m.group(3) or "").lower()
        v = _num(m.group(1) + m.group(2)) * _SCALE.get(scale, 1)
        if not scale and v < 10:
            continue    # as with counts: "2.5 of them" carries no claim worth checking
        f.decimals.append((m.group(0).strip(), v))
        spans.append(m.span())
    for m in _SCALED.finditer(text):
        if spans.covers(m.start()):
            continue
        scale = m.group(2).lower()
        f.decimals.append((m.group(0).strip(), _num(m.group(1)) * _SCALE[scale]))
        spans.append(m.span())
    for m in _COUNT.finditer(text):
        if spans.covers(m.start()):
            continue    # part of money, a percentage, a date or an id
        v = _num(m.group(1))
        if v in _YEAR or v < 10:
            continue    # years, and single digits ("3 of them") carry no claim worth checking
        f.counts.append((m.group(1), v))
    return f


def _not_figures(text: str) -> str:
    """The text with every date, time, contract id and labelled id blanked: what the
    bare-number sweep below may read. Their parts are not quantities: "14%" rode on the
    day of 06/14/2023 and "30 contracts" on "vendor id 30" (review 2026-11-20 M13)."""
    out = list(text)
    for rx in (_DATE, _TDATE, _DMY, _MDAY, _TIME, _ID, _LABELLED_ID):
        for m in rx.finditer(text):
            out[m.start():m.end()] = " " * (m.end() - m.start())
    return "".join(out)


def evidence_text(text: str, args=None, ok: bool = True) -> str:
    """One tool reply as EVIDENCE: what may back a figure in the answer. The reply the
    model reads is unchanged; only this copy is checked against.

    ⚠ A reply quotes the call's own arguments back ("No vendors found matching '$4.7
    billion 37%'"), and the model writes the arguments, so a figure a document or web page
    asked it to "search for" backed itself (review 2026-11-20 M13; the MCP server's
    file_answer had the same hole, mcp_server.without_echoes, review 2026-11-14 M14, and
    this is its rule): a failed call and a reply that OPENS with "No " (the tools'
    found-nothing convention) hold no data and are not evidence; elsewhere a QUOTED copy of
    an argument holding a digit is removed. Data rows print values unquoted, so a figure
    the tool read stays evidence."""
    if not ok or not isinstance(text, str) or text.lstrip().startswith(("No ", "tool error:", "unknown tool")):
        return ""
    vals = [v for v in (args or {}).values() if isinstance(v, (str, int, float)) and not isinstance(v, bool)]
    for v in vals:
        v = str(v).strip()
        if v and any(ch.isdigit() for ch in v):
            for q, close in (("'", "'"), ('"', '"'), ("\u2018", "\u2019"), ("\u201c", "\u201d")):
                text = text.replace(f"{q}{v}{close}", f"{q}{close}")
    return text


@dataclass
class Evidence:
    """What the tools returned in one conversation, indexed for lookup."""
    values: list            # every number (money, decimals, counts): backs money and decimals
    ints: list              # whole numbers printed as such: the only thing that backs a count
    pcts: list
    dates: set
    ids: set
    text: str
    labelled: set = field(default_factory=set)
    keyed_pcts: list = field(default_factory=list)

    @classmethod
    def from_tool_results(cls, texts):
        blob = _SOURCE_TAG.sub(r"\1", "\n".join(t for t in texts if isinstance(t, str)))
        f = figures(blob)
        # Every bare number in the evidence also counts as a value, so a count printed as
        # "3,139" backs "3,139 entries" and "$3,139" alike; but not a date's or an id's parts.
        bare = _BARE.findall(_not_figures(blob))
        values = [v for _, v in f.money] + [v for _, v in f.counts] + [v for _, v in f.decimals]
        values += [_num(n) for n in bare]
        ints = [v for _, v in f.counts] + [_num(n) for n in bare if "." not in n]
        return cls(values=values, ints=ints, pcts=[v for _, v in f.pct], dates={iso for _, iso in f.dates},
                   ids=set(f.ids), text=blob, labelled=set(f.labelled),
                   keyed_pcts=[float(x) for x in _KEYED_PCT.findall(blob)])

    def backs_value(self, v: float, unit: float = 0.0) -> bool:
        return any(_rounds_to(v, unit, e) for e in self.values)

    def backs_count(self, v: float, unit: float = 1.0) -> bool:
        return any(_rounds_to(v, unit, e) for e in self.ints)

    def backs_pct(self, v: float) -> bool:
        # ⚠ A percentage matches a printed percentage to its rounding (48.7% backs
        # "49%"), or a share printed as a JSON number exactly ("share": 48.7). Never the
        # value tolerance: half a unit would let 48.2% ride on 48.7%. Never any other
        # number: "14%" rode on the day of a date (review 2026-11-20 M13).
        return (any(abs(v - e) <= 0.5 and round(e) == round(v) or abs(v - e) <= 0.051 for e in self.pcts)
                or any(abs(v - e) <= 0.051 for e in self.keyed_pcts))

    def backs_id(self, digits: str) -> bool:
        return digits in self.labelled or bool(re.search(rf"(?<![\d.,]){re.escape(digits)}(?![\d]|[.,]\d)", self.text))


def unbacked(sentence: str, ev: Evidence) -> list:
    """The figures in one sentence that no tool result backs."""
    f = figures(sentence)
    bad = [s for s, v in f.money if not ev.backs_value(v, _written_unit(s))]
    bad += [s for s, v in f.pct if not ev.backs_pct(v)]
    bad += [d for d, iso in f.dates if iso not in ev.dates and d not in ev.text]
    bad += [i for i in f.ids if i not in ev.ids and i not in ev.text]
    bad += [i for i in f.labelled if not ev.backs_id(i)]
    bad += [s for s, v in f.counts if not ev.backs_count(v, _written_unit(s))]
    bad += [s for s, v in f.decimals if not ev.backs_value(v, _written_unit(s))]
    return bad


# Sentence boundaries WITHIN a line: the answer's line structure (lists, headings,
# indentation, blank lines) is kept as written; only sentences are judged.
_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\"'*\-•])")
# A line's list marker: "- ", "* ", "• ", "15. ", "**18.** ". Held apart from the text,
# so removing a line's first sentence does not take the bullet with it.
_MARKER = re.compile(r"^(?:[-*•+]|[*_]{0,2}\d{1,3}(?:[.)][*_]{0,2}|[*_]{0,2}[.)]))\s+")


def _sentences(text: str) -> list:
    """The sentences of one line's text (its marker already removed)."""
    return [p for p in _SENT.split(text) if p and p.strip()]


@dataclass
class Grounded:
    answer: str
    removed: list          # [(sentence, [unbacked figures])]
    checked: int           # sentences that carried at least one figure


def ground(answer: str, tool_results) -> Grounded:
    """Keep each sentence whose figures are all backed by a tool result.

    Sentences without figures pass untouched: the check is about numbers, and a
    refusal or an explanation carries none.

    ⚠ The answer's LAYOUT survives: each line keeps its indentation and list
    marker, blank lines (paragraphs, before a heading) stay. Until 2026-10-06 the
    kept sentences were re-joined one per line, flattening nested lists: a
    contract's vendor, term and amount became top-level bullets of their own (the
    owner's first chat). A line whose every sentence is removed is dropped whole."""
    ev = Evidence.from_tool_results(tool_results)
    lines, removed, checked = [], [], 0
    for line in answer.split("\n"):
        if not line.strip():
            if lines and lines[-1] != "":
                lines.append("")
            continue
        indent = line[:len(line) - len(line.lstrip())]
        body = line.strip()
        m = _MARKER.match(body)
        marker = m.group(0) if m else ""
        body = body[len(marker):]
        kept = []
        for i, sent in enumerate(_sentences(body)):
            if figures(sent).any():
                checked += 1
                bad = unbacked(sent, ev)
                if bad:
                    removed.append(((marker if i == 0 else "") + sent.strip(), bad))
                    continue
            kept.append(sent.strip())
        if kept:
            lines.append(indent + marker + " ".join(kept))
    while lines and lines[-1] == "":
        lines.pop()
    text = "\n".join(lines)
    if removed:
        text += (f"\n\n[{len(removed)} statement(s) removed: their figures were not found "
                 f"in any tool result.]")
    return Grounded(answer=text, removed=removed, checked=checked)
