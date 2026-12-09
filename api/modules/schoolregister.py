"""Databook's school register: one row per CURRENT school (DBN), placed on its building (owner, 2026-11-30).

Replaces `schoollocations` (DOE School Locations, NYC Open Data wg9x-4ke6) as the school pages' source. That
file stopped with the 2019-20 school year: its principals, grades and statuses are 2019's, and every school
opened since is missing from it. No single current City file has a school's code AND its address, so the
register joins three (docs/FOLLOWING-EXPANSION-PLAN.md §6c):

  1. WHICH SCHOOLS: DOE School Quality Reports (dnpx-dfnc), its newest report year. A school with a report
     that year is a current school. Gives the DBN, name and DOE's report type (Elementary, Middle, K-8, High
     School, Transfer, D75, Early Childhood).
  2. WHICH BUILDING: DOE Building Space Usage (wavz-fkw8, SCA), its newest snapshot. Each room names the
     organisation (the school's location code, the DBN without its district) and the building. A school in
     several buildings is placed at the one where it has the most rooms; all are kept.
  3. WHERE: the Facilities Database (ji82-xba5, DCP), its `doe_lcgms` rows (public and charter K-12 schools):
     address, BIN, BBL, point, school district and seats. It carries NO school code, so a school is matched
     to a FacDB row AT ITS BUILDING by name (the building's BIN or BBL from SCA's own files: Active Projects
     8586-3zfm, Application for State Aid 8gpu-s594, and the 2019-20 locations file, whose BUILDING
     addresses have not moved: modules/scamap.SOURCES). A school no building places (most are charter
     schools in private space) is matched by name alone within its borough, only when the name is
     near-identical and no second row is as close.

⚠ A school is never matched to two FacDB rows nor a FacDB row to two schools: the pairs are assigned best
first, each side once (`match`). ⚠ An unplaced school stays in the register with its reason; nothing is
dropped silently, and the page says it has no address rather than guessing one.
⚠ NO CURRENT SOURCE NAMES A PRINCIPAL, and grades are not published per school any more (FacDB's type and
the Quality Report's school type stand in). The pages say so instead of showing 2019's.
"""
from __future__ import annotations

import collections
import re

try:   # the real module in the api; tests load this file by path and set `scamap` themselves
    from modules import scamap
except ImportError:  # pragma: no cover
    scamap = None

TABLE = "school_register"

QUALITY_REPORTS = ("quality_reports", "dnpx-dfnc")
SPACE_USAGE = ("space_usage", "wavz-fkw8")
FACDB = ("facdb", "ji82-xba5")
FACDB_DATASOURCE = "doe_lcgms"

SOURCE_LABELS = {
    "quality_reports": "DOE School Quality Reports (dnpx-dfnc)",
    "space_usage": "DOE Building Space Usage (wavz-fkw8)",
    "facdb": "DCP Facilities Database (ji82-xba5), its DOE LCGMS rows",
}

# How a school got its place, best first. NULL: not placed.
PLACE_FACDB_BUILDING = "facdb_building"   # the FacDB row at its building, by name
PLACE_FACDB_NAME = "facdb_name"           # no building placed it: the FacDB row by name in its borough
PLACE_BUILDING = "building"               # its building's address and point (SCA files), no FacDB row
PLACE_LABELS = {
    PLACE_FACDB_BUILDING: "the Facilities Database's entry at its building",
    PLACE_FACDB_NAME: "the Facilities Database's entry of the same name",
    PLACE_BUILDING: "its building's address in the School Construction Authority's files",
}

# Why a school is not placed.
UNPLACED_NO_BUILDING = "no_building"        # Space Usage puts it in no building, and no FacDB name matches
UNPLACED_BUILDING_UNLOCATED = "building_unlocated"   # its building is in no SCA file with an address

BOROUGHS = {"M": "Manhattan", "X": "Bronx", "K": "Brooklyn", "Q": "Queens", "R": "Staten Island"}
BORO_CODE = {"M": "1", "X": "2", "K": "3", "Q": "4", "R": "5"}

