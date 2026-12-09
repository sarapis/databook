"""One product family per PUBLISHER (owner ruling, Group H, 2026-10-20).

A publisher is the company that MAKES the product, never the reseller that sells it
to the City. Each former family survives as a PRODUCT LINE of its publisher
(`license_family.product_line`); `license_family.family` holds the publisher, so
every page, slug and seed that groups by family now groups by publisher.

Where the publisher comes from, in order (build_license_families.py):
  1. seed/license_family_publisher.csv, one row per product line, with its BASIS:
       maker      - the curated maker seed (license_family_maker.csv) names it;
       vendor     - a contract vendor IS the publisher (its supplier id is recorded);
       classified - named from the product (AI classification, 2026-10-20), sold
                    through a reseller; reviewable like every classified value;
       review     - the rule cannot decide (no identifiable publisher, a bundle of
                    two makers, a generic name that is not a product): NOT guessed.
  2. A line with no seed row whose every contract vendor resolves to ONE supplier id
     that some seeded line already records as its publisher -> that publisher
     (basis `vendor`). Never a reseller: a reseller's id is never recorded.
  3. A line already NAMED like a seeded publisher (a curated rule renamed it) is that
     publisher (basis `curated`).
  4. Otherwise the line stays its own publisher, unresolved.

⚠ A two-maker BUNDLE cannot be split here: a product line belongs to one publisher,
and splitting it would need splitting its contracts. The queue's `bundle:A|B` marker
rows in license_family_curated.csv are inert (empty family) and are deliberately NOT
read; a bundle stays its own line, in the review list, until its contracts are
re-classified.

⚠ Rows that cannot be decided are NEVER guessed: they keep their own name and are
written to `classification_review_candidate` (kind='publisher') for the Workspace
queue to resolve, and the reviewer's answer comes back as a seed row.

⚠ Dependency-free on purpose: tests load it by path (conftest mocks `modules`).
"""
from __future__ import annotations

import csv
import os
import re

BASES = ("maker", "vendor", "classified", "review", "reviewed", "generic")
# `reviewed` and `generic` are written by the Workspace queue (publisher-cases,
# modules/classificationcases): a reviewer named the publisher (or kept a two-maker line as
# its own), or said the line is not a product. Each REPLACES the line's `review` row.

# ⚠ SELLERS, NEVER PUBLISHERS. Folded name prefixes (fold() of the company name; long
# enough not to catch a maker: `INSIGHTPUBLICSECTOR`, never `INSIGHT`, or insightsoftware
# would be refused) of
# the resellers and integrators measured selling licences to the City (2026-10-20:
# each sells many unrelated makers' products, e.g. COMPULINK 141 families, K SYSTEMS
# 91, SHI 47, Dell Marketing $1.1B of Microsoft). A publisher whose name starts with
# one of these is refused (sent to review), and a reseller's supplier id never
# becomes a publisher identity. Add a reseller here when one is found; a real maker
# that shares a prefix needs a deliberate exception in PUBLISHER_EXCEPTIONS.
RESELLERS = (
    "DELL", "CDW", "SHIINTERNATIONAL", "CARAHSOFT", "INSIGHTPUBLICSECTOR", "INSIGHTDIRECT",
    "SOFTCHOICE", "ENPOINTE", "PRESIDIO", "EPLUS", "DLTSOLUTIONS", "IMMIXGROUP",
    "IMMIXTECHNOLOGY", "IRONBOW", "MYTHICS", "COMPULINK", "KSYSTEMS",
    "QUALITYANDASSURANCETECHNOLOGY", "PORTLANDWILLIAMS", "ABRAHAMSCONSULTING", "KAMBRIAN",
    "MOLAGROUP", "COMPCITI", "ITEGIX", "MOUGONDHA", "ROUTERATI", "RAJSOMAS",
    "SAVANTFINANCIAL", "MAUREENDATA", "READYDATA", "AMERICANCOMPUTERCONSULTANTS",
    "BENSDISTRIBUTION", "AVENUESINTERNATIONAL", "VISIONARYZ", "STELLARSERVICES",
    "PRINCETONIT", "PRUTECH", "DERIVETECHNOLOGIES", "CPIUSA", "SATURNBUSINESS",
    "CLUTCHSOLUTIONS", "TCISYSTEMS", "EMPIREELECTRONICS", "RNSC", "PEERCONSULTING",
    "LEXNET", "KENTON", "PCMGOV", "ZONESLLC", "OPTIV", "SIRIUSCOMPUTER",
)
# A publisher that legitimately shares a reseller's prefix. Dell Technologies MAKES
# EMC storage and VxRail; Dell Marketing LP is the reseller ($1.1B of Microsoft).
PUBLISHER_EXCEPTIONS: frozenset = frozenset({"DELLTECHNOLOGIES"})


