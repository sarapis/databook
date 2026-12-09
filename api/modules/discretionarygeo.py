"""Where a Council discretionary award is, for the public district and organization tabs.

The tabs filter on the City's geography (the community board and council district of the
recipient's address, and the implementing agency's organization). The Council's disclosure
files (council_discretionary_award) carry an address and no geography, so each award is
placed in ONE of two ways, and `Geography Source` says which:
    city      the award links to NYC Open Data 4d7f-74pe (BetaNYC's `od_mocs_id`,
              FY2009-FY2021): the City's own geography for that row is copied;
    geocoded  NYC Planning GeoSearch placed the address on a tax lot (scripts/geocode-
              discretionary.py, api/seed/discretionary_geocodes.csv, rows geocode_placed()
              passes: the answer is the award's own house number and street),
              and Databook's PLUTO copy gives that lot's community district and council
              district.
Anything else stays unplaced (blank), never a guessed district.

Two repairs the old table needed (measured 2026-10-19):
  - 'Community Board' as the three-digit district code (104), which is what the district
    filter matches. The old table stored 50,890 rows as the board number alone ("4"), so the
    tabs never found them.
  - DHMH (the Health Department's second code) maps to the Department of Health and Mental
    Hygiene; the old mapping sent its 3,281 rows to the Board of Health's page.

Dependency-free on purpose, so tests load it by path.
"""
from __future__ import annotations

import re

BOROUGHS = {"MN": "MANHATTAN", "BX": "BRONX", "BK": "BROOKLYN", "QN": "QUEENS", "SI": "STATEN IS"}
BOROUGH_DIGIT = {"MANHATTAN": "1", "BRONX": "2", "BROOKLYN": "3", "QUEENS": "4", "STATEN IS": "5",
                 "STATEN ISLAND": "5"}
DOHMH = "170010816"
AGENCY_FIXES = {"DHMH": DOHMH}

# The old table's column names, in its order, so the tabs read the new table unchanged.
COLUMNS = [
    "MOCS ID", "Fiscal Year", "Source", "Council Member", "Legal Name of Organization", "EIN", "Status",
    "Amount ($)", "Agency", "Program Name", "Address", "Address 2 (optional)", "City", "State", "Postcode",
    "Purpose of Funds", "Fiscal Conduit Name", "FC EIN", "Borough", "Latitude", "Longitude",
    "Community Board", "Council District", "Census Tract", "BIN", "BBL", "NTA",
    "wegov-org-name", "wegov-org-id", "wegov-nta-code", "wegov-nta-name", "wegov-boro-name",
    "wegov-cd-name", "wegov-cd-id", "wegov-comd-name", "wegov-comd-id",
    "Geography Source", "council_member_id",
]
GEO_COLUMNS = ["Borough", "Latitude", "Longitude", "Community Board", "Council District", "Census Tract",
               "BIN", "BBL", "NTA", "wegov-nta-code", "wegov-nta-name", "wegov-boro-name", "wegov-cd-name",
               "wegov-cd-id", "wegov-comd-name", "wegov-comd-id"]


# ── Is a geocoder's answer the award's address? ─────────────────────────────────────────
# GeoSearch answers EVERY query, and its 'fallback' matches with confidence 0.8 include other
# houses and other streets in the same ZIP (measured 2026-10-19 over 6,875 answers the first
# rule accepted: "1739 FLATBUSH AVE" came back as 2400 Flatbush, "32 COURT STREET" as
# 32 14 Street, "110 W 34TH" as 34 West 34). So an answer counts only when its house number
# and street are the award's, after folding spellings ("W 50TH ST" = "WEST 50 STREET").
# Anything else stays unplaced: a near miss is still a guessed district.
SUFFIX = {"ST": "STREET", "STR": "STREET", "AVE": "AVENUE", "AV": "AVENUE", "BLVD": "BOULEVARD",
          "BVLD": "BOULEVARD", "RD": "ROAD", "PL": "PLACE", "PKWY": "PARKWAY", "PKY": "PARKWAY", "DR": "DRIVE",
          "LN": "LANE", "CT": "COURT", "TER": "TERRACE", "TERR": "TERRACE", "HWY": "HIGHWAY", "SQ": "SQUARE",
          "TPKE": "TURNPIKE", "EXPY": "EXPRESSWAY", "PLZ": "PLAZA", "CIR": "CIRCLE", "BWAY": "BROADWAY"}