CHARTER_DISTRICT = 84

_DBN = re.compile(r"^(\d{2})([MXKQR])([0-9A-Z]{3})$")

# Name matching, measured 2026-11-30 by reading every pair under 0.8. At a building a pair needs BUILDING_MIN
# or a shared school number ("P.S. 199 Jessie Isador Straus" = "P.S. 199 JESSE ISIDOR STRAUS", 0.43); under
# it the two were other schools sharing the building ("Life Academy HS for Film and Music" against "...for
# Business and Technology"). A name-only pair needs NAME_MIN and a clear lead over the school's next
# candidate ("Excellence" against "Excellence 2" is a tie, and neither is taken).
BUILDING_MIN = 0.5
NAME_MIN = 0.75
_STOP = frozenset("THE OF AND FOR AT A AN IN ON SCHOOL SCHOOLS".split())
_ABBREV = [(re.compile(p), r) for p, r in (
    (r"\bP\.\s*S\.?", " PS "), (r"\bI\.\s*S\.?", " IS "), (r"\bM\.\s*S\.?", " MS "),
    (r"\bJ\.\s*H\.\s*S\.?", " JHS "), (r"\bH\.\s*S\.?", " HS "), (r"\bPUBLIC SCHOOL\b", " PS "),
    (r"\bINTERMEDIATE SCHOOL\b", " IS "), (r"\bMIDDLE SCHOOL\b", " MS "), (r"\bHIGH SCHOOL\b", " HS "),
    (r"&", " AND "), (r"\bACAD\b", " ACADEMY "), (r"\bCHTR\b", " CHARTER "), (r"\bSCH\b", " SCHOOL "),
)]


def parse_dbn(v) -> tuple | None:
    """'13K430' -> (13, 'K', 'K430'); anything else None."""
    m = _DBN.match(str(v or "").strip().upper())
    if not m:
        return None
    return int(m.group(1)), m.group(2), m.group(2) + m.group(3)


def tokens(name) -> frozenset:
    s = " " + str(name or "").upper() + " "
    for rx, rep in _ABBREV:
        s = rx.sub(rep, s)
    out = set()
    for t in re.findall(r"[A-Z0-9]+", s):
        if t.isdigit():
            t = t.lstrip("0") or "0"
        elif len(t) > 3 and t.endswith("S") and not t.endswith("SS"):
            t = t[:-1]
        if t not in _STOP:
            out.add(t)
    return frozenset(out)


def _numbers(name) -> set:
    return {t for t in tokens(name) if t.isdigit()}


def similarity(a, b) -> float:
    """Jaccard over name tokens (abbreviations and leading zeros folded), 0..1. Two names that each carry a
    school NUMBER and disagree on it score 0: P.S. 46 is never P.S. 146."""
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    na, nb = {t for t in ta if t.isdigit()}, {t for t in tb if t.isdigit()}
    if na and nb and not (na & nb):
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _clean(v):
    s = str(v or "").strip()
    return s or None


def _intish(v):
    try:
        return int(float(str(v).strip()))
    except (TypeError, ValueError):
        return None


def _id(v):
    """A BIN or BBL as digits ('2028570001.0' -> '2028570001'); placeholders (1000000, 0) are None."""
    s = str(v or "").strip().split(".")[0]
    if not s.isdigit() or set(s[1:]) <= {"0"}:
        return None
    return s


def current_schools(rows: list) -> tuple[dict, str | None]:
    """{dbn: {name, report_type, school_type}} for Quality Report rows of the NEWEST report year, and that
    year. Rows are any shape with dbn, school_name, report_type, school_type, report_year."""
    years = [str(r.get("report_year") or "").strip() for r in rows]
    year = max((y for y in years if y.isdigit()), default=None)
    out = {}
    for r in rows:
        if str(r.get("report_year") or "").strip() != year:
            continue
        p = parse_dbn(r.get("dbn"))
        if not p:
            continue
        dbn = str(r["dbn"]).strip().upper()
        s = out.setdefault(dbn, {"name": None, "report_type": None, "school_type": None})
        # one school can have a report per type (an EMS and an HS report for a 6-12): keep the longest name
        # and every type
        name = _clean(r.get("school_name"))
        if name and len(name) > len(s["name"] or ""):
            s["name"] = name
        for k in ("report_type", "school_type"):
            v = _clean(r.get(k))
            if v and v not in (s[k] or "").split(", "):
                s[k] = ", ".join(sorted((x for x in (s[k], v) if x), key=_type_order))
    return out, year


