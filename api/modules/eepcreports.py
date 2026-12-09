"""The Equal Employment Practices Commission's reports, from its own index (owner, 2026-10-29).

The EEPC (org 170010133) audits City agencies' employment practices (City Charter §831).
Its "search reports" page reads one file, `reports.json`, that lists every report it has
published: 476 rows on 2026-10-29 (449 audits, 18 annual reports, 9 underutilization
reports), 1997 to 2026, each with the agency's CODE, the year, a name and a link: a PDF on
nyc.gov (327) or a record on the City's Government Publications Portal (149).

That index is the source of record here. It is newer and fuller than the Government
Publications Listing on NYC Open Data (`govpublist`: 717 rows, one per step of an audit,
ending March 2020, no agency named; modules/eepcaudits), which stays as the step history.
Symbiosis Lab's collection (eepc-records.mosspub.com, CC0) holds the nyc.gov half (326 of
327 links) read by pdf-ocr; Databook reads the same PDFs with its own pdf-ocr build and
uses that collection only to cross-check each file's SHA-256.

- ONE ROW PER (agency, link): the index lists a shared PDF once per agency it covers (three
  Staten Island community boards share 491_493_SICB_2013.pdf).
- AGENCY CODES are PERSONNEL codes (the Civil List's), not budget codes: they agree for most
  agencies, not all (ACS is 67 here and in the Civil List, 068 in OMB's budget). An org is
  resolved from the EEPC's agency NAME through the register's exact name first, else from the
  code through `civillist`, else through the hand list api/seed/eepc_agency_codes.csv.
  Anything else stays NULL: kept, counted, shown nowhere, never guessed.
  ⚠ Name first: the Civil List's `wegov-org-id` puts every community board on the board of
  the same NUMBER in another borough (code 343, Manhattan CB 3, carries Bronx CB 3's id):
  35 boards on 2026-10-29, and code 21 (Administrative Tax Appeals) carries the Tax
  Commission's. By name all 36 resolve to the agency the EEPC names.
- A Government Publications Portal record answers 403 to a script (2026-10-29), so its
  report is listed with no PDF and no text until a way in is found; the page says so.

Dependency-free; test_eepc_reports.py loads it by path.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
from urllib.parse import unquote, urlparse

INDEX_URL = "https://www.nyc.gov/assets/eepc/data/reports.json"
COLLECTION_URL = "https://eepc-records.mosspub.com/collection.json"     # cross-check only
UA = "Databook (databook.nyc; sarapis.org) eepc-reports"
EEPC_ORG = "170010133"

DDL = """
CREATE TABLE IF NOT EXISTS eepc_report (
    report_key      text PRIMARY KEY,       -- agency code + link, hashed (one row per agency per link)
    agency_code     text NOT NULL,          -- the EEPC's, a personnel code without leading zeros
    agency_name     text,                   -- as the EEPC names it
    org_id          text,                   -- resolved (see the module); NULL = unresolved, never shown
    resolved_by     text,                   -- civil-list-code | register-name | hand-list
    report_type     text NOT NULL,          -- audit | annual | underutilization | other
    subject         text,                   -- eeo | sexual-harassment | other (audits)
    report_year     int,
    period_start    date,                   -- the audited period, where the name states it
    period_end      date,
    name            text NOT NULL,
    link            text NOT NULL,
    host            text NOT NULL,          -- nyc.gov | publications-portal
    status          text NOT NULL,          -- ok | missing | portal (not fetched) | not-pdf
    sha256          text,                   -- the PDF's exact bytes (archived under it)
    bytes           int,
    moss_sha256     text,                   -- Symbiosis Lab's sha256 for the same file, where listed
    fetched_at      timestamptz,
    first_seen      timestamptz NOT NULL DEFAULT now(),
    last_seen       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS eepc_report_org ON eepc_report (org_id);
CREATE INDEX IF NOT EXISTS eepc_report_sha ON eepc_report (sha256);
"""

TYPES = {"audit report": "audit", "annual report": "annual", "under utilization report": "underutilization"}
MONTHS = {m: i for i, m in enumerate(
    "january february march april may june july august september october november december".split(), 1)}
MONTHS.update({"aprl": 4, "nobember": 11, "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8,
               "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12})


def code(v) -> str:
    """An agency code as the Civil List keys it here: digits, no leading zeros."""
    s = str(v or "").strip()
    return s.lstrip("0") or ("0" if s else "")


def report_key(agency_code: str, link: str) -> str:
    return hashlib.sha256(f"{code(agency_code)}|{link.strip()}".encode()).hexdigest()[:24]


def host(link: str) -> str:
    h = urlparse(link).netloc.lower()
    return "publications-portal" if h.startswith("a860-gpp.") else "nyc.gov" if h.endswith("nyc.gov") else h


def subject(name: str, report_type: str) -> str | None:
    if report_type != "audit":
        return None
    n = name.lower()
    if "sexual harassment" in n:
        return "sexual-harassment"
    if re.search(r"\beeo\b|equal employment|emp\. prac|employment prac|audit/compliance|discrimination", n):
        return "eeo"
    return "other"


def _date(m, d, y) -> dt.date | None:
    mo = MONTHS.get(m.lower().rstrip(".")) if not m.isdigit() else int(m)
    y = int(y)
    y += 2000 if y < 50 else 1900 if y < 100 else 0
    try:
        return dt.date(y, mo, int(d)) if mo else None
    except ValueError:
        return None


_WORD = r"([A-Za-z]{3,9}\.?)\s+(\d{1,2}),?\s+(\d{4})"
_NUM = r"(\d{1,2})[./](\d{1,2})[./](\d{2,4})"


def period(name: str) -> tuple:
    """The audited period a report's name states: "from 1.1.2014 to 12.31.2017", "January 1,
    2016 to December 31, 2017". (start, end), or (None, None). "Audit/Compliance Monitoring
    ending <date>" names when monitoring ENDED, not a period: never read as one."""
    for pat in (_WORD, _NUM):
        m = re.search(rf"{pat}\s*(?:to|through|-|–)\s*{pat}", name, re.I)
        if m:
            g = m.groups()
            if pat == _NUM:
                return _date(g[0], g[1], g[2]), _date(g[3], g[4], g[5])
            return _date(*g[:3]), _date(*g[3:])
    return None, None


def year(v) -> int | None:
    s = str(v or "").strip()
    return int(s[:4]) if re.match(r"^(19|20)\d{2}", s) else None


def parse(index: list) -> list[dict]:
    """The EEPC's index as rows, one per (agency, link); a repeated pair is one row."""
    out = {}
    for x in index:
        link = (x.get("reportDownloadLink") or "").strip()
        c = code(x.get("agencyCode"))
        name = re.sub(r"\s+", " ", x.get("reportName") or "").strip()
        if not link or not c or not name:
            continue
        rtype = TYPES.get((x.get("reportType") or "").strip().lower(), "other")
        start, end = period(name)
        key = report_key(c, link)
        out.setdefault(key, {
            "report_key": key, "agency_code": c, "agency_name": (x.get("agencyName") or "").strip() or None,
            "report_type": rtype, "subject": subject(name, rtype), "report_year": year(x.get("reportYear")),
            "period_start": start, "period_end": end, "name": name, "link": link, "host": host(link),
            # Set by the fetch; every row carries every column the write names (a Publications
            # Portal row is never fetched, and once lacked moss_sha256: KeyError, 2026-10-30).
            "org_id": None, "resolved_by": None, "status": None, "sha256": None, "bytes": None,
            "moss_sha256": None, "fetched_at": None})
    return list(out.values())


def norm_name(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("’", "'")).strip().lower()


def resolve(rows: list[dict], by_code: dict, by_name: dict, hand: dict) -> dict:
    """Set each row's org_id and resolved_by; returns counts. `by_name` maps a normalized
    register name to its ONE org, `by_code` a Civil List code to its ONE org (the caller leaves
    out a name or code with several), `hand` an EEPC code to an org."""
    counts = {"register-name": 0, "civil-list-code": 0, "hand-list": 0, "unresolved": 0}
    for r in rows:
        org, how = by_name.get(norm_name(r["agency_name"])), "register-name"
        if not org:
            org, how = by_code.get(r["agency_code"]), "civil-list-code"
        if not org:
            org, how = hand.get(r["agency_code"]), "hand-list"
        r["org_id"], r["resolved_by"] = (str(org), how) if org else (None, None)
        counts[how if org else "unresolved"] += 1
    return counts


def source_key(link: str) -> str:
    """A link as Symbiosis Lab's collection writes its `source_url`: https, www, unquoted, lower."""
    u = unquote(link.strip()).lower().replace("http://", "https://").replace("://www1.", "://www.")
    return u


def is_pdf(body: bytes) -> bool:
    return body[:5] == b"%PDF-"


LABELS = {"eeo": "Equal employment opportunity", "sexual-harassment": "Sexual harassment prevention and response",
          "other": "Employment practices"}


def summary(reports: list[dict]) -> dict:
    """One org's EEPC reports for its Workforce tab: audits newest first, and the lead line's
    figures. Each report is a dict with the eepc_report columns plus `pages`, `scanned` and
    `has_text` from pdf_text."""
    audits = sorted((r for r in reports if r["report_type"] == "audit"),
                    key=lambda r: (r.get("report_year") or 0, r.get("name") or ""), reverse=True)
    years = sorted({r["report_year"] for r in audits if r.get("report_year")})
    return {"audits": audits, "count": len(audits), "first_year": years[0] if years else None,
            "newest": audits[0] if audits else None,
            "with_text": sum(1 for r in audits if r.get("has_text")),
            "on_portal": sum(1 for r in audits if r.get("status") == "portal")}
