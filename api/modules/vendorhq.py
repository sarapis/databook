"""Where a Digital Services vendor is headquartered: the vocabulary, the precedence
and the review rules. ONE owner, dependency-free (stdlib only).

Read by `routers/oce.py` (the public map, `/oce/digital-reform/vendor-locations`),
`routers/vendor_hq_review.py` (the admin review queue) and `research_vendor_hq.py`
(the research job), so the three cannot disagree about what a state is, which
source wins, or which vendors need a person to look.

THE PRECEDENCE (owner, 2026-10-02), first match wins:
    1. a REVIEW decision (`vendor_hq_review`, made at /admin/vendor-hq). Its values
       are FROZEN at decision time, so a later research run cannot silently change
       a decision a person made. `undetermined` is the exception: the person could
       not decide, so the vendor keeps today's best guess (falls through) and only
       leaves the queue.
    2. a hand edit in api/seed/vendor_hq_curated.csv;
    3. grounded research (`vendor_hq WHERE grounded`);
    4. the address the vendor registered in PASSPort (`vendor_entity_summary`).

States count the HQ of the company the City PAYS; countries count its ULTIMATE
parent (Accenture LLP -> Ireland).
"""
from __future__ import annotations

import re

US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia",
    "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
    "PR": "Puerto Rico",
}
# The states the map counts (a US vendor whose state is not one of these leaves the
# states map, counted in `us_without_state`).
MAP_STATES = frozenset(US_STATES.values())
_STATE_BY_NAME = {v.upper(): v for v in US_STATES.values()}

_COUNTRY_ALIASES = {
    "US": "United States", "USA": "United States", "U.S.": "United States", "U.S.A.": "United States",
    "UNITED STATES OF AMERICA": "United States", "UNITED STATES": "United States", "AMERICA": "United States",
    "UK": "United Kingdom", "U.K.": "United Kingdom", "GREAT BRITAIN": "United Kingdom",
    "ENGLAND": "United Kingdom", "SCOTLAND": "United Kingdom", "WALES": "United Kingdom",
    "HOLLAND": "Netherlands", "THE NETHERLANDS": "Netherlands",
    "REPUBLIC OF IRELAND": "Ireland", "SOUTH KOREA": "South Korea", "KOREA": "South Korea",
    "PEOPLE'S REPUBLIC OF CHINA": "China", "PRC": "China",
}

# Full English short names. A reviewer's country must be one of these (after the
# aliases above), so the countries table can never grow a "Untied States" row.
COUNTRIES = (
    "Afghanistan", "Albania", "Algeria", "Andorra", "Angola", "Antigua and Barbuda",
    "Argentina", "Armenia", "Australia", "Austria", "Azerbaijan", "Bahamas", "Bahrain",
    "Bangladesh", "Barbados", "Belarus", "Belgium", "Belize", "Benin", "Bermuda", "Bhutan",
    "Bolivia", "Bosnia and Herzegovina", "Botswana", "Brazil", "Brunei", "Bulgaria",
    "Burkina Faso", "Burundi", "Cambodia", "Cameroon", "Canada", "Cape Verde", "Cayman Islands",
    "Central African Republic", "Chad", "Chile", "China", "Colombia", "Comoros", "Costa Rica",
    "Croatia", "Cuba", "Cyprus", "Czech Republic", "Democratic Republic of the Congo",
    "Denmark", "Djibouti", "Dominica", "Dominican Republic", "Ecuador", "Egypt",
    "El Salvador", "Equatorial Guinea", "Eritrea", "Estonia", "Eswatini", "Ethiopia", "Fiji",
    "Finland", "France", "Gabon", "Gambia", "Georgia", "Germany", "Ghana", "Greece",
    "Grenada", "Guatemala", "Guernsey", "Guinea", "Guinea-Bissau", "Guyana", "Haiti",
    "Honduras", "Hong Kong", "Hungary", "Iceland", "India", "Indonesia", "Iran", "Iraq",
    "Ireland", "Isle of Man", "Israel", "Italy", "Ivory Coast", "Jamaica", "Japan", "Jersey",
    "Jordan", "Kazakhstan", "Kenya", "Kiribati", "Kosovo", "Kuwait", "Kyrgyzstan", "Laos",
    "Latvia", "Lebanon", "Lesotho", "Liberia", "Libya", "Liechtenstein", "Lithuania",
    "Luxembourg", "Macau", "Madagascar", "Malawi", "Malaysia", "Maldives", "Mali", "Malta",
    "Marshall Islands", "Mauritania", "Mauritius", "Mexico", "Micronesia", "Moldova",
    "Monaco", "Mongolia", "Montenegro", "Morocco", "Mozambique", "Myanmar", "Namibia",
    "Nauru", "Nepal", "Netherlands", "New Zealand", "Nicaragua", "Niger", "Nigeria",
    "North Korea", "North Macedonia", "Norway", "Oman", "Pakistan", "Palau", "Palestine",
    "Panama", "Papua New Guinea", "Paraguay", "Peru", "Philippines", "Poland", "Portugal",
    "Qatar", "Republic of the Congo", "Romania", "Russia", "Rwanda", "Saint Kitts and Nevis",
    "Saint Lucia", "Saint Vincent and the Grenadines", "Samoa", "San Marino",
    "Sao Tome and Principe", "Saudi Arabia", "Senegal", "Serbia", "Seychelles",
    "Sierra Leone", "Singapore", "Slovakia", "Slovenia", "Solomon Islands", "Somalia",
    "South Africa", "South Korea", "South Sudan", "Spain", "Sri Lanka", "Sudan", "Suriname",
    "Sweden", "Switzerland", "Syria", "Taiwan", "Tajikistan", "Tanzania", "Thailand",
    "Timor-Leste", "Togo", "Tonga", "Trinidad and Tobago", "Tunisia", "Turkey",
    "Turkmenistan", "Tuvalu", "Uganda", "Ukraine", "United Arab Emirates", "United Kingdom",
    "United States", "Uruguay", "Uzbekistan", "Vanuatu", "Vatican City", "Venezuela",
    "Vietnam", "Yemen", "Zambia", "Zimbabwe",
)
_COUNTRY_BY_UPPER = {c.upper(): c for c in COUNTRIES}

