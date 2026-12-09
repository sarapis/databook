"""City newsrooms in a project's news feed (docs/PROJECT-NEWS-PLAN.md, Stage 2; owner, 2026-12-06).

- **Sources** are City newsrooms, each checked live before it is added (api/seed/feed_sources.json): the Mayor's
  Office, DCAS, the Law Department, EEPC, the Council and the Comptroller. Each has a `reader` here that turns the
  newsroom's own bytes into items: headline, date, link, and the publisher's OWN summary where it gives one. Nothing
  is rewritten, summarized or judged by a model.
- **The fetcher** (build_city_news.py, a batch job) reads one page per source per run, hashes and archives every
  response (modules/pagelog: one `pages` provenance record per run) and upserts `feed_item`. `feed_source` keeps
  each source's last outcome, so a newsroom that moves shows as failing, never as quiet.
- **A project links sources** in its config, `project.feed.sources` (beside its subjects, set with site_edits.py):
    {"source": "dcas"}                         ASSIGNED: the project trusts it; every item publishes.
    {"source": "mayor", "words": ["DCAS"]}     BROAD: an item publishes only if its headline or summary has one of
                                               the link's words, or one of the project's subject ENTITIES (an org
                                               subject's label, a Council topic's words), as a whole word.
  A link may say "status": "off" to pause it. A link naming no known source is left out and named to managers.
- **One item shape**: each published item is drawn as `fl.feed_item` (the /my Feed's), event `city_news`, provenance
  `city` (City-published: no mark, it links its source), plus `summary` and `publisher`.
- **The digest**: the daily detector run writes a `city_news` event per published item for each PUBLIC project
  (scope `project:<slug>`), which the `project` follow hears under `project_data`. A private project's page reads
  `feed_item` at request time, behind the site's gate; nothing of it is written to the follow store.

Pure except the readers' input bytes: rows in, items out.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urljoin, urlsplit
from defusedxml import ElementTree            # entity expansion refused (review of #1647): a feed is untrusted

try:
    import datetext
    import displaycase
    import follows as fl
    import orgname
except ImportError:                                     # pragma: no cover - the api imports modules as a package
    from modules import datetext
    from modules import displaycase
    from modules import follows as fl
    from modules import orgname

UA = "DatabookNYC-news/1.0 (+https://databook.nyc/sites/ops/help-contact)"
PAUSE_S = 3.0                # one request at a time, spaced; one page per source per run
SUMMARY_CHARS = 320
DAYS = 90                    # the news page reads this far back (by when Databook first saw an item)
DIGEST_DAYS = 7              # the detector writes an event only for an item first seen (and published) this recently
MAX_LINKS = 20
EVERY_HOURS = 12             # how often a source is read unless it says otherwise (feed_sources.json `every_hours`)
EVENT = "city_news"
SOURCES_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "seed", "feed_sources.json")


def load_sources(path: str | None = None) -> dict:
    """{id: source} from the seed file, in its order."""
    with open(path or SOURCES_PATH, encoding="utf-8") as fh:
        return {s["id"]: s for s in json.load(fh)["sources"]}


# ── text ────────────────────────────────────────────────────────────────────────────────────────────────

_TAGS = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")
_OPEN_TAG = re.compile(r"<[a-zA-Z/][^>]*$")


def text(s) -> str:
    """Plain text from a publisher's HTML: tags dropped, entities decoded (twice: some feeds double-escape), spaced."""
    s = html.unescape(html.unescape(_TAGS.sub(" ", str(s or ""))))
    s = _OPEN_TAG.sub(" ", _TAGS.sub(" ", s))           # an escaped tag the publisher's own cut left open
    return _SPACE.sub(" ", s).strip()


def summary(s) -> str | None:
    """The publisher's own summary, cut at a word to SUMMARY_CHARS. Never rewritten."""
    t = text(s)
    if not t:
        return None
    if len(t) <= SUMMARY_CHARS:
        return t
    cut = t[:SUMMARY_CHARS].rsplit(" ", 1)[0].rstrip(",;:—-")
    return cut + "…"


def _date(s: str, *formats) -> str | None:
    s = (s or "").strip()
    for f in formats:
        try:
            return dt.datetime.strptime(s, f).date().isoformat()
        except ValueError:
            continue
    return None


def safe_url(url) -> str | None:
    """The URL if it is an absolute http(s) address, else None (review of #1647, 2026-12-07: a feed's
    `javascript:`, `data:` or `vbscript:` link would otherwise reach an href on databook.nyc, in /my and in email)."""
    u = str(url or "").strip()
    try:
        parts = urlsplit(u)
    except ValueError:
        return None
    return u if parts.scheme.lower() in ("http", "https") and parts.netloc else None


def link(base: str, href) -> str:
    """An absolute, safely quoted link from a newsroom's href (EEPC's PDFs have spaces and escaped ampersands).
    Only an http(s) address survives; any other scheme is "" and its item is dropped."""
    href = html.unescape(str(href or "")).strip()
    return safe_url(quote(urljoin(base, href), safe=":/?&=%#~+!$,;'@()*[]")) or "" if href else ""


def _item(url, title, published_on, summ=None) -> dict | None:
    t = text(title)
    if not safe_url(url) or not t:
        return None
    return {"url": str(url).strip(), "title": t[:500], "published_on": published_on, "summary": summary(summ)}


# ── readers: a newsroom's bytes → items ─────────────────────────────────────────────────────────────────

def read_nycgov_articles(body: bytes, base: str) -> list:
    """nyc.gov's article search (the Mayor's newsroom fills its list from it): results[] of link, title,
    articleDate ("December 04, 2026"), articleDesc (empty today)."""
    d = json.loads(body)
    out = []
    for r in d.get("results") or []:
        out.append(_item(link(base, r.get("link")), r.get("title"),
                         _date(r.get("articleDate"), "%B %d, %Y"), r.get("articleDesc")))
    return [i for i in out if i]


_LSCS_JSON = re.compile(r"-->\s*(\{.*\})\s*<!--", re.S)


def read_nycgov_agency_news(body: bytes, base: str) -> list:
    """nyc.gov's agency-site news service: JSON inside an XML comment pair, results.assets[] whose metadata holds
    Title, Description (the release's own summary, HTML), Date (MM/DD/YYYY) and URL. Raises on an error page (the
    service answers 200 with a hidden stack trace)."""
    t = body.decode("utf-8", "replace")
    m = _LSCS_JSON.search(t)
    if not m:
        raise ValueError("the news service answered no JSON (an error page, or it has moved)")
    d = json.loads(m.group(1))
    out = []
    for a in (d.get("results") or {}).get("assets") or []:
        md = a.get("metadata") or {}
        out.append(_item(link(base, md.get("TeamSite/Metadata/URL")), md.get("TeamSite/Metadata/Title"),
                         _date(md.get("TeamSite/Metadata/Date"), "%m/%d/%Y"), md.get("TeamSite/Metadata/Description")))
    return [i for i in out if i]


def read_rss(body: bytes, base: str) -> list:
    """RSS 2.0: item title, link, pubDate, description (the publisher's own excerpt)."""
    root = ElementTree.fromstring(body)
    out = []
    for it in root.iter("item"):
        when = None
        try:
            when = parsedate_to_datetime(it.findtext("pubDate") or "").date().isoformat()
        except (TypeError, ValueError):
            pass
        out.append(_item(link(base, it.findtext("link")), it.findtext("title"), when,
                         it.findtext("description")))
    return [i for i in out if i]


