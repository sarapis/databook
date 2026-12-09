"""A chat's citations: a project chat's (docs/SITE-SHELL-AND-CHAT-PLAN.md §8 F2, canvas row 12)
and the web's (docs/CHAT-WEB-SEARCH-PLAN.md W1, web_tools.py), in any chat.

Every lookup a project chat makes is a SOURCE, tagged in the text the model reads with a
key: `[S3]` for one lookup, `[S3.2]` for the second section of a document it read. The
model puts the key after each sentence that rests on it; after the grounding check the
engine numbers the keys the answer kept, in the order cited ([^1], [^2] ...), and sends
the numbered sources beside the answer. The page draws the markers, the hover card and
the Sources tab (js/ask.js); the api pins the cited site versions (routers/ask.py).

ONE source of truth: the tag LINE the model reads carries everything a source is, so the
same parser rebuilds the sources of this turn's lookups and of earlier turns' (a follow-up
may cite what an earlier answer read; those lookups ride in the stored history):

    [S3.2] (document, v412) Reviewing a contract up for renewal › The steps — https://databook.nyc/sites/…

⚠ Keys are letters-then-digits on purpose: the grounding check (grounding.py) reads a
bare "[3]" as a count in an answer, never "S3" (a word character precedes it). And it
reads a tag line as its title alone (grounding._SOURCE_TAG), since every bare number in
a lookup backs a figure: neither the tags nor the keys add or remove one.
⚠ The model only ever sees keys; what reaches a reader is rebuilt here from the tags
the lookups carried, checked (kinds from a fixed list; https://databook.nyc/ links only,
except a web page's own https link), so a key the model invented is dropped, never shown.
A web source also carries the SHA-256 of the text the model read (the answer's evidence).
"""
from __future__ import annotations

import hashlib
import re

SITE = "https://databook.nyc/"
MAX_SOURCES = 40               # numbered per answer; api routers/ask.py MAX_SOURCES
PASSAGE_CHARS = 240
TITLE_CHARS = 200
# Project kinds come from the api (site_connector: source()); the other two are tagged here.
KINDS = frozenset({"site", "document", "questions", "question", "city", "catalogue", "web"})
MARKS = frozenset({"volunteer"})

_KEY = r"S\d{1,4}(?:\.\d{1,3})?"
_TAG = re.compile(r"^\[(" + _KEY + r")\] \(([a-z]+)(?:, v(\d{1,12}))?(?:, ([a-z]+))?\) (.+?)(?: — (https://\S+))?$", re.M)
# One or more keys in one bracket: [S3], [S3, S4.1], [S3; S4], [S3 and S4], and a RANGE of one
# document's sections, [S2.2–S2.3] or [S2.2 to S2.4] (DeepSeek wrote one on prod, 2026-10-22).
_SEP = r"\s*(?:[,;\u2013\u2014-]|\band\b|\bto\b)\s*"
_CITE = re.compile(r"\s?\[(" + _KEY + r"(?:" + _SEP + _KEY + r")*)\]")
_PART = re.compile(r"(" + _SEP + r")?(" + _KEY + r")")
_RANGE = re.compile(r"[\u2013\u2014-]|\bto\b")
# A bracket still naming a key once the keys are numbered (a form _CITE does not know): its
# keys reach no reader, so the bracket is dropped whole rather than shown raw.
_LEFTOVER = re.compile(r"\s?\[[^\[\]\n]{0,80}?\bS\d{1,4}(?:\.\d{1,3})?\b[^\[\]\n]{0,80}\]")


def _keys(cited: str) -> list:
    """The keys a bracket names, a range of one document's sections spelled out."""
    out = []
    for m in _PART.finditer(cited):
        sep, key = m.group(1) or "", m.group(2)
        a, b = (out[-1].split(".") if out else [""]), key.split(".")
        if out and _RANGE.search(sep) and len(a) == len(b) == 2 and a[0] == b[0] and int(a[1]) < int(b[1]):
            out += [f"{a[0]}.{i}" for i in range(int(a[1]) + 1, min(int(b[1]), int(a[1]) + 20) + 1)]
        else:
            out.append(key)
    return out


def _link_ok(kind: str, link) -> bool:
    """A link a reader may be sent to: Databook's own, or a web source's own https page."""
    if not isinstance(link, str) or len(link) > 2000 or any(c.isspace() for c in link):
        return False
    return link.startswith(SITE) or (kind == "web" and link.startswith("https://"))


_PAGE_URL = re.compile(r"https://databook\.nyc/[^\s<>()\[\]\"'`*]*")
# Index pages a lookup ends on ("Every exam: …/jobs-exams"): the page when the result names
# several specific ones, never over the one specific page a single-item result names.
INDEX_PAGES = frozenset({SITE + "jobs-exams", SITE + "titles", SITE + "jobs"})