# Review decisions. One owner: the table's CHECK constraint is built from this.
DECISIONS = ("research", "passport", "custom", "undetermined")
# Decisions whose stored values the map uses. `undetermined` falls through.
DECIDING = ("research", "passport", "custom")

_ABSOLUTE_LINK = re.compile(r"^https?://[^\s/]+\.[^\s]+$", re.I)
_CONTROL = re.compile(r"[\x00-\x1F\x7F]")


def norm_name(s):
    return re.sub(r"[^A-Za-z0-9]", "", s or "").upper()


def norm_country(c):
    c = (c or "").strip().strip(".")
    if not c or c.lower() in ("unknown", "n/a", "none", "not found", "unclear"):
        return None
    return _COUNTRY_ALIASES.get(c.upper()) or _COUNTRY_BY_UPPER.get(c.upper()) \
        or (c.title() if c.isupper() else c)


def norm_state(s, country):
    """A US state's full name, or None. A non-US region is kept as written."""
    s = (s or "").strip().strip(".")
    if not s or s.lower() in ("unknown", "n/a", "none"):
        return None
    if country == "United States":
        return US_STATES.get(s.upper()) or _STATE_BY_NAME.get(s.upper())
    return s


def vendor_key(vendor_id, vendor_name) -> str:
    """The PASSPort supplier id, else `name:<A-Z0-9 of the name>`."""
    return str(vendor_id) if vendor_id else "name:" + norm_name(vendor_name)


KEY_PATTERN = r"[0-9]+|name:[A-Z0-9]+"
_KEY = re.compile(r"^(?:" + KEY_PATTERN + r")$")


def valid_key(key) -> bool:
    return isinstance(key, str) and bool(_KEY.match(key))


# ── the precedence ──────────────────────────────────────────────────────────

def _blank(v):
    v = (v or "").strip() if isinstance(v, str) else v
    return v or None


def resolve(key, name_norm, reviews, curated, researched, passport) -> dict:
    """Where this vendor is, and which source said so.

    Returns {"source", "city", "state", "country", "parent_country"}; `source` is
    reviewed | curated | researched | passport | unknown. A US state the map does
    not count is nulled here, so every caller gets the same answer.
    """
    rv = reviews.get(key)
    if rv and rv.get("decision") in DECIDING:
        src = "reviewed"
        city, state = _blank(rv.get("company_city")), _blank(rv.get("company_state"))
        country, pcountry = norm_country(rv.get("company_country")), norm_country(rv.get("parent_country"))
    elif key in curated:
        c = curated[key]; src = "curated"
        city, state = _blank(c.get("company_city")), _blank(c.get("company_state"))
        country, pcountry = norm_country(c.get("company_country")), norm_country(c.get("parent_country"))
    elif key in researched:
        c = researched[key]; src = "researched"
        city, state = _blank(c.get("company_city")), _blank(c.get("company_state"))
        country, pcountry = c.get("company_country"), c.get("parent_country")
    elif name_norm in passport:
        c = passport[name_norm]; src = "passport"
        country = norm_country(c.get("country")); pcountry = country
        state, city = _blank(c.get("state")), _blank(c.get("city"))
    else:
        src = "unknown"; state = country = pcountry = city = None
    if country == "United States" and state not in MAP_STATES:
        state = None
    return {"source": src, "city": city, "state": state, "country": country,
            "parent_country": pcountry or country}


