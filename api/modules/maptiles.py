"""The /map's own vector tiles (owner, 2026-11-12; handoffs/MAP-NAV-OPTIONS-2026-11.md, option B step 2).

Building footprints and tax lots, drawn from NYC Open Data and built into PMTiles
files that nginx serves as static files (range requests, no tile server), plus an
NYC extract of the Protomaps basemap, so the map depends on no tile host. This
replaces the map1 stack's Martin + PostGIS, which nothing refreshed (its footprint
file was dated 2026-02-25 when measured on 2026-11-12).

Two steps, two containers (scripts/map-tiles-refresh.sh, monthly):
  1. build_map_tiles.py (the api image: its Socrata client, page manifests, raw
     archive) pages each dataset's GEOMETRY into newline-delimited GeoJSON under
     `<dir>/.stage/`, checked against the source's own count;
  2. map-tiles/build.sh (the `map-tiles` tools image: tippecanoe, pmtiles) turns
     them into `<layer>-<stamp>.pmtiles`, cuts the basemap, fetches the basemap's
     fonts and sprites, and swaps `current.json`, the ONE file the page reads to
     find the rest.

Every file but current.json carries its build stamp in its name, so the edge may
cache it for good; current.json is the only short-lived thing.

The 16 BOUNDARY sets (2026-11-18) are tiled too, ONE FILE PER SET (`boundary-<code>-<stamp>`),
so /map reads only the tiles on screen of only the sets switched on, instead of each whole
file (election districts were 6 MB, 1.35 MB gzipped). One file holding all 16 made every
tile carry every set: the default view (community districts) then downloaded the election
districts and tracts too (measured 617 KB against 145 KB, 2026-11-18). Their source is Databook's own committed files (app/public/data, read from
nginx, modules/districtgeo), never the City's: the district pages draw those same files, so
a shape and its page always agree. Each tiled shape carries only BOUNDARY_PROPS, and an
index of every shape's bounding box lets "View on map" (?focus=) fit the map to one shape
without downloading the set.
"""
from __future__ import annotations

import json
import os
import re

# A GeoJSON page is far heavier than a row page (a footprint is ~1 KB of coordinates).
PAGE = 20_000

DATASETS = {
    # Building footprints, one per building (BIN). Updated by DoITT weekly-ish.
    "buildings": {
        "id": "5zhs-2jue",
        "key": "bin",
        "properties": ["bin", "base_bbl", "height_roof", "construction_year"],
    },
    # DOF Digital Tax Map lots, one per tax lot (BBL). MapPLUTO's own geometry is a
    # City Planning download, not an Open Data dataset (f888-ni5f is only a link).
    "lots": {
        "id": "i38t-6if2",
        "key": "bbl",
        "properties": ["bbl"],
    },
}

# The heat layers (owner, 2026-11-12): a count per tax lot, aggregated by Socrata (`$group=bbl`, paged
# by bbl), placed at the lot's point from Databook's PLUTO copy. NOT api2's /heatmap, which counts
# every HPD record ever (open and closed, all years), keeps only its top 50,000 lots, and averages
# every complaint with no BBL into one point in Queens (33,071 of them, measured 2026-11-12).
HEAT = {
    "hpd_open_violations": {
        "id": "wvxf-dwi5", "label": "Open HPD violations",
        "count": "count(*)", "where": "violationstatus='Open'",
    },
    "hpd_complaints_12m": {
        "id": "ygpa-z7cr", "label": "HPD complaints in the last 12 months",
        "count": "count(distinct complaint_id)", "where": "received_date >= '{since}'",
    },
}
HEAT_PAGE = 50_000


def heat_where(key: str, today=None) -> str:
    """The layer's filter; a window ends at the build date ('{since}' = a year before it)."""
    import datetime
    today = today or datetime.date.today()
    since = today.replace(year=today.year - 1) if not (today.month == 2 and today.day == 29) else today.replace(year=today.year - 1, day=28)
    return HEAT[key]["where"].format(since=since.isoformat())


# PLUTO's land use codes kept on a lot (its labels and colours: the app's MapPage::LAND_USE).
LAND_USE = {f"{n:02d}" for n in range(1, 12)}

# The basemap: an NYC extract of the daily Protomaps planet build.
BASEMAP_BBOX = "-74.30,40.47,-73.65,40.95"
BASEMAP_MAXZOOM = 15
FONTS = ["Noto Sans Regular", "Noto Sans Medium", "Noto Sans Italic"]


# What a tiled boundary shape carries: the id its page and ?focus= take, and the name a reader
# knows (modules/districtgeo's shape_id and label, so /map names a shape as its page does).
BOUNDARY_PROPS = ("district_id", "district_name")
# z8 shows the whole city; past z14 MapLibre overzooms (a z14 tile's grid is under a metre).
BOUNDARY_MINZOOM, BOUNDARY_MAXZOOM = 8, 14