_TYPE_ORDER = ["EC", "K-1", "K-2", "K-3", "EMS", "Elementary", "K-8", "Middle", "HS", "High School", "HST",
               "High School Transfer", "D75"]


def _type_order(t):
    parts = t.split(", ")
    return min((_TYPE_ORDER.index(p) if p in _TYPE_ORDER else 99) for p in parts), t


def buildings_by_org(rows: list) -> tuple[dict, str | None]:
    """{location_code: [(bldg, rooms), ...] most rooms first} from Space Usage rows of its NEWEST snapshot
    (`data_as_of`), and that date. Rows: bldg_id, org_code, data_as_of, rooms (a room count, default 1)."""
    snap = max((str(r.get("data_as_of") or "")[:10] for r in rows), default=None) or None
    by = collections.defaultdict(collections.Counter)
    for r in rows:
        if (str(r.get("data_as_of") or "")[:10] or None) != snap:
            continue
        org, b = _clean(r.get("org_code")), _clean(r.get("bldg_id"))
        if not org or not b:
            continue
        by[org.upper()][b.upper()] += _intish(r.get("rooms")) or 1
    return {o: sorted(c.items(), key=lambda kv: (-kv[1], kv[0])) for o, c in by.items()}, snap


def building_places(rows_by_source: dict, sources: list) -> dict:
    """{bldg: {bin, bbl, lng, lat, address, source}}: SCA's building codes with an address, the first source
    in `sources` (scamap.SOURCES' order) that places a code winning. A source's rows carry its own code and
    address fields plus latitude, longitude and, where it has them, bin and bbl (the 2019 file: its
    `borough_block_lot`)."""
    out = {}
    for key, _sid, code_f, addr_f in sources:
        for r in rows_by_source.get(key, []):
            code = scamap.building_code(r.get(code_f))
            if not code or code in out:
                continue
            pt = scamap.point(r.get("longitude"), r.get("latitude"))
            addr = _clean(r.get(addr_f))
            if not pt or not addr:
                continue
            out[code] = {"bin": _id(r.get("bin")), "bbl": _id(r.get("bbl") or r.get("borough_block_lot")),
                         "lng": pt[0], "lat": pt[1], "address": addr, "source": key}
    return out


def facdb_rows(rows: list) -> list:
    """FacDB's doe_lcgms rows, cleaned: uid, name, address, zipcode, bin, bbl, lng, lat, borocode, schooldist,
    seats, factype, nta2020, cd, council. Rows without a uid are dropped (none measured)."""
    out = []
    for r in rows:
        uid = _clean(r.get("uid"))
        if not uid or (r.get("datasource") and r.get("datasource") != FACDB_DATASOURCE):
            continue
        pt = scamap.point(r.get("longitude"), r.get("latitude"))
        out.append({
            "uid": uid, "name": _clean(r.get("facname")), "address": _clean(r.get("address")),
            "zipcode": _clean(r.get("zipcode")), "bin": _id(r.get("bin")), "bbl": _id(r.get("bbl")),
            "lng": pt[0] if pt else None, "lat": pt[1] if pt else None,
            "borocode": _clean(r.get("borocode")), "schooldist": _intish(r.get("schooldist")),
            "seats": _intish(r.get("capacity")) or None, "factype": _clean(r.get("factype")),
            "nta2020": _clean(r.get("nta2020")), "cd": _intish(r.get("cd")), "council": _intish(r.get("council")),
        })
    return out


