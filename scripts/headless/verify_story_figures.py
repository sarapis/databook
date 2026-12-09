"""The Digital Services story's figures against Home's bands, as RENDERED.

The story (`/sites/digital-services/story`) and Home (`/sites/digital-services`) are
built from the same view data (ProcurementController::_overviewViewData), so a figure
both state must agree. What can still part them is the rendering: a sentence that
reads a different key (Home's master-agreement card once printed `drawn`, the count
with a PAYMENT, under the words "with a Checkbook figure", which is `tracked`), a
page cached across a data refresh, or a rounding that crosses a boundary. Source
tests cannot see any of that; this reads both pages' text after a data change.

Each pair is one figure, found by a pattern on each page. A pattern that finds
nothing FAILS: a check that skips is not coverage, and a page whose api was down
renders prose without the number. Money compares at the coarser page's precision
("$9.2B" agrees with "$9,225M"); counts compare exactly.

  python3 scripts/headless/verify_story_figures.py [--url https://databook.nyc]

The pages share one rate cap and bounce query strings without a same-site Referer:
the two requests are spaced and carry one. Exits non-zero on any failure.
Needs no browser: both pages are server-rendered. Pinned by api/tests/test_story_figures_check.py.
"""
import html
import re
import sys
import time
import urllib.error
import urllib.request
from decimal import Decimal

MONEY = r"(\$[\d,]+(?:\.\d+)?[KMB]?)"
COUNT = r"([\d,]+)"

# name, kind, story pattern, Home pattern. Each pattern has ONE group: the figure.
PAIRS = [
    ("technology contracts", "count",
     r"Databook has found " + COUNT + r" technology contracts",
     r"Technology contracts " + COUNT + r"\b"),
    ("committed, all time", "money",
     r"technology contracts with " + MONEY + r" committed",
     r"Committed value, all time " + MONEY),
    # 2026-10-18: "authorized limit" was renamed "registered amount"; both are read, so the
    # check stays green on either side of a deploy.
    # 2026-10-20 (audit H2): the story names the universe, "on the N master agreements among
    # them in PASSPort"; the old wording is still read on either side of a deploy.
    ("technology masters' registered amount", "money",
     r"plus " + MONEY + r" in (?:master-agreement (?:authorized limits|registered amounts)"
     r"|registered amounts on the [\d,]+ master agreements)",
     r"A further " + MONEY + r" is the (?:authorized limit|registered amount) on"),
    ("software licence committed", "money",
     r"Software licenses alone come to " + MONEY,
     r"What the product is for\. Covers \$[\d,.]+[KMB]? of " + MONEY + r" committed"),
    ("product families", "count",
     r"covering " + COUNT + r" different products",
     r"Largest publishers(?:(?!Largest ).){0,1500}?Top \d+ of " + COUNT),
    # 2026-10-20 (audit H2): both pages name the universe in a parenthesis after the count.
    ("technology master agreements", "count",
     r"(?:holds|counts) " + COUNT + r" (?:registered technology )?master agreements(?: \([^)]*\))? (?:worth|with)",
     COUNT + r" (?:registered technology master )?agreements(?: \([^)]*\))?, \$[\d,.]+[KMB]? of "
     r"(?:authorized limit|registered amount) in total"),
    ("technology masters' registered amount, all", "money",
     r"(?:worth|with) a combined " + MONEY + r" in (?:buying power|registered amounts)",
     r"agreements(?: \([^)]*\))?, " + MONEY + r" of (?:authorized limit|registered amount) in total"),
    # ⚠ "masters with a Checkbook figure" was dropped (audit M2): the story's "only N carry a
    # spending record" is gone, and its new figure (Checkbook spending through N of them) is
    # stated on the Master agreements page, not on Home, so there is no Home side to compare.
    ("contracts expiring before 2030", "count",
     COUNT + r" contracts \(\$[\d,.]+[KMB]? committed\) expire before 2030",
     COUNT + r" of them \(\$[\d,.]+[KMB]?(?: committed)?\) expire before 2030"),
    ("committed expiring before 2030", "money",
     r"[\d,]+ contracts \(" + MONEY + r" committed\) expire before 2030",
     r"[\d,]+ of them \(" + MONEY + r"(?: committed)?\) expire before 2030"),
    ("technology vendors", "count",
     COUNT + r" vendors hold at least one technology contract",
     r"Vendors " + COUNT + r" Hold at least one contract classified as technology"),
]

UNITS = {"": Decimal(1), "K": Decimal(10) ** 3, "M": Decimal(10) ** 6, "B": Decimal(10) ** 9}


def page_text(markup: str) -> str:
    """What a reader sees, on one line: no scripts or styles, entities decoded."""
    markup = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", markup)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", markup))).strip()


def money(s: str):
    """'$9.2B' -> (value, step): step is the place the page rounded to."""
    m = re.fullmatch(r"\$([\d,]+(?:\.(\d+))?)([KMB]?)", s)
    if not m:
        raise ValueError(f"not a money figure: {s!r}")
    unit = UNITS[m.group(3)]
    decimals = len(m.group(2) or "")
    return Decimal(m.group(1).replace(",", "")) * unit, unit / (Decimal(10) ** decimals)


def agree(kind: str, a: str, b: str) -> bool:
    if kind == "count":
        return int(a.replace(",", "")) == int(b.replace(",", ""))
    (va, sa), (vb, sb) = money(a), money(b)
    # Each page rounded the same number to its own place: they agree when they are
    # within half the coarser place of each other.
    return abs(va - vb) <= max(sa, sb) / 2


def compare(story: str, home: str) -> list:
    """[(name, ok, detail)] for every pair, from the two pages' TEXT."""
    out = []
    for name, kind, sp, hp in PAIRS:
        sm, hm = re.search(sp, story), re.search(hp, home)
        if not sm or not hm:
            missing = " and ".join(p for p, m in (("the story", sm), ("Home", hm)) if not m)
            out.append((name, False, f"not found on {missing}"))
            continue
        a, b = sm.group(1), hm.group(1)
        out.append((name, agree(kind, a, b), f"story {a} · Home {b}"))
    return out


def fetch(url: str, referer: str, tries: int = 3, pause: float = 5) -> str:
    # The box reaches databook.nyc through a distant Cloudflare location (Free plan), and
    # ~1 in 4 requests stalls or comes back 52x (2026-10-29): those are tried again. Any
    # other HTTP error is the site's answer and fails at once — test_story_figures_check.py.
    req = urllib.request.Request(url, headers={"User-Agent": "databook-story-figures-check/1", "Referer": referer})
    for attempt in range(1, tries + 1):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if not 520 <= e.code <= 526 or attempt == tries:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == tries:
                raise
        time.sleep(pause)


def main(argv) -> int:
    base = "https://databook.nyc"
    if "--url" in argv:
        base = argv[argv.index("--url") + 1].rstrip("/")
    site = base + "/sites/digital-services"
    home = page_text(fetch(site, site))
    time.sleep(4)
    story = page_text(fetch(site + "/story", site))
    results = compare(story, home)
    for name, ok, detail in results:
        print(("ok   " if ok else "FAIL ") + f"{name}: {detail}")
    failed = [r for r in results if not r[1]]
    print(f"{len(results) - len(failed)} of {len(results)} figures agree")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