def bbox(geom: dict) -> list | None:
    """[west, south, east, north] of a GeoJSON geometry, to 5 decimals (about a metre), or None."""
    xs, ys = [], []

    def walk(c):
        if isinstance(c, (list, tuple)) and c and isinstance(c[0], (int, float)):
            xs.append(float(c[0]))
            ys.append(float(c[1]))
        elif isinstance(c, (list, tuple)):
            for x in c:
                walk(x)
    if geom.get("type") == "GeometryCollection":
        for g in geom.get("geometries") or []:
            walk(g.get("coordinates"))
    else:
        walk(geom.get("coordinates"))
    if not xs:
        return None
    return [round(min(xs), 5), round(min(ys), 5), round(max(xs), 5), round(max(ys), 5)]


def merge_bbox(a: list | None, b: list | None) -> list | None:
    """One shape split across features (a multipolygon written as several) is one box."""
    if not a or not b:
        return a or b
    return [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]


# ── one label point per district (2026-11-18): /map names each shape once, inside it ─────────────────
# A polygon's centroid can fall outside it (a crescent, a ring of piers); a label goes at its POLE OF
# INACCESSIBILITY, the inside point farthest from every edge (Mapbox's polylabel, here because the api
# image carries no geometry library). A district split across several polygons is labelled on its
# largest. Distances are planar, with longitude scaled by cos(latitude), which at NYC's size is exact
# enough to place a label.

def _ring_area(r):
    return sum(r[i][0] * r[i + 1][1] - r[i + 1][0] * r[i][1] for i in range(len(r) - 1)) / 2


def _seg_dist2(px, py, a, b):
    x, y, dx, dy = a[0], a[1], b[0] - a[0], b[1] - a[1]
    if dx or dy:
        t = ((px - x) * dx + (py - y) * dy) / (dx * dx + dy * dy)
        if t > 1:
            x, y = b
        elif t > 0:
            x, y = x + dx * t, y + dy * t
    return (px - x) ** 2 + (py - y) ** 2


def _signed_dist(px, py, rings):
    inside, best = False, float("inf")
    for r in rings:
        for i in range(len(r) - 1):
            a, b = r[i], r[i + 1]
            if (a[1] > py) != (b[1] > py) and px < (b[0] - a[0]) * (py - a[1]) / (b[1] - a[1]) + a[0]:
                inside = not inside
            best = min(best, _seg_dist2(px, py, a, b))
    return (1 if inside else -1) * best ** 0.5


def polylabel(rings: list, cells: int = 400) -> list:
    """[lng, lat] of the inside point of a polygon (outer ring, then holes) farthest from its edges."""
    import heapq
    import math
    k = math.cos(math.radians(sum(p[1] for p in rings[0]) / len(rings[0])))
    rr = [[(p[0] * k, p[1]) for p in r] for r in rings]
    xs, ys = [p[0] for p in rr[0]], [p[1] for p in rr[0]]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    size = min(w, h)
    if size == 0:
        return [round(rings[0][0][0], 6), round(rings[0][0][1], 6)]
    precision = max(w, h) / cells
    q, n = [], 0

    def push(x, y, half):
        nonlocal n
        d = _signed_dist(x, y, rr)
        n += 1
        heapq.heappush(q, (-(d + half * math.sqrt(2)), n, x, y, half, d))
    half = size / 2
    x = min(xs)
    while x < max(xs):
        y = min(ys)
        while y < max(ys):
            push(x + half, y + half, half)
            y += size
        x += size
    # the area-weighted centroid is a good first guess; the box centre the fallback
    a2 = cx = cy = 0.0
    o = rr[0]
    for i in range(len(o) - 1):
        f = o[i][0] * o[i + 1][1] - o[i + 1][0] * o[i][1]
        cx, cy, a2 = cx + (o[i][0] + o[i + 1][0]) * f, cy + (o[i][1] + o[i + 1][1]) * f, a2 + f * 3
    best = (cx / a2, cy / a2) if a2 else (min(xs) + w / 2, min(ys) + h / 2)
    best_d = _signed_dist(best[0], best[1], rr)
    bx = (min(xs) + w / 2, min(ys) + h / 2)
    if _signed_dist(*bx, rr) > best_d:
        best, best_d = bx, _signed_dist(*bx, rr)
    while q:
        neg_max, _, x, y, half, d = heapq.heappop(q)
        if d > best_d:
            best, best_d = (x, y), d
        if -neg_max - best_d <= precision:
            continue
        half /= 2
        for dx in (-half, half):
            for dy in (-half, half):
                push(x + dx, y + dy, half)
    return [round(best[0] / k, 6), round(best[1], 6)]


def label_point(polygons: list) -> list | None:
    """The label point of a district drawn as several polygons (each [outer, holes...]): its largest."""
    polys = [p for p in polygons if p and len(p[0]) >= 4]
    if not polys:
        return None
    return polylabel(max(polys, key=lambda p: abs(_ring_area(p[0]))))


