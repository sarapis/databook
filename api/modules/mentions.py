"""Reports and coverage that discuss a City contract. ONE owner of how a source attaches.

Owner decision 2026-10-19 (the public review list): beside a listed contract, link what the
Comptroller, DOI, the City Record and the press have said about it. Sources live in
api/seed/contract_mentions.json, a reviewed file; the City Record is read live.

A source attaches to a contract in exactly one of these ways, and the page says which:
    cites   the source prints the contract's number. Matched on the number's last 11
            digits (PASSPort's CT1-806-20248801671 is cited as 20248801671), never on a name.
    named   the source names the contract without its number. Each pairing is written in
            the seed file with the facts it was matched on, so a person approves it in review.
    covers  the source is about a CLASS of contracts (a method in a date window).
    notice  a City Record notice for the contract's own solicitation number (EPIN), read
            from `crol`: the City's own announcement of the award.
A vendor NAME alone never attaches anything (modules/vendorids: a name is not an identifier).

Dependency-free on purpose, so tests load it by path.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date

SEED = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "seed", "contract_mentions.json")
KINDS = {"comptroller": "Comptroller", "doi": "Department of Investigation", "city_record": "City Record",
         "press": "Press", "other": "Other"}
CITY_RECORD_URL = "https://a856-cityrecord.nyc.gov/RequestDetail/{}"

_sources_cache: list | None = None


def sources(path: str = SEED) -> list:
    global _sources_cache
    if _sources_cache is None or path != SEED:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)["sources"]
        if path != SEED:
            return data
        _sources_cache = data
    return _sources_cache


def number_key(contract_id: str) -> str:
    """The last 11 digits of a contract number: what a report prints for CT1-806-20248801671."""
    digits = re.sub(r"\D", "", contract_id or "")
    return digits[-11:] if len(digits) >= 11 else ""


def _entry(src: dict, how: str, detail: str | None = None) -> dict:
    return {"source": src["id"], "kind": src["kind"], "kind_label": KINDS.get(src["kind"], src["kind"]),
            "publisher": src["publisher"], "title": src["title"], "date": src["date"], "url": src["url"],
            "summary": src.get("summary"), "match": how, "matched_on": detail}


def for_contract(contract_id: str, method: str | None = None, registered: date | None = None,
                 srcs: list | None = None) -> list:
    """Every seed source that attaches to this contract, newest first. `method` and
    `registered` are needed only for `covers` sources."""
    key = number_key(contract_id)
    out = []
    for src in (srcs if srcs is not None else sources()):
        if key and key in [re.sub(r"\D", "", c)[-11:] for c in src.get("cites", [])]:
            out.append(_entry(src, "cites", "the report prints this contract's number"))
            continue
        named = next((n for n in src.get("named", []) if n["contract_id"] == contract_id), None)
        if named:
            out.append(_entry(src, "named", named["matched_on"]))
            continue
        cov = src.get("covers")
        if cov and method == cov.get("procurement_method") and registered is not None \
                and date.fromisoformat(cov["registered_from"]) <= registered <= date.fromisoformat(cov["registered_to"]):
            out.append(_entry(src, "covers", f"a {method.lower()} contract registered "
                                             f"{cov['registered_from']} to {cov['registered_to']}"))
    return sorted(out, key=lambda m: m["date"], reverse=True)


def city_record_entry(row: dict) -> dict:
    """A City Record notice row (crol: RequestID, ShortTitle, start_date_parsed,
    TypeOfNoticeDescription) as a mention."""
    d = row.get("start_date_parsed")
    return {"source": f"city-record-{row['RequestID']}", "kind": "city_record", "kind_label": KINDS["city_record"],
            "publisher": "The City Record", "title": (row.get("ShortTitle") or "Notice").strip(),
            "date": d.isoformat() if hasattr(d, "isoformat") else (str(d) if d else None),
            "url": CITY_RECORD_URL.format(row["RequestID"]),
            "summary": f"{row.get('TypeOfNoticeDescription') or 'Notice'} notice published by the agency.",
            "match": "notice", "matched_on": "the notice's solicitation number is this contract's"}