def passport_location(pp) -> dict | None:
    """A PASSPort address as the values a `passport` decision freezes."""
    if not pp:
        return None
    country = norm_country(pp.get("country"))
    if not country:
        return None
    return {"company_city": _blank(pp.get("city")),
            "company_state": norm_state(pp.get("state"), country),
            "company_country": country, "parent_country": country}


def research_location(r) -> dict | None:
    """A grounded research row as the values a `research` decision freezes."""
    if not r or not r.get("company_country"):
        return None
    country = norm_country(r.get("company_country"))
    return {"company_city": _blank(r.get("company_city")),
            "company_state": norm_state(r.get("company_state"), country),
            "company_country": country,
            "parent_country": norm_country(r.get("parent_country")) or country}


# ── the queue ───────────────────────────────────────────────────────────────

def flag_reasons(r) -> list:
    """Why a GROUNDED research row needs a person (owner, 2026-10-02), or [].

    - confidence is low or medium;
    - the researched state differs from PASSPort's (both stated, compared as
      normalized full names, the research job's own `norm_state`);
    - the researched country differs from PASSPort's (both stated, normalized).
    """
    if not r or not r.get("grounded"):
        return []
    out = []
    conf = (r.get("confidence") or "").strip().lower()
    if conf in ("low", "medium"):
        out.append(f"{conf} confidence")
    rc = norm_country(r.get("company_country"))
    pc = norm_country(r.get("passport_country"))
    rs = norm_state(r.get("company_state"), rc)
    # A PASSPort address with no country is read in the research's country, so a
    # bare "TX" still compares as Texas.
    ps = norm_state(r.get("passport_state"), pc or rc)
    if rs and ps and rs.casefold() != ps.casefold():
        out.append(f"state differs from PASSPort ({rs} vs {ps})")
    if rc and pc and rc != pc:
        out.append(f"country differs from PASSPort ({rc} vs {pc})")
    return out


# ── validating a decision ───────────────────────────────────────────────────

def _text(v, field, maxlen, required=False):
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise ValueError(f"{field} must be text")
    v = v.strip()
    if _CONTROL.search(v):
        raise ValueError(f"{field} may not contain control characters")
    if len(v) > maxlen:
        raise ValueError(f"{field} is longer than {maxlen} characters")
    if required and not v:
        raise ValueError(f"{field} is required")
    return v or None


def country_or_error(v, field) -> str:
    c = norm_country(v) if isinstance(v, str) else None
    if not c or c not in _COUNTRY_BY_UPPER.values():
        raise ValueError(f"{field} {v!r} is not a country name the map knows; use the full "
                         f"English name, e.g. United States, United Kingdom, Ireland")
    return c


def custom_location(payload) -> dict:
    """A reviewer-entered location, validated server-side. ValueError says why.

    A US company needs one of the states the map counts (full name; a postal
    abbreviation is expanded), or it would silently leave the states map. A non-US
    state or province is free text. The parent country defaults to the company's.
    """
    country = country_or_error(payload.get("company_country"), "company_country")
    raw_state = _text(payload.get("company_state"), "company_state", 100)
    if country == "United States":
        state = norm_state(raw_state, country)
        if not state:
            raise ValueError(f"company_state {raw_state!r} is not a US state the map counts; "
                             f"use the full name, e.g. New York")
    else:
        state = raw_state
    city = _text(payload.get("company_city"), "company_city", 120)
    pc_raw = payload.get("parent_country")
    pcountry = country_or_error(pc_raw, "parent_country") if _blank(pc_raw) else country
    return {"company_city": city, "company_state": state, "company_country": country,
            "parent_country": pcountry}


def note_and_url(payload, note_required) -> tuple:
    note = _text(payload.get("note"), "note", 1000, required=note_required)
    url = _text(payload.get("source_url"), "source_url", 1000)
    if url and not _ABSOLUTE_LINK.match(url):
        raise ValueError(f"source_url must be an absolute http(s):// link, got {url!r}")
    return note, url