def polygons_of(geom: dict) -> list:
    """Every polygon (outer ring, then holes) of a Polygon, MultiPolygon or GeometryCollection."""
    t = geom.get("type")
    if t == "Polygon":
        return [geom.get("coordinates") or []]
    if t == "MultiPolygon":
        return list(geom.get("coordinates") or [])
    if t == "GeometryCollection":
        return [p for g in geom.get("geometries") or [] for p in polygons_of(g)]
    return []


def label_stage_file(code: str, base: str | None = None) -> str:
    """One point per district, its name: /map's labels (a separate file, so build.sh's
    boundary-*.geojsonl glob never takes it for a set)."""
    return stage_file(f"label-{code}", base)


def boundary_stage_file(code: str, base: str | None = None) -> str:
    return stage_file(f"boundary-{code}", base)


def boundary_index_file(code: str, base: str | None = None) -> str:
    """{id: [w, s, e, n]} for one set: the ?focus= fit, read only by a link to one of its shapes."""
    return f"{base or tiles_dir()}/.stage/boundary-{code}.json"


# ── the Capital Planning map's overlays (step 3, owner 2026-11-18) ───────────────────────────────────
#
# What the City's Capital Planning Explorer drew beyond projects, rebuilt from the City's CURRENT files and
# tiled monthly with the rest: one file per GROUP (`<group>-<stamp>.pmtiles`), one tile layer per LAYER.
# A layer is fetched from NYC Open Data (Socrata, the shared client) or, where Open Data holds no current
# copy, from City Planning's own Carto account (planninglabs.carto.com, the one its ZoLa app reads): the
# zoning districts (Open Data's copy is from 2013) and the 2015 preliminary flood maps. Each keeps only the
# fields its click shows, renamed short. Traffic Analysis Zones and the explorer's "Study Context Areas"
# have no current City source and are left out (stated on the page).
CARTO_SQL = "https://planninglabs.carto.com/api/v2/sql"
# The Flood & resilience map's scenarios, in the publishers' own terms (docs/FLOOD-MAP-PLAN.md)
FLOOD_DECADES = (2030, 2050, 2080, 2100, 2150)
FLOOD_STORMS = (100, 500)
# ⚠ DEP publishes FOUR rain scenarios, but its "Limited flood (1.77 in/hr)" geodatabase stores that layer as an ESRI
# COMPRESSED table (.cdf), which GDAL cannot read (measured 2026-11-20: 0 rows; its other layer crashes GDAL). The
# page names it as published and not drawn. Each scenario's layer is read from ITS OWN geodatabase in the zip
# (`gdb`): asking GDAL for a layer a geodatabase does not hold crashes the process, so nothing is ever probed.
STORMWATER = {   # key -> (the geodatabase, the layer in it, how the page names it)
    "moderate": ("NYC_Stormwater_Flood_Map_Moderate_Flood_2_13_inches_per_hr_with_Current_Sea_Levels",
                 "NYC_Stormwater_Flood_Map_Moderate_Flood_2_13_inches_per_hr_with_Current_Sea_Levels",
                 "Moderate flood (2.13 in/hr), today's sea level"),
    "moderate2050": ("NYC_Stormwater_Flood_Map_Moderate_Flood_2_13_per_hr_with_2050_Sea_Level_Rise",
                     "NYC_Stormwater_Flood_Map_Moderate_Flood_2_13_per_hr_with_2050_Sea_Level_Rise",
                     "Moderate flood (2.13 in/hr), 2050 sea level"),
    "extreme2080": ("NYC_Stormwater_Flood_Map_Extreme_Flood_3_66_inches_per_hr_with_2080_Sea_Level_Rise",
                    "NYC_Stormwater_Flood_Map_Extreme_Flood_3_66_inches_per_hr_with_2080_Sea_Level_Rise",
                    "Extreme flood (3.66 in/hr), 2080 sea level"),
}
STORMWATER_UNREADABLE = "Limited flood (1.77 in/hr), today's sea level"
# A file dataset's zip, as Open Data's download link serves it
OPENDATA_FILE = "https://data.cityofnewyork.us/download/{id}/application%2Fx-zip-compressed"
NY_SOCRATA = "https://data.ny.gov/resource"
# The MTA's static GTFS, as its developer page links it (rrgtfsfeeds is the MTA's own bucket); PATH's, as the
# Port Authority publishes it through its feed vendor (Trillium), agency "Port Authority Trans-Hudson".
MTA_SUBWAY_GTFS = "https://rrgtfsfeeds.s3.amazonaws.com/gtfs_subway.zip"
MTA_BUS_GTFS = [f"https://rrgtfsfeeds.s3.amazonaws.com/gtfs_{b}.zip" for b in ("b", "bx", "m", "q", "si", "busco")]
PATH_GTFS = "http://data.trilliumtransit.com/gtfs/path-nj-us/path-nj-us.zip"
# The MTA's lines file names five services otherwise than its GTFS does (checked 2026-11-18 against the
# feed's own route names: Franklin Avenue Shuttle, 42 St Shuttle, Rockaway Park Shuttle, Staten Island Railway).
SUBWAY_SERVICE_ROUTE = {"SF": "FS", "ST": "GS", "SR": "H", "SIR": "SI", "5 Peak": "5"}
OVERLAYS = {
    # City Facilities map (owner, 2026-11-19): DCAS's list of the lots the City owns or leases, with who uses each
    # and how; the facilities themselves are City Planning's Facilities Database (routers/mapdata.py).
    # Buildings & Lots map (owner, 2026-11-19): every tax lot as a point with the facts the map filters and colours
    # by, from Databook's OWN PLUTO copy (modules/buildingcopies; the copy the building pages read), never Open Data
    # again. The counts beside the filters come from the same copy (routers/mapdata.py lots_stats).
    "lotfacts": {
        "label": "Tax lots (PLUTO)",
        "minzoom": 10,
        "layers": {
            "lotfacts": {"pluto": True, "geometry": "point",
                         "fields": {"bbl": "bbl", "address": "address", "yearbuilt": "year", "numfloors": "floors",
                                    "unitsres": "units", "unitstotal": "units_total", "landuse": "landuse",
                                    "zonedist1": "zone", "assesstot": "value", "ownertype": "owner",
                                    "bldgclass": "class", "bldgarea": "area", "lotarea": "lot_area"},
                         "source": "DCP: PLUTO, as Databook's building pages read it"},
        },
    },
    "facilities": {
        "label": "Facilities and program sites",
        "minzoom": 9,
        "layers": {
            "facilities": {"socrata": "ji82-xba5", "geometry": "point", "latlng": ["latitude", "longitude"],
                           "fields": {"uid": "uid", "facname": "name", "facdomain": "domain", "facgroup": "group",
                                      "factype": "type", "optype": "op", "overabbrev": "agency", "overlevel": "level",
                                      "capacity": "cap", "captype": "captype", "bin": "bin"},
                           "source": "City Planning: Facilities Database (ji82-xba5)"},
        },
    },
    "property": {
        "label": "City-owned and leased property",
        "minzoom": 9,
        "layers": {
            "colp": {"socrata": "fn4k-qyk2", "geometry": "point",
                     "fields": {"parcel_name": "name", "agency": "agency", "use_type": "use",
                                "non_city_ownership": "owner", "leased_properties": "leased", "excatdesc": "category",
                                "final_commitment": "disposition", "address": "address", "bbl": "bbl"},
                     "source": "DCAS and City Planning: City Owned and Leased Property, COLP (fn4k-qyk2)"},
        },
    },
    # Housing & Development map (owner, 2026-11-19): HPD's affordable housing, a building at a time, with its homes by
    # income band. Points from the dataset's own latitude and longitude (`latlng`, as the facilities).
    "affordable": {
        "label": "Affordable housing (HPD)",
        "minzoom": 9,
        "layers": {
            "affordable": {"socrata": "hg8x-zxpr", "geometry": "point", "latlng": ["latitude", "longitude"],
                           "fields": {"project_id": "project", "project_name": "name", "project_start_date": "started",
                                      "building_completion_date": "completed", "reporting_construction_type": "kind",
                                      "extremely_low_income_units": "eli", "very_low_income_units": "vli",
                                      "low_income_units": "li", "moderate_income_units": "mod",
                                      "middle_income_units": "mid", "other_income_units": "other",
                                      "all_counted_units": "counted", "total_units": "total",
                                      "house_number": "num", "street_name": "street", "bin": "bin", "bbl": "bbl"},
                           "source": "HPD: Affordable Housing Production by Building (hg8x-zxpr)"},
        },
    },
    "housing": {
        "label": "Housing development",
        "minzoom": 9,
        "layers": {
            "housing": {"socrata": "br6q-ssj3", "geometry": "point",
                        "fields": {"job_number": "job", "job_type": "type", "job_status": "status",
                                   "classanet": "units", "classaprop": "units_proposed", "addressnum": "num",
                                   "addressst": "street", "permityear": "permit_year", "compltyear": "complete_year",
                                   "bin": "bin", "ownership": "owner"},
                        "source": "City Planning: Housing Database, project level (br6q-ssj3)"},
        },
    },
    # DOB permits (owner, 2026-11-20): a job a dot, from Databook's OWN copy of DOB NOW's job filings through
    # modules/dobpermits (`dobjobs`), the same rows and twelve months as the page's citywide totals. Built on the
    # 3rd from the copy refreshed on the 2nd.
    "permits": {
        "label": "DOB permits",
        "minzoom": 10,
        "layers": {
            "permits": {"dobjobs": True, "geometry": "point",
                        "source": "DOB NOW: Build – Job Application Filings (w9ak-ipjd), first permits in the last 12 months"},
        },
    },
    "zoning": {
        "label": "Zoning",
        "minzoom": 10,
        "layers": {
            "zoning_districts": {"carto": "dcp_zoning_districts", "fields": {"zonedist": "zone"},
                                 "source": "City Planning: zoning districts (ZoLa)"},
            "commercial_overlays": {"carto": "dcp_commercial_overlays", "fields": {"overlay": "overlay"},
                                    "source": "City Planning: commercial overlays (ZoLa)"},
            "special_districts": {"carto": "dcp_special_purpose_districts", "fields": {"sdname": "name", "sdlbl": "code"},
                                  "source": "City Planning: special purpose districts (ZoLa)"},
        },
    },
    "planning": {
        "label": "Planning areas",
        "minzoom": 8,
        "layers": {
            "mih": {"socrata": "m79g-k9r4", "fields": {"project_nam": "project", "status": "status",
                                                       "mih_option": "option", "date_adopte": "adopted"},
                    "source": "City Planning: Mandatory Inclusionary Housing areas (m79g-k9r4)"},
            "ih": {"socrata": "e9rz-c67w", "fields": {"project_nam": "project", "status": "status",
                                                      "date_adopte": "adopted"},
                   "source": "City Planning: Inclusionary Housing designated areas (e9rz-c67w)"},
        },
    },
    "flood": {
        "label": "Flood hazards",
        "minzoom": 8,
        "layers": {
            "pfirm2015": {"carto": "floodplain_pfirm2015", "fields": {"fld_zone": "zone", "static_bfe": "bfe"},
                          "source": "FEMA 2015 Preliminary Flood Insurance Rate Maps, as City Planning publishes them"},
        },
    },
    # ── the Flood & resilience map (owner, 2026-11-20; docs/FLOOD-MAP-PLAN.md) ──────────────────────────────
    # Three of its sources are GEODATABASE FILES on Open Data, not tables (`gdbfile`: the dataset's zip, read whole
    # with GDAL through DuckDB's spatial extension, one named layer each, every part of a multipolygon its own
    # feature so a tile never carries a 200k-vertex shape). Each is one footprint, the area flooded in a scenario.
    "floodfuture": {
        "label": "Future coastal floodplains",
        "minzoom": 8,
        "layers": {f"fp{storm}_{dec}": {"gdbfile": "29fz-v4rp", "gdb": "future_floodplain_sea_level_rise", "layer": f"future_floodplains_{storm}yr_{dec}", "fields": {},
                                         "source": f"City Planning: Future Floodplains (Sea Level Rise), the {storm}-year "
                                                   f"floodplain in the {dec}s (29fz-v4rp)"}
                   for storm in FLOOD_STORMS for dec in FLOOD_DECADES},
    },
    "hightides": {
        "label": "Future high tides",
        "minzoom": 8,
        "layers": {f"ht_{dec}": {"gdbfile": "xbxf-ev5m", "gdb": "future_high_tide_sea_level_rise", "layer": f"future_high_tide_{dec}", "fields": {},
                                 "source": f"City Planning: Future High Tides (Sea Level Rise), the {dec}s (xbxf-ev5m)"}
                   for dec in FLOOD_DECADES},
    },
    # DEP's four rain scenarios, each in its own geodatabase inside one zip; `Flooding_Category` 1 nuisance (4 in to
    # 1 ft), 2 deep and contiguous (1 ft and more), 3 future high tides (DEP's data dictionary)
    "stormwater": {
        "label": "Stormwater flooding",
        "minzoom": 8,
        "layers": {key: {"gdbfile": "9i7c-xyvv", "gdb": gdb, "layer": layer, "fields": {"Flooding_Category": "cat"},
                         "source": f"DEP: NYC Stormwater Flood Maps, {label} (9i7c-xyvv)"}
                   for key, (gdb, layer, label) in STORMWATER.items()},
    },
    # NYC Emergency Management's hurricane evacuation zones (1-7 and X as the file holds them, owner 2026-11-20) and
    # its evacuation centres
    "evacuation": {
        "label": "Hurricane evacuation",
        "minzoom": 8,
        "layers": {
            "zones": {"socrata": "epne-qv9x", "fields": {"hurricane_": "zone"},
                      "source": "NYC Emergency Management: Hurricane Evacuation Zones (epne-qv9x)"},
            "centres": {"socrata": "p5md-weyf", "geometry": "point",
                        "fields": {"bldg_name": "name", "bldg_add": "address", "city": "city", "accessible": "accessible",
                                   "bin": "bin", "bbl": "bbl"},
                        "source": "NYC Emergency Management: Hurricane Evacuation Centers (p5md-weyf)"},
        },
    },
    # The Mayor's Office of Climate and Environmental Justice's Flood Vulnerability Index, one row per census tract:
    # six scenario scores 1-5 (blank = the tract is outside that scenario's flood area, never 0) and fshri
    "floodrisk": {
        "label": "Flood vulnerability",
        "minzoom": 8,
        "layers": {
            "fvi": {"socrata": "mrjc-v9pm",
                    "fields": {"geoid": "geoid", "fshri": "fshri", "ss_cur": "ss_cur", "ss_50s": "ss_50s", "ss_80s": "ss_80s",
                               "tid_20s": "tid_20s", "tid_50s": "tid_50s", "tid_80s": "tid_80s"},
                    "source": "Mayor's Office of Climate and Environmental Justice: Flood Vulnerability Index (mrjc-v9pm)"},
        },
    },
    "admin": {
        "label": "More boundaries",
        "minzoom": 8,
        "layers": {
            "puma": {"socrata": "pikk-p9nv", "fields": {"puma": "name"},
                     "source": "City Planning: 2020 Public Use Microdata Areas (pikk-p9nv)"},
            "municipal_court": {"socrata": "mi5z-t7dx", "fields": {"muni_court": "name", "boro_name": "borough"},
                                "source": "City Planning: Municipal Court Districts (mi5z-t7dx)"},
            "fire_divisions": {"socrata": "68m2-uzcb", "fields": {"fire_div": "name"},
                               "source": "City Planning: Fire Divisions (68m2-uzcb)"},
            "fire_companies": {"socrata": "bst7-5464", "fields": {"fire_co_type": "kind", "fire_co_num": "name", "fire_bn": "battalion"},
                               "source": "City Planning: Fire Companies (bst7-5464)"},
            "school_zones_es": {"socrata": "cmjf-yawu", "fields": {"dbn": "name", "remarks": "remarks"},
                                "source": "DOE: School Zones 2024-25, elementary (cmjf-yawu)"},
            "school_zones_ms": {"socrata": "t26j-jbq7", "fields": {"dbn": "name", "remarks": "remarks"},
                                "source": "DOE: School Zones 2024-25, middle (t26j-jbq7)"},
            "school_zones_hs": {"socrata": "ruu9-egea", "fields": {"sch_name": "name", "dbn": "dbn"},
                                "source": "DOE: School Zones 2024-25, high school (ruu9-egea)"},
        },
    },
    # Step 4 (owner, 2026-11-18): transportation, from the City, the MTA and the Port Authority only (no Citi
    # Bike). Lines and points are separate groups: tippecanoe thins crowded POINTS below z14, and a subway
    # line must never be thinned.
    "transit": {
        "label": "Transportation",
        "minzoom": 8,
        "layers": {
            "subway_lines": {"nysocrata": "s692-irgq", "geom": "geometry",   # the MTA's geometry column
                             "fields": {"service": "service", "service_name": "name"},
                             "colours_from": MTA_SUBWAY_GTFS,
                             "source": "MTA: Subway Service Lines (data.ny.gov s692-irgq), coloured as the MTA's own GTFS"},
            "path_lines": {"gtfs_shapes": PATH_GTFS,
                           "source": "Port Authority: PATH GTFS (its routes and their colours)"},
            "bike_routes": {"socrata": "mzxg-pwib", "fields": {"street": "street", "facilitycl": "class",
                                                                "bikedir": "direction", "fromstreet": "from",
                                                                "tostreet": "to", "boro": "borough"},
                            "source": "NYC DOT: New York City Bike Routes (mzxg-pwib)"},
        },
    },
    "stops": {
        "label": "Transit stops",
        "minzoom": 10,
        "layers": {
            "subway_stations": {"nysocrata": "39hk-dx4f", "geometry": "point",
                                "lnglat": ("gtfs_longitude", "gtfs_latitude"),
                                "fields": {"stop_name": "name", "daytime_routes": "routes", "borough": "borough",
                                           "structure": "structure", "ada": "ada"},
                                "source": "MTA: Subway Stations (data.ny.gov 39hk-dx4f)"},
            "bus_stops": {"gtfs_stops": MTA_BUS_GTFS, "geometry": "point",
                          "source": "MTA: bus GTFS (NYC Transit's five boroughs and MTA Bus)"},
            "path_stations": {"gtfs_stations": PATH_GTFS, "geometry": "point",
                              "source": "Port Authority: PATH GTFS"},
        },
    },
    # The Public safety map (owner, 2026-11-19): COUNTS IN SMALL SQUARES, never an incident. Each layer's rows are
    # fetched whole and counted into a grid of about 170 m (`grid`, grid_cells below); a cell is a point at its
    # centre carrying its counts, drawn as a heat map. No report, arrest or crash is ever placed on its own.
    # ⚠ Complaints and arrests are NYPD's YEAR-TO-DATE files: in January NYPD empties them and republishes the
    # year just ended as the historic file. Shootings and crashes are windowed to the last 12 months here.
    "safety": {
        "label": "Public safety",
        "minzoom": 8,
        # every square at every zoom (build.sh: -r1, no limits): a heat map drawn from thinned points undercounts
        "keep_all": True,
        "layers": {
            "complaints": {"socrata": "5uac-w243", "geometry": "point", "latlng": ["latitude", "longitude"],
                           "fields": {"law_cat_cd": "cat"}, "page": 50_000,
                           "grid": {"by": "law_cat_cd", "keys": {"FELONY": "fel", "MISDEMEANOR": "mis", "VIOLATION": "vio"}},
                           "source": "NYPD: Complaint Data Current, year to date (5uac-w243)"},
            "arrests": {"socrata": "uip8-fykc", "geometry": "point", "latlng": ["latitude", "longitude"],
                        "fields": {"law_cat_cd": "cat"}, "page": 50_000,
                        "grid": {"by": "law_cat_cd", "keys": {"F": "fel", "M": "mis", "V": "vio"}},
                        "source": "NYPD: Arrest Data, year to date (uip8-fykc)"},
            "shootings": {"socrata": "5ucz-vwe8", "geometry": "point", "latlng": ["latitude", "longitude"],
                          "fields": {"occur_date": "date"}, "page": 50_000, "where": "occur_date >= '{since}'",
                          "grid": {},
                          "source": "NYPD: Shootings, the last 12 months (5ucz-vwe8)"},
            "crashes": {"socrata": "h9gi-nx95", "geometry": "point", "latlng": ["latitude", "longitude"],
                        "fields": {"number_of_persons_injured": "injured", "number_of_persons_killed": "killed"},
                        "page": 50_000, "where": "crash_date >= '{since}'",
                        "grid": {"sums": {"number_of_persons_injured": "injured", "number_of_persons_killed": "killed"}},
                        "source": "NYPD: Motor Vehicle Collisions - Crashes, the last 12 months (h9gi-nx95)"},
        },
    },
}

