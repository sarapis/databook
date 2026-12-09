"""A City job posting's borough, from its free-text work location (docs/FOLLOWING-EXPANSION-PLAN.md
§3a J3; owner, 2026-12-01/02: "the borough has to be right for the posting, not guessed").

NYC Jobs has no borough field, only "Work Location" ("59 Maiden Lane", "42-09 28th Street"). Each
distinct location is looked up ONCE (NYC Planning GeoSearch, the geocoder the site already uses) and
kept in `work_location_borough`. A borough is set only when it is certain:
  1. the reviewed list (api/seed/work_location_boroughs.csv: City office buildings whose street names
     exist in several boroughs, each with its evidence) says so; else
  2. the location's own words name a borough AND the lookup has a strong match there; else
  3. every strong lookup match (confidence >= STRONG) is in ONE borough.
Anything else (two boroughs, no match, words and lookup disagree) gets no borough. Measured 2026-12-02
on 1,382 postings: 72.1% set by 2 and 3, the words agreeing with the lookup 50 of 51 times;
re-measured with the list in the PR. "All boroughs" means the job is in every borough.
Pure except `geosearch`, which the caller injects (tests pass a fake).
"""
from __future__ import annotations

import csv
import os
import re

BOROUGHS = ("Bronx", "Brooklyn", "Manhattan", "Queens", "Staten Island")
ALL = "All boroughs"
STRONG = 0.8
GEOSEARCH = "https://geosearch.planninglabs.nyc/v2/search"
USER_AGENT = "databook.nyc job-postings borough lookup"
REVIEWED_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "seed", "work_location_boroughs.csv")

_TEXT = (("Bronx", r"bronx|\bbx\b"), ("Brooklyn", r"brooklyn|bklyn|\bbk\b"),
         ("Queens", r"queens|\bqns\b|jamaica|flushing|astoria|l\.? ?i\.? city|long island city|far rockaway|corona|"
                    r"woodside|kew gardens|ridgewood|elmhurst"),
         ("Staten Island", r"staten|\bs\.?i\.?\b"), ("Manhattan", r"manhattan|\bny,? ?ny\b|new york,? ?n\.?y"))


def norm(location) -> str:
    """One spelling per location: trimmed, lower case, spaces collapsed."""
    return re.sub(r"\s+", " ", str(location or "")).strip().lower()


def text_borough(location) -> str | None:
    """The borough the location's own words name, when they name exactly one."""
    t = " " + norm(location) + " "
    hits = {b for b, p in _TEXT if re.search(p, t)}
    return hits.pop() if len(hits) == 1 else None


def load_reviewed(path: str = REVIEWED_FILE) -> dict:
    """{normalised location: (borough, evidence)} from the reviewed list. A borough outside the five
    (or "All boroughs") or a row with no evidence is refused: the file is the owner's to review."""
    out = {}
    with open(path, encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            b, ev = (r.get("borough") or "").strip(), (r.get("evidence") or "").strip()
            if b not in BOROUGHS + (ALL,) or not ev or not norm(r.get("location")):
                raise ValueError(f"work_location_boroughs.csv: bad row {r!r}")
            out[norm(r["location"])] = (b, ev)
    return out


def decide(location, features, reviewed: dict | None = None) -> tuple[str | None, str]:
    """(borough or None, how) for one location. `features`: the lookup's matches as
    [(borough, confidence)], or None when the lookup could not be made (then only the reviewed
    list can set it)."""
    rv = (reviewed or {}).get(norm(location))
    if rv:
        return rv[0], "reviewed"
    if features is None:
        return None, "not looked up"
    strong = {b for b, c in features if b in BOROUGHS and (c or 0) >= STRONG}
    said = text_borough(location)
    if said and said in strong:
        return said, "words and lookup"
    if said:
        return None, "words and lookup disagree" if strong else "lookup found nothing"
    if len(strong) == 1:
        return strong.pop(), "lookup"
    return None, "several boroughs" if strong else "lookup found nothing"


def geosearch(location, session, timeout: int = 20) -> list | None:
    """The lookup: [(borough, confidence)] for the top 5 matches, or None when it failed (then the
    location is tried again next run, never stored as "no borough")."""
    try:
        r = session.get(GEOSEARCH, params={"text": str(location), "size": 5}, timeout=timeout,
                        headers={"User-Agent": USER_AGENT})
        if r.status_code != 200:
            return None
        return [(f.get("properties", {}).get("borough"), f.get("properties", {}).get("confidence"))
                for f in r.json().get("features", [])]
    except Exception:                                   # noqa: BLE001 - a failed lookup is retried, never "none"
        return None