STREET_TYPES = set(SUFFIX.values())
NAME_WORDS = {"CTR": "CENTER", "FT": "FORT", "IS": "ISLAND", "MT": "MOUNT"}
DIRECTIONS = {"W": "WEST", "E": "EAST", "N": "NORTH", "S": "SOUTH"}
UNIT_WORDS = {"SUITE", "STE", "FL", "FLR", "FLOOR", "APT", "RM", "ROOM", "UNIT", "BOX", "BSMT", "BASEMENT"}
_HOUSE = re.compile(r"^\d+[A-Z]?(-\d+[A-Z]?)?$")


def street_address(text) -> tuple | None:
    """('239', 'WEST 14 STREET') from '239W 14TH STREET, SUITE DV7' or from GeoSearch's
    label '239 WEST 14 STREET, New York, NY, USA'; None when it does not start with a
    house number (a PO box, a building's name)."""
    s = str(text or "").upper().split(",")[0].replace("'", "")
    s = s.replace("#", " UNIT ").replace(".", " ")             # "#1003" is a unit
    s = re.sub(r"^(\d+)([NSEW])\s+(?=\d)", r"\1 \2 ", s)       # 239W 14TH -> 239 W 14TH
    s = re.sub(r"\b([NSEW])(\d)", r"\1 \2", s)                 # E104TH -> E 104TH
    s = re.sub(r"\b(\d+)(ST|ND|RD|TH)\b", r"\1", s)            # 72ND -> 72
    t = s.split()
    if not t or not _HOUSE.match(t[0]):
        return None
    words = t[1:]
    out: list = []
    for i, w in enumerate(words):
        if w in UNIT_WORDS or (out and out[-1] in STREET_TYPES and re.fullmatch(r"\d+[A-Z]?", w)):
            break                                              # "… STREET 22", "… SUITE 701"
        if w == "ST" and i == 0 and len(words) > 1:
            w = "SAINT"                                        # ST NICHOLAS AVENUE
        else:
            w = SUFFIX.get(w) or (NAME_WORDS.get(w, w) if i > 0 else w)
            if i == 0 or (i == len(words) - 1 and out[-1] not in STREET_TYPES):
                w = DIRECTIONS.get(w, w)                       # W 50 ST; CROTONA PARK E
        out.append(w)
        if w in STREET_TYPES and (i > 0 or w == "BROADWAY"):
            break                                              # whatever follows is a unit
    return (t[0], " ".join(out)) if out else None


def same_address(award_address, label) -> bool:
    a, b = street_address(award_address), street_address(label)
    return bool(a and b and a == b)


def zip_borough(zip_) -> str:
    """The borough a NYC ZIP is in, by its first three digits ('' outside the city)."""
    z = str(zip_ or "")[:3]
    return {"100": "1", "101": "1", "102": "1", "104": "2", "112": "3", "103": "5",
            "110": "4", "111": "4", "113": "4", "114": "4", "116": "4"}.get(z, "")


def geocode_placed(row: dict, min_confidence: float = 0.8) -> tuple:
    """(placed, reason) for one answer in api/seed/discretionary_geocodes.csv. THE rule: the
    geocoder script writes `accepted` with it and the loader re-applies it, so a CSV written
    under an older rule cannot place an award."""
    if not row.get("bbl"):
        return False, "no tax lot" if row.get("label") else "no result"
    try:
        conf = float(row.get("confidence") or 0)
    except ValueError:
        conf = 0.0
    if conf < min_confidence:
        return False, f"confidence {row.get('confidence')}"
    if not same_address(row.get("address"), row.get("label")):
        return False, "not the award's address"
    z, rz = str(row.get("zip") or "")[:5], str(row.get("result_zip") or "")[:5]
    if z and rz and z != rz:
        # The same street address under another ZIP: a mistyped ZIP ("2214 BATH AVENUE" filed
        # under 11244, in 11214) only within one borough; 100 Broadway is in two boroughs.
        if not zip_borough(z) or zip_borough(z) != zip_borough(rz):
            return False, f"zip {rz} is not {z}"
        return True, "ok (zip on the award differs; same street address)"
    return True, "ok"