def match(schools: dict, org_bldgs: dict, places: dict, facdb: list) -> tuple[list, dict]:
    """The register's rows (one per DBN in `schools`) and the counts behind them.

    Pairs (school, FacDB row) are scored, then assigned best first so each side is used once:
      * at the building: a FacDB row whose BIN or BBL is one of the school's buildings', scored by name
        (>= BUILDING_MIN, or sharing a school number), with +1 so any building pair beats any name-only pair;
      * by name: a FacDB row in the school's borough scoring >= NAME_MIN, only for a school whose best name
        candidate leads its second (a tie is two schools of one name: neither is taken).
    A school left without a FacDB row is placed at its primary building when an SCA file locates it.
    """
    by_bin, by_bbl, by_boro = (collections.defaultdict(list) for _ in range(3))
    for f in facdb:
        if f["bin"]:
            by_bin[f["bin"]].append(f)
        if f["bbl"]:
            by_bbl[f["bbl"]].append(f)
        by_boro[f["borocode"]].append(f)

    pairs = []
    for dbn, s in schools.items():
        _dist, letter, code = parse_dbn(dbn)
        seen = set()
        for b, _rooms in org_bldgs.get(code, []):
            g = places.get(b)
            if not g:
                continue
            for f in by_bin.get(g["bin"] or "-", []) + by_bbl.get(g["bbl"] or "-", []):
                if f["uid"] in seen:
                    continue
                seen.add(f["uid"])
                sc = similarity(s["name"], f["name"])
                if sc >= BUILDING_MIN or (sc > 0 and _numbers(s["name"]) & _numbers(f["name"])):
                    pairs.append((1 + sc, dbn, f["uid"], PLACE_FACDB_BUILDING))
        named = sorted(((similarity(s["name"], f["name"]), f["uid"]) for f in by_boro.get(BORO_CODE[letter], [])),
                       reverse=True)
        if named and named[0][0] >= NAME_MIN and (len(named) == 1 or named[1][0] < named[0][0]):
            pairs.append((named[0][0], dbn, named[0][1], PLACE_FACDB_NAME))

    pairs.sort(key=lambda p: (-p[0], p[1], p[2]))
    got, used = {}, set()
    for _sc, dbn, uid, how in pairs:
        if dbn in got or uid in used:
            continue
        got[dbn] = (uid, how)
        used.add(uid)

    fac = {f["uid"]: f for f in facdb}
    rows, counts = [], collections.Counter()
    for dbn in sorted(schools):
        s = schools[dbn]
        district, letter, code = parse_dbn(dbn)
        blds = org_bldgs.get(code, [])
        primary = blds[0][0] if blds else None
        g = places.get(primary) if primary else None
        row = {
            "dbn": dbn, "location_code": code, "name": s["name"] or dbn,
            "report_type": s["report_type"], "school_type": s["school_type"], "level": level(s["school_type"]),
            "charter": district == CHARTER_DISTRICT, "district": district,
            "borough": BOROUGHS[letter], "bldg": primary,
            "bldgs": ",".join(b for b, _ in blds) or None,
            "facdb_uid": None, "facdb_name": None, "facdb_type": None, "seats": None,
            "address": None, "zipcode": None, "bin": None, "bbl": None, "lng": None, "lat": None,
            "nta2020": None, "cd": None, "council": None,
            "geo_district": str(district) if 1 <= district <= 32 else None,
            "place_source": None, "unplaced_reason": None,
        }
        if dbn in got:
            uid, how = got[dbn]
            f = fac[uid]
            row.update({"facdb_uid": uid, "facdb_name": f["name"], "facdb_type": f["factype"], "seats": f["seats"],
                        "address": f["address"], "zipcode": f["zipcode"], "bin": f["bin"], "bbl": f["bbl"],
                        "lng": f["lng"], "lat": f["lat"], "nta2020": f["nta2020"], "cd": f["cd"],
                        "council": f["council"], "place_source": how})
            if f["schooldist"]:
                row["geo_district"] = str(f["schooldist"])
            if f["lng"] is None and g:
                row.update({"lng": g["lng"], "lat": g["lat"]})
        elif g:
            row.update({"address": g["address"], "bin": g["bin"], "bbl": g["bbl"], "lng": g["lng"],
                        "lat": g["lat"], "place_source": PLACE_BUILDING})
        else:
            row["unplaced_reason"] = UNPLACED_BUILDING_UNLOCATED if primary else UNPLACED_NO_BUILDING
        counts[row["place_source"] or row["unplaced_reason"]] += 1
        rows.append(row)
    counts["schools"] = len(rows)
    counts["placed"] = sum(1 for r in rows if r["place_source"] and r["lng"] is not None)
    counts["with_facdb"] = sum(1 for r in rows if r["facdb_uid"])
    counts["facdb_rows"] = len(facdb)
    counts["facdb_unmatched"] = len(facdb) - len(used)
    return rows, dict(counts)