_CARD = re.compile(r'<article class="news-card">(.*?)</article>', re.S)


def read_eepc_news(body: bytes, base: str) -> list:
    """EEPC's News & Updates page: cards of category, date ("November 9, 2026"), headline, summary, and a
    "View …" link to the City's own copy (preferred over the headline's link, which may be an outside paper)."""
    t = body.decode("utf-8", "replace")
    out = []
    for card in _CARD.findall(t):
        date = re.search(r'class="news-date">([^<]+)<', card)
        head = re.search(r"<h2[^>]*>(.*?)</h2>", card, re.S)
        para = re.search(r"<p>(.*?)</p>", card, re.S)
        own = re.search(r'<a href="([^"]+)"[^>]*class="read-more"', card)
        first = re.search(r'<a href="([^"]+)"', card)
        href = (own or first).group(1) if (own or first) else None
        out.append(_item(link(base, href), head.group(1) if head else None,
                         _date(text(date.group(1)) if date else "", "%B %d, %Y"), para.group(1) if para else None))
    return [i for i in out if i]


def _when(start: str) -> str:
    """'2026-12-08 19:00:00' → 'December 8, 2026, 7:00 pm' through the site's one date format (modules/datetext); an
    all-day event (00:00:00) shows its date alone. The board's own local time, as it published it."""
    return datetext.date(start[:10]) if start[11:19] in ("", "00:00:00") else datetext.date_time(start[:19])


EVENTS_AHEAD_DAYS = 31


def _today() -> dt.date:
    return dt.date.today()


def read_wp_events(body: bytes, base: str) -> list:
    """A WordPress events calendar's public JSON (The Events Calendar, `wp-json/tribe/events/v1/events/`), which the
    City-hosted community board sites (cb<borough>.cityofnewyork.us/cbN/) post their meetings to: events[] of title,
    start_date, url, description. One item per event in the next EVENTS_AHEAD_DAYS, titled with the board's own words
    and the date, dated by the event: a meeting arrives about a month ahead, never a year of a monthly series at once.
    Some boards list neighbourhood events too, so the title adds no "meeting" of its own. A recurring event lists
    each date once (deduped by its link, which carries the date)."""
    d = json.loads(body)
    today = _today()
    last = (today + dt.timedelta(days=EVENTS_AHEAD_DAYS)).isoformat()
    out = []
    for e in d.get("events") or []:
        start = str(e.get("start_date") or "")
        if len(start) < 10 or not (today.isoformat() <= start[:10] <= last):
            continue
        out.append(_item(link(base, e.get("url")), f"{text(e.get('title'))}, {_when(start)}", start[:10], e.get("description")))
    return [i for i in out if i]


_MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"
_FULL_DATE = re.compile(rf"\b({_MONTHS})[\s_-]+(\d{{1,2}})(?:st|nd|rd|th)?,?[\s_-]+(20\d\d)\b", re.I)
_MONTH_YEAR = re.compile(rf"\b({_MONTHS})[\s_-]+(20\d\d)\b", re.I)
_DOC = re.compile(r'<a\b[^>]*href="([^"]+\.(?:pdf|docx?|xlsx?|pptx?))"[^>]*>(.*?)</a>', re.I | re.S)
_GENERIC = re.compile(r"^(click here|here|download|view|read more|more|pdf|link)\b", re.I)


_NUM_DATE = re.compile(r"(?<![\d.])(\d{1,2})[\s/_.-](\d{1,2})[\s/_.-](20\d\d|\d\d)(?![\d])")