def address_key(address, postal_code) -> tuple:
    """The geocode cache's key: the same folding scripts/geocode-discretionary.py writes."""
    return " ".join((address or "").upper().split()), (postal_code or "")[:5]


def three_digit_cb(borough, board, comd_id=None) -> str:
    """'104' from the City's own three-digit code, else borough + the board number."""
    c = str(comd_id or "").strip()
    if len(c) == 3 and c.isdigit():
        return c
    b = str(board or "").strip()
    if len(b) == 3 and b.isdigit():
        return b
    digit = BOROUGH_DIGIT.get(str(borough or "").strip().upper())
    if digit and b.isdigit() and 0 < int(b) < 100:
        return f"{digit}{int(b):02d}"
    return ""


def city_geography(od: dict) -> dict:
    """The City's own geography for an award (a row of nyccouncildiscretionaryfunding)."""
    g = {c: (od.get(c) or "") for c in GEO_COLUMNS}
    g["Community Board"] = three_digit_cb(od.get("Borough"), od.get("Community Board"), od.get("wegov-comd-id"))
    cd = str(od.get("Council District") or od.get("wegov-cd-id") or "").strip()
    g["Council District"] = str(int(cd)) if cd.isdigit() else ""
    return g


def geocoded_geography(geo: dict, lot: dict | None) -> dict:
    """An accepted geocode (the cache row) and its tax lot in PLUTO (borough, cd, council)."""
    g = dict.fromkeys(GEO_COLUMNS, "")
    g.update({"Latitude": str(geo.get("latitude") or ""), "Longitude": str(geo.get("longitude") or ""),
              "BBL": str(geo.get("bbl") or "")})
    if lot:
        g["Borough"] = BOROUGHS.get(str(lot.get("borough") or "").upper(), "")
        cd = str(lot.get("cd") or "").strip()
        g["Community Board"] = cd if len(cd) == 3 and cd.isdigit() else ""
        cc = str(lot.get("council") or "").strip()
        g["Council District"] = str(int(cc)) if cc.isdigit() else ""
    return g


def agency_org(agency_code, mapping: dict) -> str:
    code = str(agency_code or "").strip().upper()
    return AGENCY_FIXES.get(code) or mapping.get(code, "")


def public_row(award: dict, geography: dict | None, source: str, mapping: dict, names: dict) -> tuple:
    """One award as a row of the public table (COLUMNS order). `award` is a BetaNYC
    disclosure row; `geography` from city_geography/geocoded_geography, or None."""
    g = geography or dict.fromkeys(GEO_COLUMNS, "")
    org = agency_org(award.get("agency"), mapping)
    try:
        amount = f"{float(award.get('amount') or 0):.2f}"
    except ValueError:
        amount = ""
    vals = {
        "MOCS ID": award.get("mocs_id") or award.get("od_mocs_id") or "",
        "Fiscal Year": str(award.get("fiscal_year") or ""), "Source": award.get("source") or "",
        "Council Member": award.get("council_member") or "",
        "Legal Name of Organization": award.get("legal_name") or "", "EIN": award.get("ein") or "",
        "Status": award.get("status") or "", "Amount ($)": amount, "Agency": award.get("agency") or "",
        "Program Name": award.get("program_name") or "", "Address": award.get("address1") or "",
        "Address 2 (optional)": award.get("address2") or "", "City": award.get("city") or "",
        "State": award.get("state") or "", "Postcode": award.get("postal_code") or "",
        "Purpose of Funds": award.get("purpose") or "", "Fiscal Conduit Name": award.get("fiscal_conduit") or "",
        "FC EIN": award.get("fiscal_conduit_ein") or "",
        "wegov-org-name": names.get(org, "") if org else "", "wegov-org-id": org,
        "Geography Source": source if geography else "", "council_member_id": award.get("council_member_id") or "",
        **g,
    }
    if vals["Council District"] and not vals.get("wegov-cd-id"):
        vals["wegov-cd-id"] = vals["Council District"]
    if vals["Community Board"] and not vals.get("wegov-comd-id"):
        vals["wegov-comd-id"] = vals["Community Board"]
    return tuple(vals.get(c, "") or None for c in COLUMNS)