# ⚠ `geo_district` is TEXT, a bare number ('1'..'32'): the district pages' generic table endpoint binds the
# URL's id as text (main.py DISTRICT_COLUMNS). It is the GEOGRAPHIC district where the school sits (FacDB's),
# which for a charter (DBN district 84) or a District 75 school differs from `district`, the DBN's.
COLUMNS = [
    ("dbn", "text PRIMARY KEY"), ("location_code", "text NOT NULL UNIQUE"), ("name", "text NOT NULL"),
    ("report_type", "text"), ("school_type", "text"), ("level", "text"), ("charter", "boolean NOT NULL"),
    ("district", "integer NOT NULL"), ("geo_district", "text"), ("borough", "text NOT NULL"),
    ("bldg", "text"), ("bldgs", "text"),
    ("facdb_uid", "text UNIQUE"), ("facdb_name", "text"), ("facdb_type", "text"), ("seats", "integer"),
    ("address", "text"), ("zipcode", "text"), ("bin", "text"), ("bbl", "text"),
    ("lng", "double precision"), ("lat", "double precision"),
    ("nta2020", "text"), ("cd", "integer"), ("council", "integer"),
    ("place_source", "text"), ("unplaced_reason", "text"),
]
# What the register was built from, stamped on every row (one build = one set of sources).
META_COLUMNS = [("report_year", "text NOT NULL"), ("space_as_of", "date"), ("built_at", "timestamptz NOT NULL DEFAULT now()")]


def create_sql(table: str) -> str:
    cols = ",\n    ".join(f"{n} {t}" for n, t in COLUMNS + META_COLUMNS)
    return f"CREATE TABLE {table} (\n    {cols}\n)"


# ── schools no longer listed (owner, 2026-11-30: a page, never a 404) ──────────────────────────────────────
#
# A school page's URL is its location code. When a code leaves the register (the school closed, merged, or
# had no Quality Report this year) its page still answers, from `school_register_former`: its last name and
# DBN, and the last list it was on. Built by the same job, from two places:
#   * the 2019-20 School Locations file (wg9x-4ke6): every code it lists that the register does not, with its
#     2019-20 status (Open, Closed, "Initiated, never opened") — the pages those URLs used to show;
#   * the register itself: a school in the PREVIOUS build that is not in this one, with its last report year.
#     So a school that closes after today keeps a page too. A former row is carried from build to build, and
#     leaves the table only if its code returns to the register.
# ⚠ Nothing here says a school CLOSED: the City publishes no closure list. The page says the school is not on
# DOE's current list, and since when.
FORMER_TABLE = "school_register_former"
FORMER_LOCATIONS_2019 = "locations_2019"
FORMER_REGISTER = "register"
FORMER_COLUMNS = [
    ("location_code", "text PRIMARY KEY"), ("dbn", "text"), ("name", "text NOT NULL"),
    ("last_listed", "text NOT NULL"),    # a school year, '2019-20' or a register year such as '2024-25'
    ("source", "text NOT NULL"),         # FORMER_LOCATIONS_2019 | FORMER_REGISTER
    ("status_2019", "text"),             # the 2019-20 file's own status, for its rows only
]