def fold(name: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (name or "").upper())


def is_reseller(name: str) -> bool:
    f = fold(name)
    if not f or f in PUBLISHER_EXCEPTIONS:
        return False
    return any(f.startswith(r) for r in RESELLERS)


def load_seed(path: str) -> dict:
    """fold(line) -> {line, publisher, basis, vendor_id, why}. Comment lines are
    stripped before the CSV parser (the curated-family lesson: a `#` line with a
    comma parses as a row)."""
    out: dict = {}
    if not os.path.exists(path):
        return out
    with open(path, newline="", encoding="utf-8") as fh:
        lines = [ln for ln in fh if not ln.lstrip().startswith("#")]
    for row in csv.DictReader(lines):
        line = (row.get("line") or "").strip()
        if not line:
            continue
        out[fold(line)] = {
            "line": line,
            "publisher": (row.get("publisher") or "").strip(),
            "basis": (row.get("basis") or "").strip(),
            "vendor_id": (row.get("vendor_id") or "").strip(),
            "why": (row.get("why") or "").strip(),
        }
    return out


def vendor_publishers(seed: dict) -> dict:
    """{supplier id: publisher} from seed lines whose publisher IS the vendor (basis
    maker/vendor with an id). An id claimed by two publishers is ambiguous and
    dropped, never guessed."""
    seen: dict = {}
    for r in seed.values():
        vid, pub = r.get("vendor_id"), r.get("publisher")
        if vid and pub and r.get("basis") in ("maker", "vendor") and not is_reseller(pub):
            seen.setdefault(vid, set()).add(pub)
    return {vid: next(iter(p)) for vid, p in seen.items() if len(p) == 1}


def assign(line: str, seed: dict, line_vendor_ids=(), vid_pub=None):
    """(publisher, basis, review_reason) for one product line.

    review_reason is None when the publisher is decided; otherwise the line keeps
    its own name as its publisher and the reason goes to the review list."""
    row = seed.get(fold(line))
    if row:
        pub, basis = row["publisher"], row["basis"]
        if basis == "generic":
            return line, "generic", None
        if basis == "review" or not pub:
            return line, "review", row["why"] or "no identifiable publisher"
        if basis not in BASES:
            return line, "review", f"unknown basis {basis!r}"
        if is_reseller(pub):
            return line, "review", f"reseller named as publisher ({pub})"
        return pub, basis, None
    # A line whose name IS a seeded publisher's (a curated rule, e.g. a Workspace
    # decision `Esri ArcGIS,Esri` in license_family_curated.csv, already renamed it):
    # it is that publisher, not an unknown.
    named = {fold(r["publisher"]): r["publisher"] for r in seed.values()
             if r.get("publisher") and r.get("basis") != "review"}
    if fold(line) in named:
        return named[fold(line)], "curated", None
    ids = {v for v in (line_vendor_ids or ()) if v}
    pubs = {(vid_pub or {}).get(v) for v in ids}
    if ids and len(pubs) == 1 and None not in pubs:
        return pubs.pop(), "vendor", None
    return line, "unresolved", "no publisher recorded"