# The safety grid: about 170 m a side in New York (a degree of latitude is 111 km, of longitude 84 km here).
GRID_LAT, GRID_LNG = 0.0015, 0.002


def window_where(spec: dict, today=None):
    """A layer's own row filter, its '{since}' the day a year before the build (as heat_where)."""
    w = spec.get("where")
    if not w:
        return None
    import datetime
    today = today or datetime.date.today()
    since = today.replace(year=today.year - 1) if not (today.month == 2 and today.day == 29) else today.replace(year=today.year - 1, day=28)
    return w.replace("{since}", since.isoformat())


def grid_cells(feats, grid: dict) -> list:
    """(geometry, raw) points -> (cell centre point, counts) per occupied cell: `n` every row, one key per
    category of `by` (`keys` maps the source's value to a short name; any other value counts in `n` only) and a
    sum per `sums` column. Rows without a point are left out here (the build states them)."""
    cells = {}
    by, keys, sums = grid.get("by"), grid.get("keys") or {}, grid.get("sums") or {}
    for g, raw in feats:
        if not g or not g.get("coordinates"):
            continue
        x, y = g["coordinates"]
        k = (int(y // GRID_LAT), int(x // GRID_LNG))
        c = cells.setdefault(k, {"n": 0})
        c["n"] += 1
        if by:
            name = keys.get(str(raw.get(by) or "").strip())
            if name:
                c[name] = c.get(name, 0) + 1
        for src, dst in sums.items():
            try:
                v = int(float(raw.get(src) or 0))
            except (TypeError, ValueError):
                v = 0
            if v:
                c[dst] = c.get(dst, 0) + v
    return [({"type": "Point", "coordinates": [round((kx + 0.5) * GRID_LNG, 6), round((ky + 0.5) * GRID_LAT, 6)]}, c)
            for (ky, kx), c in cells.items()]


def overlay_stage_file(group: str, layer: str, base: str | None = None) -> str:
    return stage_file(f"overlay-{group}-{layer}", base)


def gtfs_table(z, name: str) -> list:
    """One GTFS file of an open zipfile.ZipFile as dicts (a feed may pad numbers with spaces)."""
    import csv
    import io
    if name not in z.namelist():
        return []
    with z.open(name) as fh:
        return [{k.strip(): (v or "").strip() for k, v in r.items() if k} for r in
                csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8-sig"))]


def gtfs_route_colours(z) -> dict:
    """{route_id: '#rrggbb'} from a feed's routes.txt (the operator's own line colours)."""
    out = {}
    for r in gtfs_table(z, "routes.txt"):
        c = r.get("route_color", "")
        if re.match(r"^[0-9A-Fa-f]{6}$", c):
            out[r["route_id"]] = "#" + c.lower()
    return out


def gtfs_stops(zips) -> list:
    """Every boarding stop (location_type 0 or blank) across feeds, once per stop_id: (point, props)."""
    seen, out = set(), []
    for z in zips:
        for r in gtfs_table(z, "stops.txt"):
            if r.get("location_type") not in ("", "0") or r["stop_id"] in seen:
                continue
            try:
                pt = [round(float(r["stop_lon"]), 6), round(float(r["stop_lat"]), 6)]
            except (KeyError, ValueError):
                continue
            seen.add(r["stop_id"])
            out.append(({"type": "Point", "coordinates": pt}, {"stop": r["stop_id"], "name": r.get("stop_name")}))
    return out


def gtfs_stations(z) -> list:
    """A feed's stations (location_type 1): (point, props)."""
    out = []
    for r in gtfs_table(z, "stops.txt"):
        if r.get("location_type") != "1":
            continue
        try:
            pt = [round(float(r["stop_lon"]), 6), round(float(r["stop_lat"]), 6)]
        except (KeyError, ValueError):
            continue
        out.append(({"type": "Point", "coordinates": pt}, {"name": r.get("stop_name")}))
    return out


def gtfs_shapes(z) -> list:
    """Each route's drawn lines: one LineString per shape a route's trips use, with the route's name and
    colour. (A shape used by several routes is drawn for each, in each colour.)"""
    routes = {r["route_id"]: r for r in gtfs_table(z, "routes.txt")}
    colours = gtfs_route_colours(z)
    by_shape = {}
    for t in gtfs_table(z, "trips.txt"):
        if t.get("shape_id"):
            by_shape.setdefault(t["shape_id"], set()).add(t["route_id"])
    pts = {}
    for p in gtfs_table(z, "shapes.txt"):
        pts.setdefault(p["shape_id"], []).append((int(float(p["shape_pt_sequence"])), float(p["shape_pt_lon"]), float(p["shape_pt_lat"])))
    out = []
    for sid, rids in by_shape.items():
        line = [[round(x, 6), round(y, 6)] for _, x, y in sorted(pts.get(sid, []))]
        if len(line) < 2:
            continue
        for rid in sorted(rids):
            r = routes.get(rid, {})
            out.append(({"type": "LineString", "coordinates": line},
                        {"name": r.get("route_long_name") or r.get("route_short_name"), "color": colours.get(rid)}))
    return out


def overlay_props(spec: dict, raw: dict) -> dict:
    """A feature's properties as tiled: the spec's fields only, renamed short, blanks dropped; numbers
    stay numbers where the source wrote them so (units, a base flood elevation)."""
    out = {}
    for src, dst in spec["fields"].items():
        v = raw.get(src)
        if v is None or (isinstance(v, str) and not v.strip()) or v == -9999:
            continue
        if isinstance(v, str):
            v = v.strip()
            # the homes by income band and a facility's capacity filter and size as numbers on the map
            if dst in ("units", "units_proposed", "bfe", "eli", "vli", "li", "mod", "mid", "other", "counted", "total", "cap",
                       "fshri", "ss_cur", "ss_50s", "ss_80s", "tid_20s", "tid_50s", "tid_80s", "cat"):
                try:
                    f = float(v)
                    v = int(f) if f == int(f) else f
                except ValueError:
                    pass
        out[dst] = v
    if "num" in out or "street" in out:          # the housing address, one field
        out["address"] = " ".join(str(out.pop(k)) for k in ("num", "street") if k in out)
    return out


def tiles_dir(env=None) -> str:
    """The lake mount (/data) on the api and tools containers; nginx mounts it read-only."""
    env = os.environ if env is None else env
    return (env.get("MAP_TILES_DIR") or "/data/map-tiles").rstrip("/")


def stage_file(key: str, base: str | None = None) -> str:
    return f"{base or tiles_dir()}/.stage/{key}.geojsonl"


def soda_url(key: str) -> str:
    return f"https://data.cityofnewyork.us/resource/{DATASETS[key]['id']}.geojson"


def select(key: str) -> str:
    return ":id, the_geom, " + ", ".join(DATASETS[key]["properties"])


_DIGITS = {"bin": 7, "bbl": 10, "base_bbl": 10}


def clean(key: str, props: dict) -> dict | None:
    """One feature's properties as tiled: ids as exact digit strings (a BIN 1000000 is a
    lot with no building, never a link), numbers as numbers, blanks dropped. None when
    the feature has no usable id, so it is never drawn as something it cannot open."""
    out = {}
    for col in DATASETS[key]["properties"]:
        v = props.get(col)
        if v is None or str(v).strip() == "":
            continue
        v = str(v).strip()
        if col in _DIGITS:
            m = re.match(r"^(\d+)(?:\.0*)?$", v)
            if not m or len(m.group(1)) != _DIGITS[col]:
                continue
            v = m.group(1)
            if col == "bin" and v[1:] == "000000":
                continue
        elif col == "height_roof":
            try:
                v = round(float(v), 1)
            except ValueError:
                continue
        elif col == "construction_year":
            if not v.isdigit() or not (1600 <= int(v) <= 2100):
                continue
            v = int(v)
        out[col] = v
    return out if DATASETS[key]["key"] in out else None


def current_file(base: str | None = None) -> str:
    return f"{base or tiles_dir()}/current.json"


def read_current(base: str | None = None) -> dict | None:
    try:
        with open(current_file(base), encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, ValueError):
        return None