def page_link(text: str):
    """The Databook page a lookup's text came from, for its source line: the one page it
    names; of several, the one specific page, else an index page it names; else None
    (a list of several titles is no one page, and a wrong link is worse than none)."""
    urls = []
    for m in _PAGE_URL.finditer(text or ""):
        u = m.group(0).rstrip(".,;:!?")
        # A pattern a tool prints as a hint ("…/t/{code}/provisionals") is no page (prod, 2026-10-29).
        if "{" in u or "}" in u:
            continue
        if u not in urls:
            urls.append(u)
    if len(urls) <= 1:
        return urls[0] if urls else None
    specific = [u for u in urls if u not in INDEX_PAGES]
    if len(specific) == 1:
        return specific[0]
    return next((u for u in urls if u in INDEX_PAGES), None)


def tag(key: str, source: dict) -> str:
    """The tag line for one source (no newline)."""
    extra = "".join([f", v{int(source['version'])}" if isinstance(source.get("version"), int) else "",
                     f", {source['mark']}" if source.get("mark") in MARKS else ""])
    title = " ".join(str(source.get("title") or "").split())[:TITLE_CHARS] or "untitled"
    link = source.get("link")
    tail = f" — {link}" if _link_ok(source["kind"], link) else ""
    return f"[{key}] ({source['kind']}{extra}) {title}{tail}"


def defuse(text: str) -> str:
    """A line in a source's own text that would read as a tag (a document can say
    anything) is indented, so only the lines this module writes are tags."""
    return re.sub(r"(?m)^(?=\[" + _KEY + r"\] \()", " ", text)


def tagged(key: str, source: dict, text: str) -> str:
    return tag(key, source) + "\n" + defuse(text)


class Keys:
    """Hands out S-numbers for one turn, after every number its conversation already used."""

    def __init__(self, prior_results=()):
        used = [int(m.group(1)) for r in prior_results if isinstance(r, str)
                for m in re.finditer(r"(?m)^\[S(\d{1,4})(?:\.\d{1,3})?\] \(", r)]
        self.n = max(used, default=0)

    def next(self) -> str:
        self.n += 1
        return f"S{self.n}"


def passage(body: str) -> str:
    """A short passage for the hover card: the first prose of the source's own text,
    without headings, question blocks, link lines or markdown marks."""
    out, in_block = [], False
    for line in (body or "").splitlines():
        s = line.strip()
        if s.startswith(":::"):
            in_block = s != ":::"          # `:::question{…}` opens a block, a bare `:::` closes it
            continue
        if in_block or not s or s.startswith(("#", "Source: ", "Link: ", "---", "|", "```")):
            continue
        out.append(re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s))
        if sum(len(x) for x in out) >= PASSAGE_CHARS:
            break
    text = re.sub(r"[*_`>]", "", " ".join(out)).strip()
    text = re.sub(r"^[-+]\s+", "", text)
    return text if len(text) <= PASSAGE_CHARS else text[:PASSAGE_CHARS - 1].rsplit(" ", 1)[0] + "…"


def sources_in(results) -> dict:
    """{key: source} for every tag in these lookup results, each source checked."""
    out = {}
    for r in results or []:
        if not isinstance(r, str):
            continue
        tags = list(_TAG.finditer(r))
        for i, m in enumerate(tags):
            key, kind, version, mark, title, link = m.groups()
            if kind not in KINDS:
                continue
            body = r[m.end():tags[i + 1].start() if i + 1 < len(tags) else len(r)]
            out[key] = {"kind": kind, "title": title[:TITLE_CHARS],
                        "link": link if _link_ok(kind, link) else None,
                        "version": int(version) if version else None,
                        "mark": mark if mark in MARKS else None,
                        "passage": passage(body)}
            if kind == "web":
                out[key]["sha256"] = hashlib.sha256(body.strip("\n").encode()).hexdigest()
    return out


def number(text: str, known: dict, start: int = 0) -> tuple[str, list]:
    """The answer with its keys numbered in the order first cited ([^1] ...), and the
    numbered sources. A key no lookup tagged is dropped from the text. `start` numbers
    after marks the text already has (a saved document's own [^1]…[^start])."""
    order: dict = {}

    def sub(m):
        nums = []
        for key in _keys(m.group(1)):
            if key not in known:
                continue
            if key not in order:
                if len(order) >= MAX_SOURCES:
                    continue
                order[key] = start + len(order) + 1
            if order[key] not in nums:
                nums.append(order[key])
        return "".join(f"[^{n}]" for n in nums)

    out = _LEFTOVER.sub("", _CITE.sub(sub, text or ""))
    return out, [{"n": n, "key": k, **known[k]} for k, n in order.items()]


def strip(text: str) -> str:
    """A sentence with its keys taken out (the removed-sentences list shows no keys)."""
    return _LEFTOVER.sub("", _CITE.sub("", text or ""))