def former(current_codes, locations_2019: list, old_register: list, old_former: list) -> list:
    """The no-longer-listed rows, one per location code not in `current_codes`.

    `locations_2019`: the 2019-20 file's rows (location_code, system_code, location_name, status_descriptions,
    fiscal_year). `old_register`: the previous build's rows (location_code, dbn, name, report_year).
    `old_former`: the previous build's former rows. Newest knowledge wins: the previous register, then a
    previous former row, then the 2019-20 file."""
    current = {str(c).strip().upper() for c in current_codes}
    out = {}
    for r in locations_2019:
        code = str(r.get("location_code") or "").strip().upper()
        name = _clean(r.get("location_name"))
        if not code or not name or code in current or code in out:
            continue
        out[code] = {"location_code": code, "dbn": _clean(r.get("system_code")), "name": name,
                     "last_listed": year_label(r.get("fiscal_year")) or "2019-20",
                     "source": FORMER_LOCATIONS_2019, "status_2019": _clean(r.get("status_descriptions"))}
    for r in old_former:
        code = str(r.get("location_code") or "").strip().upper()
        if code and code not in current:
            out[code] = {k: r.get(k) for k, _t in FORMER_COLUMNS} | {"location_code": code}
    for r in old_register:
        code = str(r.get("location_code") or "").strip().upper()
        if code and code not in current and _clean(r.get("name")):
            prev = out.get(code, {})
            out[code] = {"location_code": code, "dbn": _clean(r.get("dbn")), "name": _clean(r.get("name")),
                         "last_listed": year_label(r.get("report_year")) or str(r.get("report_year")),
                         "source": FORMER_REGISTER, "status_2019": prev.get("status_2019")}
    return [out[c] for c in sorted(out)]


def former_create_sql(table: str) -> str:
    cols = ",\n    ".join(f"{n} {t}" for n, t in FORMER_COLUMNS + [("built_at", "timestamptz NOT NULL DEFAULT now()")])
    return f"CREATE TABLE {table} (\n    {cols}\n)"


# ── readers ──────────────────────────────────────────────────────────────────────────────────────────────

def year_label(report_year) -> str | None:
    """A Quality Report's report year is the school year it reports on, ending in that year: '2025' ->
    '2024-25'."""
    try:
        y = int(str(report_year).strip())
    except (TypeError, ValueError):
        return None
    if not 2000 <= y <= 2100:
        return None
    return f"{y - 1}-{str(y)[-2:]}"


# A school's level, from its Quality Report type(s). A 6-12 or K-12 school has two reports (EMS and HS),
# so its types arrive joined ("Middle, High School"). The keys are what the Schools map filters on
# (MapPage::SCHOOL_LEVELS); measured 2026-11-30, report year 2025.
LEVELS = {
    "Elementary": "Elementary", "Middle": "Middle", "K-8": "K-8", "High School": "High school",
    "Middle, High School": "Secondary (6-12)", "K-8, High School": "K-12",
    "Elementary, High School": "K-12", "Elementary, Middle": "K-8", "Elementary, Middle, High School": "K-12",
    "High School Transfer": "Transfer high school", "D75": "Special education (District 75)",
    "K-1": "Early childhood", "K-2": "Early childhood", "K-3": "Early childhood",
}


def level(school_type) -> str | None:
    """The register's school type(s) as one level ('Middle, High School' -> 'Secondary (6-12)'); an
    unknown combination keeps DOE's own words."""
    t = str(school_type or "").strip()
    if not t:
        return None
    return LEVELS.get(t, t)


def school_sql(where: str = "TRUE") -> str:
    """The register's rows a page reads, with `managed` (DOE or Charter) spelled for readers."""
    return (f"SELECT r.*, CASE WHEN r.charter THEN 'Charter' ELSE 'DOE' END AS managed "
            f"FROM {TABLE} r WHERE {where}")