def _doc_date(*texts) -> str | None:
    """A document's date from its link text or file name: 'November 5, 2026', 'November-5-2026', '10-28-26' or
    '11/12/2026', else 'October 2026' (its first day). An exact day anywhere wins over a month alone (a link reading
    'October 2028' on a file named ...-10-28-26.pdf is October 28, 2026). None when nothing names one."""
    for t in texts:
        m = _FULL_DATE.search(t)
        if m:
            return _date(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%B %d %Y")
    for t in texts:
        for m in _NUM_DATE.finditer(t):
            y = m.group(3) if len(m.group(3)) == 4 else "20" + m.group(3)
            d = _date(f"{m.group(1)} {m.group(2)} {y}", "%m %d %Y")
            if d:
                return d
    for t in texts:
        m = _MONTH_YEAR.search(t)
        if m:
            return _date(f"{m.group(1)} 1 {m.group(2)}", "%B %d %Y")
    return None


NYC_HOSTS = {"www.nyc.gov", "nyc.gov", "www1.nyc.gov"}


def read_page_documents(body: bytes, base: str) -> list:
    """A City page that posts documents (a community board's agendas, minutes, notices and calendars on nyc.gov):
    one item per document the site itself hosts (/assets/<site>/, never another agency's or company's file) whose
    link text or file name carries a date. An undated document is left out, so a page's archive never reads as new.
    The title is the link's text, or the file's name when the text says only "click here" or only a date; a title that
    is still only a date leads with the page's name ("Calendar, December 2026"). A document dated more than
    EVENTS_AHEAD_DAYS ahead (a flyer for a spring event) waits until its date comes within reach."""
    t = body.decode("utf-8", "replace")
    m = re.search(r"/site/([a-z0-9-]+)/", base)
    own = f"/assets/{m.group(1)}/" if m else None
    page = re.sub(r"[-_]+", " ", base.rsplit("/", 1)[-1].rsplit(".", 1)[0]).strip().capitalize() or "Document"
    last = (_today() + dt.timedelta(days=EVENTS_AHEAD_DAYS)).isoformat()
    out = []
    home = urlsplit(base).netloc.lower()
    for href, label in _DOC.findall(t):
        url = link(base, href)
        if not url:
            continue                                       # not an http(s) link (review of #1647/#1648)
        at = urlsplit(url)
        # The site's own files only: on nyc.gov, under the site's /assets/<site>/ path; on any other host (a board's
        # WordPress site), that same host. Never another host's file, which a compromised page could point anywhere.
        if (own and (at.netloc.lower() not in NYC_HOSTS or not at.path.startswith(own))) or (not own and at.netloc.lower() != home):
            continue
        name = re.sub(r"[_-]+", " ", url.rsplit("/", 1)[-1].rsplit(".", 1)[0])
        words = text(label)
        rest = _MONTH_YEAR.sub("", _FULL_DATE.sub("", words))
        bare = not re.search(r"[a-z]{3}", rest, re.I)          # the link says only a date: the file's name says what
        title = name if (not words or bare or _GENERIC.match(words)) else words
        if not re.search(r"[a-z]{3}", _MONTH_YEAR.sub("", _FULL_DATE.sub("", title)), re.I):
            title = f"{page}, {title}"                     # "December 2026" alone: say it is the calendar, the agenda
        when = _doc_date(words, name)
        if when and when <= last:                          # dated more than a month ahead: not news yet
            out.append(_item(url, title, when))
    return [i for i in out if i]


_BLOCK_END = re.compile(r"</p>|</li>|</tr>|</h[1-6]>|<h[1-6]\b|<hr\b", re.I)
_ANCHOR = re.compile(r'<a\b[^>]*href="([^"#][^"]*)"[^>]*>(.*?)</a>', re.I | re.S)
_PATH_DATE = re.compile(r"/(20\d\d)/(\d\d)/(\d\d)/")
_STRONG = re.compile(r"<(?:strong|b)\b[^>]*>(.*?)</(?:strong|b)>", re.I | re.S)
_NOT_AN_ITEM = re.compile(r"^(mailto:|tel:|javascript:)|facebook\.com|twitter\.com|x\.com/|instagram\.com|youtube\.com|"
                          r"linkedin\.com|substack\.com|threads\.net|bsky\.app", re.I)
_LINK_WORDS = re.compile(r"^(click here|here|download|view|pdf|link|more|learn more|read more|read (the )?(full )?"
                         r"(press release|release|story|announcement|report|article|piece|op-ed|interview|statement)|"
                         r"full (story|release)|press release)\b", re.I)
_CLOCK = re.compile(r"^\d{1,2}:\d\d\s*[ap]\.?m\.?\s*", re.I)
_FILE_EXT = re.compile(r"\.(pdf|docx?|xlsx?|pptx?)$", re.I)


def _undated(words: str) -> str:
    words = _FILE_EXT.sub("", _CLOCK.sub("", text(words)).strip()).replace("_", " ")
    return text(_NUM_DATE.sub(" ", _FULL_DATE.sub(" ", words))).strip(" -–—|:·,.")


def _headline(words: str) -> bool:
    """Words that can stand as a release's title: two words of three letters or more, not starting mid-sentence (a
    link on "rally" inside a paragraph of prose is not a headline)."""
    return len(re.findall(r"[A-Za-z]{3,}", words)) >= 2 and not re.match(r"[a-z]", words)


_STREAMED = re.compile(r'<div hidden id="S:\d+">', re.I)


def read_dated_list(body: bytes, base: str) -> list:
    """An agency's press or news page that lists releases as dated entries (DOT's Press Releases, Aging's, Finance's
    News and Press, Cultural Affairs' News): one item per entry with a date and a link. The page's main content is cut
    into blocks (a paragraph, list item, table row or heading); a block with a date and a link is an entry. A date in a
    block of its own (a heading, as on DOT's page) dates the linked blocks under it until the next date or the next
    block of plain words. A link on a word or two inside a sentence of prose is not an entry, nor is a block whose
    words are only numbers (a pager). A link whose address carries its date (/2026/08/07/, as on the Schools' announcements)
    is dated by it. The title is the link's words, or, when they are only a date or "Read more", the block's bold
    words, else its other words. Links to social sites are never entries. An entry dated more than EVENTS_AHEAD_DAYS
    ahead (an event announced early) waits until its date comes within reach."""
    t = body.decode("utf-8", "replace")
    t = re.sub(r"<(script|style|noscript)\b.*?</\1>", " ", t, flags=re.I | re.S)
    # A streamed Next.js page (the Public Advocate's) sends its list after the footer, in hidden <div id="S:0">
    # segments that the browser moves into place: read those as part of the main content.
    streamed = _STREAMED.search(t)
    tail = t[streamed.start():] if streamed else ""
    t = t[:streamed.start()] if streamed else t
    start = re.search(r'<main\b|id="main-content"|class="[^"]*\bmain-content\b|class="header-title"', t, re.I)
    t = t[start.start():] if start else t
    end = re.search(r"<footer\b", t, re.I)
    t = (t[:end.start()] if end else t) + tail
    last = (_today() + dt.timedelta(days=EVENTS_AHEAD_DAYS)).isoformat()
    out, pending = [], None
    # A card that is one link around its date and its title (the Public Advocate's press grid): the split below would
    # cut the link at its first </p> and lose it, so each such card is read whole first, then taken out.
    for m in list(_ANCHOR.finditer(t)):
        inner, href = m.group(2), m.group(1)
        if _NOT_AN_ITEM.search(href) or not re.search(r"</p>|</div>|</h[1-6]>", inner, re.I):
            continue
        words = text(inner)
        when = _doc_date(words) if (_FULL_DATE.search(words) or _NUM_DATE.search(words)) else None
        parts = [_undated(text(p)) for p in re.split(r"</p>|</div>|</h[1-6]>|<br\s*/?>", inner, flags=re.I)]
        title = max((p for p in parts if _headline(p) and not _LINK_WORDS.match(p)), key=len, default="")
        if when and title and when <= last:
            out.append(_item(link(base, href), title[:300], when))
            t = t.replace(m.group(0), " ", 1)
    for block in _BLOCK_END.split(t):
        words = text(block)
        if not words:
            continue
        when = _doc_date(words) if (_FULL_DATE.search(words) or _NUM_DATE.search(words)) else None
        anchors = [(link(base, h), text(w)) for h, w in _ANCHOR.findall(block) if not _NOT_AN_ITEM.search(h)]
        if when and not anchors:
            pending = when                                   # a date heading: it dates the entries under it
            continue
        if not anchors:
            pending = None                                   # plain words: the dated list has ended
            continue
        url, label = anchors[0]
        dated_path = _PATH_DATE.search(url)                  # Schools: /contentdetails/2026/08/07/<slug>
        when = when or (_date("-".join(dated_path.groups()), "%Y-%m-%d") if dated_path else None) or pending
        if not when:
            continue
        title = _undated(label)
        if not _headline(title) or _LINK_WORDS.match(title):
            strong = _undated(" ".join(text(s) for s in _STRONG.findall(block)))
            bare = not re.search(r"[a-z]{3}", title, re.I) or _LINK_WORDS.match(title)
            title = strong if _headline(strong) else (_undated(words.replace(label, " ")) if bare else "")
        if _headline(title) and when <= last:
            out.append(_item(url, title[:300], when))
    return [i for i in out if i]


def read_json_list(body: bytes, base: str) -> list:
    """A newsroom page that fills its list by script from a plain JSON file of releases (City Planning's
    press-releases.json): a list of {title, date ("October 29 2026" or "October 22, 2026"), link}. A relative link is
    resolved against the source's `links_under` (Planning's pages live under /content/planning/pages/, not beside the
    file). An entry with no title, link or readable date ("Novmeber 15, 2024") is left out, never guessed."""
    out = []
    for e in json.loads(body):
        if not isinstance(e, dict):
            continue
        when = _date(text(str(e.get("date") or "").replace(",", " ")), "%B %d %Y", "%b %d %Y")
        if when:
            out.append(_item(link(base, e.get("link")), e.get("title"), when))
    return [i for i in out if i]


READERS = {"nycgov-articles": read_nycgov_articles, "nycgov-agency-news": read_nycgov_agency_news,
           "rss": read_rss, "eepc-news": read_eepc_news, "wp-events": read_wp_events,
           "page-documents": read_page_documents, "dated-list": read_dated_list, "json-list": read_json_list}


def read(source: dict, body: bytes) -> list:
    """A source's items from its bytes, deduped by link, in the newsroom's order. Raises when it cannot parse. Links
    resolve against the source's `links_under` when it names one, else its own address."""
    items, seen = [], set()
    for i in READERS[source["reader"]](body, source.get("links_under") or source["url"]):
        if i["url"] not in seen:
            seen.add(i["url"])
            items.append(i)
    return items


# ── a project's links ───────────────────────────────────────────────────────────────────────────────────

def links_of(manifest: dict, sources: dict) -> tuple[list, list]:
    """The project's newsroom links from its live manifest (`project.feed.sources`): (links, problems). Each link:
    {source, words, assigned}. A link that names no known source, or is paused, is left out (problems names it)."""
    feed = ((manifest or {}).get("project") or {}).get("feed") or {}
    raw = feed.get("sources") if isinstance(feed, dict) else None
    out, problems, seen = [], [], set()
    for i, l in enumerate(raw if isinstance(raw, list) else []):
        if i >= MAX_LINKS:
            problems.append(f"only the first {MAX_LINKS} news sources are read")
            break
        if not isinstance(l, dict) or not isinstance(l.get("source"), str):
            problems.append(f"news source {i + 1} names no source")
            continue
        sid = l["source"]
        if sid not in sources:
            problems.append(f"news source {i + 1}: Databook does not read “{sid}”")
            continue
        if sid in seen:
            problems.append(f"news source {i + 1}: “{sid}” is linked twice")
            continue
        seen.add(sid)
        if l.get("status", "on") == "off":
            continue
        words = l.get("words")
        if words is not None and not (isinstance(words, list) and all(isinstance(w, str) and w.strip() for w in words) and words):
            problems.append(f"news source {i + 1} ({sid}): words must be a list of words")
            continue
        out.append({"source": sid, "words": [w.strip() for w in words] if words else [], "assigned": not words})
    return out, problems


def entities(subjects: list) -> list:
    """The project's subject ENTITIES a broad source is matched on: each org subject's label and each Council topic's
    words (modules/projectfeed subjects). No model, no guessing: the names the project already wrote down."""
    out = []
    for s in subjects or []:
        if s.get("kind") == "org" and s.get("label"):
            out.append(s["label"])
        elif s.get("kind") == "council_topic" and (s.get("params") or {}).get("q"):
            out.append(s["params"]["q"])
    return out


def _pattern(words: list):
    ws = sorted({w.strip() for w in words if w and w.strip()}, key=len, reverse=True)
    if not ws:
        return None
    return re.compile(r"(?<![\w])(?:" + "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in ws) + r")(?![\w])", re.I)


def matcher(link: dict, subjects: list, source: dict | None = None):
    """A function item → bool for one link: always True for an assigned source; for a broad one, a whole-word,
    case-blind match of the link's words or the project's entities in the headline or summary. A newsroom's OWN
    names (its name, its `also` names, an org subject that IS it) never count for its own items: DCAS naming DCAS
    says nothing about whether a release is the project's business."""
    if link["assigned"]:
        return lambda item: True
    source = source or {}
    own = {n.casefold() for n in [source.get("name") or ""] + list(source.get("also") or []) if n}
    own |= {s["label"].casefold() for s in subjects or [] if s.get("kind") == "org" and s.get("label")
            and source.get("org_id") and s.get("target") == source.get("org_id")}
    pat = _pattern([w for w in link["words"] + entities(subjects) if w.casefold() not in own])
    if pat is None:
        return lambda item: False
    return lambda item: bool(pat.search(f"{item.get('title') or ''} \n {item.get('summary') or ''}"))


def published(links: list, subjects: list, rows: list, sources: dict | None = None) -> list:
    """The feed_item rows a project's links publish, each with the link that published it: [(row, link)]."""
    tests = {l["source"]: (l, matcher(l, subjects, (sources or {}).get(l["source"]))) for l in links}
    out, seen = [], set()
    for r in rows:
        hit = tests.get(r["source"])
        if not safe_url(r.get("url")):
            continue                                        # a stored row from before safe_url: never an href
        if hit and hit[1](r) and r["url"] not in seen:      # one release read from two sources is one item
            seen.add(r["url"])
            out.append((r, hit[0]))
    return out


def _sentence(publisher: str, title: str) -> str:
    title = title.rstrip()
    return f"{publisher}: {title}" + ("" if title[-1:] in ".!?”\"" else ".")


def seen_at(row: dict) -> dt.datetime:
    """When the feed places an item: when Databook first saw it, but never later than the day after its publisher's
    date. A newsroom's back catalogue, read on a source's first run, keeps its own place instead of jumping above
    this week's news."""
    seen = row["first_seen"]
    if not row.get("published_on"):
        return seen
    cap = dt.datetime.combine(dt.date.fromisoformat(str(row["published_on"])[:10]) + dt.timedelta(days=1),
                              dt.time(12), tzinfo=dt.timezone.utc)
    return min(seen, cap)


def as_item(row: dict, sources: dict) -> dict:
    """One published row as the feeds' one item shape (fl.feed_item), plus the publisher's summary and name."""
    src = sources.get(row["source"]) or {"name": row["source"]}
    e = {"id": f"news-{row['id']}", "event": EVENT, "sentence": _sentence(src["name"], row["title"]),
         "record_url": None, "source_url": row["url"], "occurred_on": row.get("published_on"),
         "created_at": seen_at(row), "facts": {}}
    u = fl.feed_item(e, EVENT, src["name"])
    u.update({"summary": row.get("summary"), "publisher": src["name"], "publisher_home": src.get("home")})
    return u


def items(links: list, subjects: list, rows: list, sources: dict) -> list:
    """The project's City news, newest first by when Databook first saw each item."""
    out = [as_item(r, sources) for r, _ in published(links, subjects, rows, sources)]
    out.sort(key=lambda u: (u["created_at"], u["occurred_on"] or "", u["id"]), reverse=True)
    return out


# A project's newsroom baseline (review of #1646/#1647, 2026-12-07) lives in follow_state, kind STATE_KIND: on its
# first pass the detector records `now` and writes no event, so no follower is mailed a week of releases at once.
STATE_KIND = "project_city_news"


def events(project: str, links: list, subjects: list, rows: list, sources: dict, since=None) -> list:
    """For the digest: one `city_news` event per item a PUBLIC project publishes (build_follow_events.project_feed
    writes them; dedupe per project and item, so a re-run writes nothing twice). Only items first seen after the
    project's baseline `since`; None writes nothing (the caller records the baseline first). The page reads untagged."""
    out = []
    if since is None:
        return out
    for r, _ in published(links, subjects, rows, sources):
        if r.get("first_seen") is None or r["first_seen"] <= since:
            continue
        src = sources.get(r["source"]) or {"name": r["source"]}
        out.append({"event": EVENT, "scope": [f"project:{project}"],
                    "facts": {"source": r["source"], "feed_item": r["id"], "publisher": src["name"]},
                    "sentence": _sentence(src["name"], r["title"]), "record_url": None, "source_url": r["url"],
                    "occurred_on": r.get("published_on"), "dedupe": f"{EVENT}|{project}|{r['id']}"})
    return out


ORG_EVENT = "org_news"


def org_events(rows: list, sources: dict) -> list:
    """For an org follow ("Its news, notices and meetings", option org_news): one `org_news` event per newsroom item,
    scoped to the organization whose newsroom published it (the source's `org_id`). One release read from two of
    an agency's sources (DCAS's whole newsroom and its Exams category) is one event: dedupe on the link."""
    import hashlib
    out, seen = [], set()
    for r in rows:
        src = sources.get(r["source"]) or {}
        org = str(src.get("org_id") or "")
        if not org.isdigit() or not safe_url(r.get("url")):
            continue                                        # a script link never becomes an event's href (#1647 review)
        key = f"{ORG_EVENT}|{org}|{hashlib.sha256(r['url'].encode()).hexdigest()[:16]}"
        if key in seen:
            continue
        seen.add(key)
        out.append({"event": ORG_EVENT, "scope": [f"org:{org}"],
                    "facts": {"source": r["source"], "feed_item": r["id"], "publisher": src.get("name"),
                              "summary": r.get("summary")},
                    "sentence": _sentence(src.get("name") or r["source"], r["title"]), "record_url": None,
                    "source_url": r["url"], "occurred_on": r.get("published_on"), "dedupe": key})
    return out


def due(sources: dict, checked: dict, now: dt.datetime) -> dict:
    """The sources due a read this run: never read, or read `every_hours` ago or more (default EVERY_HOURS; the
    core newsrooms say 3). The cron runs every 3 hours, so an agency's newsroom is read twice a day and nyc.gov
    sees a handful of requests an hour however many agencies are listed. A quarter hour of slack absorbs a run
    that started late."""
    out = {}
    for sid, s in sources.items():
        last = checked.get(sid)
        every = dt.timedelta(hours=float(s.get("every_hours") or EVERY_HOURS)) - dt.timedelta(minutes=15)
        if last is None or now - last >= every:
            out[sid] = s
    return out


def live_sources(rows, sources: dict) -> dict:
    """{project: (links, public)} from projectfeed.LIVE_PROJECTS_SQL rows: only projects that link a source."""
    out = {}
    for r in rows:
        block = r["block"] if "block" in r.keys() else None
        block = json.loads(block) if isinstance(block, str) else (block if isinstance(block, dict) else {})
        links, _ = links_of({"project": block}, sources)
        if links:
            out[r["project"]] = (links, block.get("read", "public") == "public")
    return out


# ── the store ───────────────────────────────────────────────────────────────────────────────────────────

DDL = """
CREATE TABLE IF NOT EXISTS feed_source (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    org_id      TEXT,
    reader      TEXT NOT NULL,
    url         TEXT NOT NULL,
    home        TEXT,
    status      TEXT NOT NULL DEFAULT 'new',      -- new | ok | failing
    checked_at  TIMESTAMPTZ,
    last_ok_at  TIMESTAMPTZ,
    last_error  TEXT,
    last_items  INTEGER
);
CREATE TABLE IF NOT EXISTS feed_item (
    id            BIGSERIAL PRIMARY KEY,
    source        TEXT NOT NULL REFERENCES feed_source(id),
    url           TEXT NOT NULL,
    title         TEXT NOT NULL,
    published_on  DATE,
    summary       TEXT,
    page_sha256   CHAR(64) NOT NULL,              -- the archived response it was read from (databook-raw)
    first_seen    TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen     TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source, url)
);
CREATE INDEX IF NOT EXISTS feed_item_first_seen ON feed_item (first_seen DESC);
"""
SOURCE_UPSERT_SQL = """INSERT INTO feed_source (id, name, org_id, reader, url, home) VALUES ($1, $2, $3, $4, $5, $6)
ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, org_id = EXCLUDED.org_id, reader = EXCLUDED.reader,
    url = EXCLUDED.url, home = EXCLUDED.home"""
SOURCE_OK_SQL = ("UPDATE feed_source SET status = 'ok', checked_at = now(), last_ok_at = now(), last_error = NULL, "
                 "last_items = $2 WHERE id = $1")
SOURCE_FAIL_SQL = "UPDATE feed_source SET status = 'failing', checked_at = now(), last_error = $2 WHERE id = $1"
# A headline or summary the publisher corrects is updated; first_seen never moves (it orders the feed).
ITEM_UPSERT_SQL = """INSERT INTO feed_item (source, url, title, published_on, summary, page_sha256)
VALUES ($1, $2, $3, $4::date, $5, $6)
ON CONFLICT (source, url) DO UPDATE SET title = EXCLUDED.title, published_on = EXCLUDED.published_on,
    summary = EXCLUDED.summary, last_seen = now()
RETURNING (xmax = 0) AS inserted"""
EXISTS_SQL = "SELECT to_regclass('public.feed_item') IS NOT NULL"
# The MCP server (and so Ask Databook) reads the store as its read-only role (search_city_news). Prod's default
# privileges grant that role SELECT only on tables made by a role they were set FOR, so the fetcher grants these
# outright and proves it took (modules/mcpprivate.grant; test_city_news.py reads the store AS the role on Postgres).
MCP_TABLES = ("feed_source", "feed_item")
CHECKED_SQL = "SELECT id, checked_at FROM feed_source"
# What the org detector reads: every item first seen (and published) in the last $1 days, AFTER its source's first
# fetch (review of #1648, 2026-12-07). A source's first fetch is its baseline: what that fetch found was already
# published, and emitting it would mail every existing follower of the org up to DIGEST_DAYS of releases at once
# (88 new sources on the first run). The first fetch is the source's earliest first_seen; its items all share it
# (one transaction), so anything seen FIRST_FETCH_GRACE later came from a later fetch. The page still shows them all.
FIRST_FETCH_GRACE = "10 minutes"
FRESH_SQL = ("SELECT i.id, i.source, i.url, i.title, i.published_on::text AS published_on, i.summary, i.first_seen "
             "FROM feed_item i JOIN (SELECT source, min(first_seen) AS first_fetch FROM feed_item GROUP BY source) f "
             "USING (source) WHERE i.first_seen > now() - make_interval(days => $1) "
             f"AND i.first_seen > f.first_fetch + interval '{FIRST_FETCH_GRACE}' "
             "AND (i.published_on IS NULL OR i.published_on > current_date - $1::int) ORDER BY i.id")
# What a project's page (and the digest pass) reads: recent items of the sources it links. Recent by BOTH dates: a
# newsroom's back catalogue read on a source's first run (first seen today, published in 2024) is not news.
RECENT_SQL = ("SELECT id, source, url, title, published_on::text AS published_on, summary, first_seen FROM feed_item "
              "WHERE source = ANY($1::text[]) AND first_seen > now() - make_interval(days => $2) "
              "AND (published_on IS NULL OR published_on > current_date - $2::int) "
              "ORDER BY first_seen DESC, id DESC LIMIT 2000")


# ── an organization's own news (its profile's band and News tab; docs/PROJECT-NEWS-PLAN.md §7) ────────────
#
# Every source names the organization that publishes it (`org_id`), so an org's news is its sources' items: no
# matching, no words. What an item IS follows from how its source is read: a community board's events calendar
# posts meetings, its notices pages post documents, every other reader posts news. The profile shows them in the
# publisher's own words and links each to the publisher's page; this payload is the one owner of that shape
# (test_org_news.py).

KINDS = {"wp-events": "meeting", "page-documents": "document"}
# How each reader reads its source, as the profile's "Where this comes from" card says it.
HOW = {"nycgov-articles": "Newsroom", "nycgov-agency-news": "News on nyc.gov", "rss": "News feed",
       "eepc-news": "News page", "dated-list": "Press page", "json-list": "Newsroom",
       "wp-events": "Events calendar", "page-documents": "Notices and agendas"}
# Readers whose `url` is a page a person reads (the card links it); the others read an API, so the card links `home`.
PAGE_READERS = ("page-documents", "dated-list", "eepc-news")
ORG_AHEAD_DAYS = EVENTS_AHEAD_DAYS
ORG_CAP = 400                # items an org's tab lists at most (the busiest board posts ~150 in 90 days)

# An org's items: published in the last DAYS or (a meeting) up to ORG_AHEAD_DAYS ahead; an undated item by when
# Databook first saw it. One row per (source, link); the payload dedupes a link two of the org's sources both list.
ORG_ITEMS_SQL = ("SELECT id, source, url, title, published_on::text AS published_on, summary, first_seen FROM feed_item "
                 "WHERE source = ANY($1::text[]) AND (CASE WHEN published_on IS NULL "
                 "THEN first_seen > now() - make_interval(days => $2) "
                 "ELSE published_on > current_date - $2::int AND published_on <= current_date + $3::int END) "
                 "ORDER BY published_on DESC NULLS LAST, first_seen DESC, id DESC LIMIT $4")
ORG_STATE_SQL = "SELECT id, status, last_ok_at FROM feed_source WHERE id = ANY($1::text[])"


def kind(reader: str) -> str:
    return KINDS.get(reader, "news")


def org_ids(sources: dict) -> list:
    """Every organization that publishes at least one source, as ints, ascending (the profile's News tab)."""
    return sorted({int(s["org_id"]) for s in sources.values() if str(s.get("org_id") or "").isdigit()})


def org_sources(sources: dict, org_id) -> list:
    """The sources an organization publishes, in the seed's order."""
    return [s for s in sources.values() if str(s.get("org_id") or "") == str(org_id)]


_MEETING_WHEN = re.compile(rf",\s*(?:{_MONTHS})\s+\d{{1,2}},\s+20\d\d(?:,\s*(\d{{1,2}}:\d\d\s*[ap]m))?\s*$", re.I)
_CANCELLED = re.compile(r"\bcancel+ed\b", re.I)


def meeting_parts(title: str) -> tuple:
    """(name, time) from a meeting's title as read_wp_events writes it ("Full Board, December 8, 2026, 7:00 pm"):
    the date block shows the date, so the name keeps the board's own words and the time goes beside it."""
    m = _MEETING_WHEN.search(title or "")
    if not m:
        return (title or "").strip(), None
    return title[:m.start()].strip(" ,–-"), (m.group(1) or None)


def org_payload(org_id, srcs: list, state: dict, rows: list, today: dt.date) -> dict:
    """An organization's news as its profile shows it: `ahead` (meetings from today on, soonest first) and `items`
    (everything else, newest first), each {title, url, date, summary, kind, publisher, time, cancelled}; `kinds`
    counts both lists by kind; `sources` says where each list comes from and when it was last read."""
    by_id = {s["id"]: s for s in srcs}
    ahead, items, seen = [], [], set()
    for r in rows:
        src = by_id.get(r["source"])
        if not src or r["url"] in seen or not safe_url(r["url"]):    # never a script link in an href (#1647 review)
            continue
        seen.add(r["url"])
        k = kind(src["reader"])
        date = str(r.get("published_on") or "")[:10] or seen_at(r).date().isoformat()
        title, time = meeting_parts(r["title"]) if k == "meeting" else (r["title"], None)
        it = {"title": title, "url": r["url"], "date": date, "summary": r.get("summary"), "kind": k,
              "publisher": src["name"], "time": time, "cancelled": bool(k == "meeting" and _CANCELLED.search(title))}
        (ahead if k == "meeting" and date >= today.isoformat() else items).append(it)
    ahead.sort(key=lambda i: (i["date"], _minutes(i["time"]), i["title"]))
    items.sort(key=lambda i: (i["date"], i["url"]), reverse=True)
    kinds = {}
    for i in ahead + items:
        kinds[i["kind"]] = kinds.get(i["kind"], 0) + 1
    out_src, at = [], {}
    for s in srcs:
        st = state.get(s["id"]) or {}
        last = st.get("last_ok_at")
        last = last.isoformat() if hasattr(last, "isoformat") else last
        page = s["url"] if s["reader"] in PAGE_READERS else (s.get("home") or s["url"])
        key = (HOW.get(s["reader"], "Website"), page)
        if key in at:                                       # one page read twice (a board's notices, two readers)
            o = at[key]
            o["last_ok_at"] = max(filter(None, [o["last_ok_at"], last]), default=None)
            o["failing"] = o["failing"] or st.get("status") == "failing"
            continue
        at[key] = {"name": s["name"], "how": key[0], "label": page_label(page) if s["reader"] == "page-documents" else key[0],
                   "page": page, "kind": kind(s["reader"]),
                   "every_hours": float(s.get("every_hours") or EVERY_HOURS), "last_ok_at": last,
                   "failing": st.get("status") == "failing"}
        out_src.append(at[key])
    return {"org_id": int(org_id), "days": DAYS, "ahead_days": ORG_AHEAD_DAYS, "today": today.isoformat(),
            "kinds": kinds, "ahead": ahead, "items": items, "sources": out_src,
            "meetings": any(s["kind"] != "news" for s in out_src)}


def page_label(url: str) -> str:
    """A page's name from its address, for the card's link: '/meetings/meeting-agendas-minutes.page' → 'Meeting
    agendas minutes'; a site's index → its host."""
    from urllib.parse import urlsplit
    parts = urlsplit(url or "")
    seg = [p for p in parts.path.split("/") if p]
    last = re.sub(r"\.(page|s?html?|php|aspx?)$", "", seg[-1], flags=re.I) if seg else ""
    if not last or last.lower() in ("index", "default"):
        return parts.netloc
    words = re.sub(r"[-_]+", " ", last).strip()
    return words[:1].upper() + words[1:]


def _minutes(time) -> int:
    m = re.match(r"(\d{1,2}):(\d\d)\s*([ap])m", str(time or ""), re.I)
    if not m:
        return -1
    h = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
    return h * 60 + int(m.group(2))


# ── News from the City, on the home page (docs/PROJECT-NEWS-PLAN.md §7) ─────────────────────────────────────────
#
# Every newsroom's news, never a board's: boards post most of the volume (meetings and agendas), so they keep their
# own surfaces (the profile, the district page) and the home page names only how many meetings are coming up. The
# page shows the newest few in each group; this payload picks them, so the view computes nothing.

CITY_DAYS = 14               # how far back the home section reads
CITY_WEEK_DAYS = 7           # the "this week" line
CITY_MEETING_DAYS = 14       # board meetings counted ahead
CITY_SHOW = 8                # rows a group shows
CITY_PER_SOURCE = 2          # rows any one newsroom may take of "All"
CITY_CAP = 2000
MAYOR_ORG = 170010002
COUNCIL_ORG = 170010102
BOARD_TYPE = "Community Board"
# The chips, in order. A release re-posted by several publishers keeps the row of the first group here.
CITY_GROUPS = (("mayor", "Mayor"), ("council", "City Council"), ("elected", "Other elected officials"),
               ("das", "District Attorneys"), ("agencies", "Agencies"))
CITY_CHIPS = ("mayor", "agencies", "council", "das", "elected")
_PROSECUTOR = re.compile(r"\bDistrict Attorney\b|\bSpecial Narcotics\b", re.I)

# Each news source's organization: its type decides the home page's chip, its shown name prints as the publisher.
# A retired organization is not a publisher (CLAUDE.md: every query serving orgs filters them). Read by the api's
# routers/org_news.py and the MCP's search_city_news alike.
ORGS_SQL = (f"SELECT id::text AS id, type, name, {orgname.sql()} AS shown FROM wegov_orgs "
            "WHERE id = ANY($1::int[]) AND retired_at IS NULL")

CITY_ITEMS_SQL = ("SELECT id, source, url, title, published_on::text AS published_on, summary, first_seen FROM feed_item "
                  "WHERE source = ANY($1::text[]) AND (CASE WHEN published_on IS NULL "
                  "THEN first_seen > now() - make_interval(days => $2) "
                  "ELSE published_on > current_date - $2::int AND published_on <= current_date END) "
                  "ORDER BY published_on DESC NULLS LAST, first_seen DESC, id DESC LIMIT $3")
CITY_MEETINGS_SQL = ("SELECT source, count(*) AS n FROM feed_item WHERE source = ANY($1::text[]) "
                     "AND published_on >= current_date AND published_on <= current_date + $2::int GROUP BY source")


def city_group(org: dict | None) -> str:
    """Which chip an organization's news sits under ("boards" never shows: see above)."""
    org = org or {}
    if org.get("type") == BOARD_TYPE:
        return "boards"
    oid = int(org["id"]) if str(org.get("id") or "").isdigit() else None
    if oid == MAYOR_ORG:
        return "mayor"
    if oid == COUNCIL_ORG:
        return "council"
    if _PROSECUTOR.search(f"{org.get('name') or ''} {org.get('shown') or ''}"):
        return "das"
    if org.get("type") == "Elected Office":
        return "elected"
    return "agencies"


def city_sources(sources: dict, orgs: dict) -> tuple[list, list]:
    """(news sources the home page reads, board meeting sources it counts). `orgs` maps org_id → its wegov_orgs row
    {id, type, name, shown} (`shown` by modules/orgname, in the router's SQL)."""
    news, meetings = [], []
    for s in sources.values():
        g = city_group(orgs.get(str(s.get("org_id") or "")))
        if g == "boards":
            if kind(s["reader"]) == "meeting":
                meetings.append(s)
        elif kind(s["reader"]) == "news":
            news.append(s)
    return news, meetings


def headline_key(title: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (title or "").lower())


def city_merge(srcs: list, orgs: dict, rows: list, today: dt.date) -> list:
    """Newsroom rows as items, newest first, each {title, url, date, summary, publisher, org_name, org_id, group,
    source, also} (`org_name` is the register's, for the profile's address). One release posted by several newsrooms
    (an agency re-posting the Mayor's) is one row: the first group's in CITY_GROUPS order keeps it, and `also` names
    the others. An item dated ahead is not news yet."""
    by_id = {s["id"]: s for s in srcs}
    order = {g: i for i, (g, _) in enumerate(CITY_GROUPS)}
    found = []
    for r in rows:
        src = by_id.get(r["source"])
        if not src or not safe_url(r["url"]):                          # never a script link in an href (#1647 review)
            continue
        org = orgs.get(str(src.get("org_id") or "")) or {}
        date = str(r.get("published_on") or "")[:10] or seen_at(r).date().isoformat()
        if date > today.isoformat():
            continue
        found.append({"title": shown_title(r["title"]), "url": r["url"], "date": date, "summary": r.get("summary"),
                      "publisher": org.get("shown") or src["name"], "org_name": org.get("name") or src["name"],
                      "org_id": int(src["org_id"]) if str(src.get("org_id") or "").isdigit() else None,
                      "group": city_group(org or {"id": src.get("org_id")}), "source": src["id"], "also": []})
    found.sort(key=lambda i: (i["date"], i["url"]), reverse=True)
    kept, urls = {}, set()
    for i in sorted(found, key=lambda i: order.get(i["group"], 99)):      # stable: newest first within a group
        if i["url"] in urls:
            continue
        urls.add(i["url"])
        k = headline_key(i["title"])
        if k in kept:
            first = kept[k]
            if i["publisher"] != first["publisher"] and i["publisher"] not in first["also"]:
                first["also"].append(i["publisher"])
            continue
        kept[k] = i
    return sorted(kept.values(), key=lambda i: (i["date"], i["url"]), reverse=True)


def city_payload(srcs: list, orgs: dict, rows: list, meeting_counts: dict, meeting_srcs: list, today: dt.date) -> dict:
    """The home section: `items` (city_merge's, each with `all`), the newest CITY_SHOW of each group plus "All" (the newest CITY_SHOW, at most CITY_PER_SOURCE from one newsroom; `all`
    marks those); `groups` (each chip's count over the window); `week` (releases this week, from how many of the
    newsrooms read); `meetings` (board meetings in the next CITY_MEETING_DAYS, and how many boards hold them)."""
    merged = city_merge(srcs, orgs, rows, today)
    show, per, n_all = set(), {}, 0
    for i in merged:
        if n_all < CITY_SHOW and per.get(i["source"], 0) < CITY_PER_SOURCE:
            per[i["source"]] = per.get(i["source"], 0) + 1
            i["all"] = True
            n_all += 1
            show.add(i["url"])
        else:
            i["all"] = False
    counts, shown_in = {}, {}
    for i in merged:
        counts[i["group"]] = counts.get(i["group"], 0) + 1
        if shown_in.get(i["group"], 0) < CITY_SHOW:
            shown_in[i["group"]] = shown_in.get(i["group"], 0) + 1
            show.add(i["url"])
    labels = dict(CITY_GROUPS)
    week_from = (today - dt.timedelta(days=CITY_WEEK_DAYS)).isoformat()
    week = [i for i in merged if i["date"] > week_from]
    rooms = {str(s.get("org_id")) for s in srcs}
    boards = {}
    for s in meeting_srcs:
        if meeting_counts.get(s["id"]):
            boards[str(s.get("org_id"))] = boards.get(str(s.get("org_id")), 0) + int(meeting_counts[s["id"]])
    return {"today": today.isoformat(), "days": CITY_DAYS,
            "groups": [{"key": g, "label": labels[g], "count": counts.get(g, 0)} for g in CITY_CHIPS],
            "items": [i for i in merged if i["url"] in show],
            "week": {"days": CITY_WEEK_DAYS, "items": len(week), "newsrooms": len({i["org_id"] for i in week}),
                     "of": len(rooms)},
            "meetings": {"days": CITY_MEETING_DAYS, "count": sum(boards.values()), "boards": len(boards)}}


# ── The News page (/news): every newsroom's releases of the last month, and every board's meetings ahead ─────────

NEWS_DAYS = 30
NEWS_CAP = 4000
NEWS_MEETINGS_SQL = ("SELECT id, source, url, title, published_on::text AS published_on, summary, first_seen FROM feed_item "
                     "WHERE source = ANY($1::text[]) AND published_on >= current_date "
                     "AND published_on <= current_date + $2::int ORDER BY published_on, id")


def news_page_payload(srcs: list, orgs: dict, rows: list, meeting_srcs: list, meeting_rows: list,
                      today: dt.date) -> dict:
    """The News page: `items` (every newsroom release of the last NEWS_DAYS, city_merge's), `groups` (each chip's
    count), and `meetings` (every board meeting from today to CITY_MEETING_DAYS ahead, soonest first, each {title,
    time, cancelled, url, date, board, board_name, org_id}: the board's own words, its shown name and its register
    name for the profile's address)."""
    items = city_merge(srcs, orgs, rows, today)
    counts = {}
    for i in items:
        counts[i["group"]] = counts.get(i["group"], 0) + 1
        i["kind"] = item_kind(i["title"])
    labels = dict(CITY_GROUPS)
    by_id = {s["id"]: s for s in meeting_srcs}
    meetings, seen = [], set()
    for r in meeting_rows:
        src = by_id.get(r["source"])
        if not src or r["url"] in seen or not safe_url(r["url"]):    # never a script link in an href (#1647 review)
            continue
        seen.add(r["url"])
        org = orgs.get(str(src.get("org_id") or "")) or {}
        title, time = meeting_parts(r["title"])
        meetings.append({"title": tidy_meeting(title), "time": time, "cancelled": bool(_CANCELLED.search(title)),
                         "url": r["url"],
                         "date": str(r["published_on"])[:10], "board": org.get("shown") or src["name"],
                         "board_name": org.get("name") or src["name"],
                         "org_id": int(src["org_id"]) if str(src.get("org_id") or "").isdigit() else None})
    meetings.sort(key=lambda m: (m["date"], _minutes(m["time"]), m["board"], m["title"]))
    return {"today": today.isoformat(), "days": NEWS_DAYS, "meeting_days": CITY_MEETING_DAYS,
            "groups": [{"key": g, "label": labels[g], "count": counts.get(g, 0)} for g in CITY_CHIPS],
            "items": items, "meetings": meetings, "front": front_page(items, today),
            "kinds": [{"key": k, "label": lab, "count": sum(1 for i in items if i["kind"] == k)} for k, lab in ITEM_KINDS],
            "newsrooms": len({str(s.get("org_id")) for s in srcs})}


# ── What the News page puts first, and how a board meeting's name reads ───────────────────────────────────────────

LEAD_DAYS = 4                # the lead is chosen from releases of the last LEAD_DAYS days (a Monday reaches Thursday)
TOP_SHOW = 4                 # releases beside the lead, one per newsroom
COLUMN_SHOW = 2              # releases under each group's heading
# A digest, transcript or newsletter is kept in the stream but never leads or heads a column: the Queens DA's
# "Your Weekly Update" took two of the District Attorneys' five newest rows on 2026-12-07.
_ROUTINE = re.compile(r"^\s*(transcript\b|your weekly update|new york by the numbers|weekly fuel price|public schedule|"
                      r"media advisory)|\bnewsletter\b|\bweekly update\b", re.I)
_STATEMENT = re.compile(r"\bstatement\b", re.I)
# A Borough President's newsroom posts its testimony at Council hearings beside its releases ("City Council Committee
# on Education Oversight Hearing – …", Brooklyn, 2026-12-07): a committee hearing named in the headline is testimony.
_TESTIMONY = re.compile(r"\b(committees?|subcommittee) on\b.*\b(oversight|hearing)\b|\btestimony\b", re.I)
ITEM_KINDS = (("release", "Releases"), ("statement", "Statements"), ("testimony", "Testimony at hearings"),
         ("digest", "Digests and newsletters"))


def item_kind(title: str) -> str:
    """What a newsroom item is, for the News feed's Kind filter: digest (routine), statement, testimony, or release."""
    if routine({"title": title}):
        return "digest"
    if _STATEMENT.search(title or ""):
        return "statement"
    if _TESTIMONY.search(title or ""):
        return "testimony"
    return "release"


def shown_title(title: str) -> str:
    """A headline as a reader sees it: one written all in capitals (NYPD's, the Public Advocate's) in normal case by
    the one rule (modules/displaycase); any other headline as its newsroom wrote it."""
    title = (title or "").strip()
    return (displaycase.sentence(title) or title) if title and not re.search(r"[a-z]", title) else title


def routine(item: dict) -> bool:
    return bool(_ROUTINE.search(item.get("title") or ""))


def _weight(item: dict) -> tuple:
    """Ranks a release for the lead, best first: posted by more newsrooms, then a release before a statement, then
    the Mayor before the Council, other elected officials, District Attorneys and agencies, then the newest."""
    order = {g: i for i, (g, _) in enumerate(CITY_GROUPS)}
    return (-(1 + len(item.get("also") or [])), 1 if _STATEMENT.search(item.get("title") or "") else 0,
            order.get(item.get("group"), 99), "".join(chr(0x10FFFF - ord(c)) for c in item.get("date") or ""))


def front_page(items: list, today: dt.date) -> dict:
    """The News page's first band. `lead`: the release of the last LEAD_DAYS days that the most newsrooms posted
    (a statement only when no release is there; the Mayor first among equals). Newest-first would have led with a
    statement on a senator on 2026-12-07 over the Mayor's Court Street bike lanes, which DOT posted too. `top`:
    the next TOP_SHOW by the same rule, one per newsroom and, while it can, one per group. `columns`: each group's newest COLUMN_SHOW not already
    shown, one per newsroom before a second from any (the District Attorneys' column was all Queens). Digests,
    transcripts and newsletters (`routine`) are in none of them."""
    since = (today - dt.timedelta(days=LEAD_DAYS)).isoformat()
    pool = [i for i in items if not routine(i)]
    recent = sorted((i for i in pool if i["date"] >= since), key=_weight)
    lead = recent[0] if recent else (sorted(pool, key=_weight)[0] if pool else None)
    used, top, rooms = {lead["url"]} if lead else set(), [], {lead["source"]} if lead else set()
    groups = {lead["group"]} if lead else set()
    for spread in (True, False):                     # one per group first, then any newsroom not yet shown
        for i in recent[1:]:
            if len(top) < TOP_SHOW and i["source"] not in rooms and not (spread and i["group"] in groups):
                top.append(i)
                rooms.add(i["source"])
                groups.add(i["group"])
                used.add(i["url"])
    columns = {}
    for g in CITY_CHIPS:
        mine = [i for i in pool if i["group"] == g and i["url"] not in used]      # newest first (city_merge's order)
        pick, seen = [], set()
        for i in mine:
            if len(pick) < COLUMN_SHOW and i["source"] not in seen:
                pick.append(i)
                seen.add(i["source"])
        for i in mine:
            if len(pick) < COLUMN_SHOW and i not in pick:
                pick.append(i)
        columns[g] = sorted(pick, key=lambda i: (i["date"], i["url"]), reverse=True)
    return {"lead_days": LEAD_DAYS, "lead": lead, "top": top, "columns": columns}


# Board calendars carry their committees' officers and notes in the title: "LAND USE & HOUSING – Eugene Yoo, Chair;
# Katy Bordonaro, Vice Chair", "CANCELED: Clinton/Hell's Kitchen Land Use Committee (CHKLU)", "CB7 Ad Hoc Member
# Handbook Committee Meeting – December 8". The meeting's `cancelled` flag is read from the full title first.
_OFFICERS = re.compile(r"\s+[–—-]\s+[^–—]*\b(?:Co-)?(?:Vice )?Chairs?\b.*$", re.I)
_CANCEL_MARK = re.compile(r"\(?\b(?:CANCEL+ED|CANCELED)\b\)?\s*[:\-–—]?\s*", re.I)
_TRAILING = re.compile(r"\s+[–—-]\s+(?:(?:" + _MONTHS + r")\s+\d{1,2}(?:,?\s+20\d\d)?|in person only|virtual|hybrid)\s*$", re.I)
_BOARD_PREFIX = re.compile(r"^(?:CB\s?\d+\s+|Committee Meeting:\s*)", re.I)


def tidy_meeting(title: str) -> str:
    """A board meeting's name without its officers, its "cancelled" mark (the page shows that apart), a trailing
    date or attendance note, or a "CB7"/"Committee Meeting:" prefix; a name written in capitals in normal case.
    Never empty: a title that would be stripped to nothing stays as written."""
    raw = (title or "").strip()
    t = _OFFICERS.sub("", _CANCEL_MARK.sub(" – ", raw))
    for _ in range(2):
        t = _TRAILING.sub("", t).strip(" ,–—-:")
    t = _BOARD_PREFIX.sub("", t)
    t = re.sub(r"\s{2,}", " ", t).strip(" ,–—-:")
    if not re.search(r"[a-z]", t):
        t = displaycase.name(t) or t
    return t or raw
