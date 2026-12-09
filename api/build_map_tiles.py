"""Stage the /map's building footprints and tax lots from NYC Open Data, and Databook's own
boundary files, for tiling (step 1 of 2).

    docker compose run --rm --no-deps -T --entrypoint python api build_map_tiles.py            # dry run
    docker compose run --rm --no-deps -T --entrypoint python api build_map_tiles.py --apply
    … --dataset lots        (repeatable; default: both)

What and why: modules/maptiles.py. This pages each dataset's GeoJSON by Socrata's
own row id (keyset, the district copies' machinery: refresh_district_copies.Socrata,
retries and a page manifest of every page's exact bytes), cleans each feature's
properties, and writes one feature per line to `<MAP_TILES_DIR>/.stage/<key>.geojsonl`.
The tools container (map-tiles/build.sh) tiles those files; scripts/map-tiles-refresh.sh
runs both.

The lots carry PLUTO's land use and address from Databook's own PLUTO copy
(modules/buildingcopies), when that copy is there; without it they are drawn plain.
The buildings, and every overlay feature that names a building (a `bin`), carry that building's MAIN
ADDRESS, the one its page's title uses (modules/mainaddress; owner, 2026-11-30): joined here, at build
time, never looked up on a click. A building has it as `address`; an overlay feature, whose own `address`
is the job's or the project's, as `bldg_addr` with the lot it belongs to as `bldg_bbl`.

⚠ A STAGE FILE IS NEVER HALF WRITTEN: `<file>.next`, then os.replace.
⚠ DRY RUN TOUCHES NOTHING: the source count and one page; no file, no directory.
⚠ ZERO IS A FAILURE, AND SO IS A SHORT FETCH: below 99% of the source's own count, exit 1.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime
import json
import os
import shutil
import sys
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "modules"))
from modules import buildingcopies as bc  # noqa: E402
from modules import districtgeo as dg  # noqa: E402
from modules import mainaddress  # noqa: E402
from modules import maptiles as mt  # noqa: E402
from refresh_district_copies import MIN_SHARE, Socrata, _pagelog, _save_manifest  # noqa: E402


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


async def _count(api, key) -> int:
    url = f"https://data.cityofnewyork.us/resource/{mt.DATASETS[key]['id']}.json"
    r = await api.get(url, {"$select": "count(*) AS n"})
    return int(r[0]["n"])


def pluto_extras(base: str | None = None) -> dict:
    """{bbl: {landuse, address, _pt: (lng, lat)}} from Databook's PLUTO copy; {} when there is none.
    `_pt` places a heat layer's count; it is never written onto a lot."""
    path = bc.copy_file("pluto", base)
    if not os.path.exists(path):
        print(f"  lots: no PLUTO copy at {path}; lots are staged without land use", flush=True)
        return {}
    import duckdb
    con = duckdb.connect()
    rows = con.execute(f"SELECT bbl, landuse, address, longitude, latitude FROM read_parquet('{path}') "
                       "WHERE bbl IS NOT NULL").fetchall()
    con.close()
    out = {}
    for bbl, lu, addr, lng, lat in rows:
        extra = {}
        try:
            extra["_pt"] = (round(float(lng), 6), round(float(lat), 6))
        except (TypeError, ValueError):
            pass
        lu = (lu or "").strip().zfill(2) if lu else ""
        if lu in mt.LAND_USE:
            extra["landuse"] = lu
        if addr:
            extra["address"] = addr.strip()
        out[bbl] = extra
    print(f"  lots: land use and address for {len(out):,} lots from {path}", flush=True)
    return out


def feature_line(key: str, f: dict, extras: dict) -> str | None:
    """One GeoJSON feature as staged, or None when it has no geometry or no usable id."""
    geom = f.get("geometry")
    if not geom or not geom.get("coordinates"):
        return None
    props = mt.clean(key, f.get("properties") or {})
    if props is None:
        return None
    if extras:
        # keyed by the dataset's own id: a lot's BBL (PLUTO's facts), a building's BIN (its main address)
        props.update({k: v for k, v in extras.get(props.get(mt.DATASETS[key]["key"]), {}).items() if not k.startswith("_")})
    return json.dumps({"type": "Feature", "geometry": geom, "properties": props}, separators=(",", ":"))


async def stage(api, key, apply, base, extras=None, addresses=None) -> int:
    """`addresses` (modules/mainaddress.MainAddresses, buildings only): each page's BINs get their main address."""
    src = await _count(api, key)
    out = mt.stage_file(key, base)
    print(f"  {key}: source holds {src:,} features → {out}", flush=True)
    if not apply:
        first = await api.get(mt.soda_url(key), {"$select": mt.select(key), "$order": ":id", "$limit": "2"})
        feats = first.get("features") or []
        print(f"  dry run: would page {src:,} features in {-(-src // mt.PAGE)} pages of {mt.PAGE:,}; first "
              f"{(feats[0].get('properties') if feats else None)}. Nothing written.", flush=True)
        return 0
    os.makedirs(os.path.dirname(out), exist_ok=True)
    log = _pagelog()
    api.log = log
    last, fetched, kept, addressed, t0 = None, 0, 0, 0, _now()
    try:
        with open(out + ".next", "w", encoding="utf-8") as fh:
            while True:
                p = {"$select": mt.select(key), "$order": ":id", "$limit": str(mt.PAGE)}
                if last:
                    p["$where"] = f":id > '{last}'"   # Socrata's own id, fed back verbatim
                page = await api.get(mt.soda_url(key), p)
                feats = page.get("features") or []
                if not feats:
                    break
                page_extras = extras or {}
                if addresses is not None:
                    found = addresses.lookup((f.get("properties") or {}).get("bin") for f in feats)
                    page_extras = {b: {"address": a} for b, (a, _l) in found.items()}
                    addressed += len(found)
                for f in feats:
                    line = feature_line(key, f, page_extras)
                    if line is not None:
                        fh.write(line)
                        fh.write("\n")
                        kept += 1
                fetched += len(feats)
                last = (feats[-1].get("properties") or {}).get(":id")
                print(f"    {fetched:,} / {src:,}  ({(_now() - t0).seconds}s)", flush=True)
                if len(feats) < mt.PAGE or not last:
                    break
    finally:
        api.log = None
    if fetched == 0 or kept == 0:
        raise RuntimeError(f"{key}: the fetch staged 0 features")
    if fetched < MIN_SHARE * src:
        raise RuntimeError(f"{key}: fetched {fetched:,} of {src:,} source features (<{MIN_SHARE:.0%}); not swapping")
    os.replace(out + ".next", out)
    _save_manifest(base, key, log, "full", kept, source_rows=src, fetched=fetched)
    print(f"  ✓ {key}: {kept:,} of {fetched:,} features staged ({os.path.getsize(out) / 1e6:,.0f} MB, "
          f"{(_now() - t0).seconds}s)", flush=True)
    if addresses is not None:
        print(f"  {key}: {addressed:,} of {kept:,} carry their main address ({kept - addressed:,} label by BIN)", flush=True)
    return kept


async def stage_heat(api, key, apply, base, extras) -> int:
    """One heat layer: Socrata's count per lot (grouped by bbl, paged by bbl), each placed at the lot's
    PLUTO point. A lot PLUTO does not know (BBL 0, a retired lot) cannot be placed and is counted out loud."""
    d = mt.HEAT[key]
    url = f"https://data.cityofnewyork.us/resource/{d['id']}.json"
    where = mt.heat_where(key)
    out = mt.stage_file(f"heat-{key}", base)
    print(f"  {key}: {d['label']} ({where}) → {out}", flush=True)
    if not apply:
        first = await api.get(url, {"$select": f"bbl, {d['count']} AS n", "$where": where, "$group": "bbl",
                                    "$order": "bbl", "$limit": "3"})
        print(f"  dry run: first lots {first}. Nothing written.", flush=True)
        return 0
    if not extras:
        raise RuntimeError(f"{key}: no PLUTO copy to place the lots on")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    log = _pagelog()
    api.log = log
    last, lots, placed, total, t0 = "", 0, 0, 0, _now()
    try:
        with open(out + ".next", "w", encoding="utf-8") as fh:
            while True:
                w = where + (f" AND bbl > '{last}'" if last else "")
                page = await api.get(url, {"$select": f"bbl, {d['count']} AS n", "$where": w, "$group": "bbl",
                                           "$order": "bbl", "$limit": str(mt.HEAT_PAGE)})
                if not page:
                    break
                for r in page:
                    n = int(float(r.get("n") or 0))
                    total += n
                    lots += 1
                    bbl = mt.clean("lots", {"bbl": r.get("bbl")})
                    pt = extras.get(bbl["bbl"], {}).get("_pt") if bbl else None
                    if pt and n > 0:
                        fh.write(json.dumps({"type": "Feature", "geometry": {"type": "Point", "coordinates": list(pt)},
                                             "properties": {"bbl": bbl["bbl"], "n": n}}, separators=(",", ":")))
                        fh.write("\n")
                        placed += 1
                last = page[-1].get("bbl") or ""
                print(f"    {lots:,} lots  ({(_now() - t0).seconds}s)", flush=True)
                if len(page) < mt.HEAT_PAGE or not last:
                    break
    finally:
        api.log = None
    if placed == 0:
        raise RuntimeError(f"{key}: 0 lots placed")
    # The source's own total with the same filter, as _socrata_layer and stage() check theirs: paging that
    # stopped short (a 5xx page read as empty, a short page) is refused, never tiled as the whole city for a
    # month (review 2026-11-22 C8, the rest of 11-20 M10). Each record has one lot, so the per-lot counts sum
    # to the ungrouped count.
    # Records with no BBL are never paged (bbl > last), so they are not counted either (review 2026-11-23 C7).
    src = int(float((await api.get(url, {"$select": f"{d['count']} AS n", "$where": where + " AND bbl IS NOT NULL"}))[0]["n"]))
    if total < MIN_SHARE * src:
        raise RuntimeError(f"{key}: fetched {total:,} of {src:,} source records (<{MIN_SHARE:.0%}); not swapping")
    os.replace(out + ".next", out)
    _save_manifest(base, f"heat-{key}", log, "full", placed, source_rows=lots, records_counted=total)
    print(f"  ✓ {key}: {placed:,} of {lots:,} lots placed ({total:,} records; "
          f"{lots - placed:,} lots PLUTO does not know, e.g. BBL 0)", flush=True)
    return placed


PUBLIC_BOUNDARIES = "https://databook.nyc/data"   # when nginx is not up (a local run), as the overlaps job does


def _read_boundary(code: str) -> dict:
    last = None
    for base in (dg.base_url(), PUBLIC_BOUNDARIES):
        try:
            req = urllib.request.Request(dg.file_url(code, base), headers={"User-Agent": "databook-map-tiles"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001 - try the next base, then fail loudly
            last = e
    raise RuntimeError(f"boundaries: could not read {code}.geojson ({last})")


def boundary_lines(code: str, fc: dict, index: dict, parts: dict | None = None) -> list:
    """One set's shapes as staged: geometry, its id and its reader's name, nothing else
    (mt.BOUNDARY_PROPS). A shape with no id is left out: it could open no page and no ?focus=.
    `parts` collects each id's polygons and name, for its one label point."""
    out = []
    for f in fc.get("features") or []:
        geom = f.get("geometry")
        props = f.get("properties") or {}
        sid = dg.shape_id(code, props)
        if not sid or not geom or not (geom.get("coordinates") or geom.get("geometries")):
            continue
        index[sid] = mt.merge_bbox(index.get(sid), mt.bbox(geom))
        name = dg.label(code, props)
        if parts is not None:
            parts.setdefault(sid, [name, []])[1].extend(mt.polygons_of(geom))
        out.append(json.dumps({"type": "Feature", "geometry": geom,
                               "properties": {"district_id": sid, "district_name": name}},
                              separators=(",", ":")))
    return out


def label_lines(parts: dict, minzoom: int | None = None) -> list:
    """One point per district, inside its largest polygon (mt.label_point), carrying its id and name.
    It is tiled only from the zoom /map names the set at (district_types.json `labelzoom`, tippecanoe's
    per-feature minzoom): 5,838 election-district names in every city-wide tile cost bytes no one sees."""
    minzoom = mt.BOUNDARY_MINZOOM if minzoom is None else minzoom
    out = []
    for sid, (name, polys) in parts.items():
        pt = mt.label_point(polys)
        if pt:
            out.append(json.dumps({"type": "Feature", "tippecanoe": {"minzoom": minzoom},
                                   "geometry": {"type": "Point", "coordinates": pt},
                                   "properties": {"district_id": sid, "district_name": name}},
                                  separators=(",", ":")))
    return out


def label_minzoom(code: str) -> int:
    """The tile zoom a set's label points start at: its `labelzoom`, rounded down, within the tiles' range."""
    z = int(dg.DEFS[code].get("labelzoom", mt.BOUNDARY_MINZOOM))
    return max(mt.BOUNDARY_MINZOOM, min(mt.BOUNDARY_MAXZOOM, z))


def stage_boundaries(apply: bool, base: str, read=_read_boundary) -> int:
    """Databook's 16 boundary files → per set, its staged shapes and an index of their bounding boxes
    ({id: [w, s, e, n]}). Every set must yield shapes, or nothing is written."""
    staged, labels, index, total = {}, {}, {}, 0
    for code in dg.TYPES:
        index[code], parts = {}, {}
        lines = boundary_lines(code, read(code), index[code], parts)
        if not lines:
            raise RuntimeError(f"boundaries: {code} yielded 0 shapes")
        staged[code] = lines
        labels[code] = label_lines(parts, label_minzoom(code))
        if len(labels[code]) != len(index[code]):
            raise RuntimeError(f"boundaries: {code} has {len(index[code])} ids but {len(labels[code])} label points")
        total += len(lines)
        print(f"  boundary {code}: {len(lines):,} shapes, {len(index[code]):,} ids, labelled", flush=True)
    if not apply:
        print(f"  dry run: would stage {total:,} boundary shapes in {len(staged)} sets. Nothing written.", flush=True)
        return 0
    os.makedirs(os.path.dirname(mt.boundary_stage_file("bb", base)), exist_ok=True)
    for code, lines in staged.items():
        for out, body in ((mt.boundary_stage_file(code, base), "\n".join(lines) + "\n"),
                          (mt.label_stage_file(code, base), "\n".join(labels[code]) + "\n"),
                          (mt.boundary_index_file(code, base), json.dumps(index[code], separators=(",", ":")))):
            with open(out + ".next", "w", encoding="utf-8") as fh:
                fh.write(body)
            os.replace(out + ".next", out)
    print(f"  ✓ boundaries: {total:,} shapes in {len(staged)} sets staged", flush=True)
    return total


# ── the Capital Planning map's overlays (mt.OVERLAYS; step 3, 2026-11-18) ────────────────────────────

OVERLAY_PAGE = 2_000          # polygons are heavy: a zoning page of 2,000 is a few MB


async def _socrata_layer(api, spec) -> list:
    """Every feature of an Open Data layer, paged by Socrata's own id, as (geometry, raw properties).
    A layer whose geometry column is not a real one (the Facilities Database publishes `geometry` as state-plane
    text) names its coordinate columns instead (`latlng`: [lat, lng]) and gets a point built from them."""
    url = f"https://data.cityofnewyork.us/resource/{spec['socrata']}.geojson"
    fields = ", ".join(spec["fields"])
    ll = spec.get("latlng")
    geom = ", ".join(ll) if ll else spec.get("geom", "the_geom")
    out, last = [], None
    size, where = spec.get("page", OVERLAY_PAGE), mt.window_where(spec)   # points are light: a bigger page
    while True:
        p = {"$select": f":id, {geom}, {fields}", "$order": ":id", "$limit": str(size)}
        clauses = [c for c in (where, f":id > '{last}'" if last else None) if c]
        if clauses:
            p["$where"] = " AND ".join(f"({c})" for c in clauses)
        page = await api.get(url, p)
        feats = page.get("features") or []
        if not feats:
            break
        for f in feats:
            props = f.get("properties") or {}
            g = f.get("geometry")
            if ll:
                try:
                    x, y = float(props[ll[1]]), float(props[ll[0]])
                    # a coordinate outside the city is a bad row (0, 0 among them): the map and the counts drop it
                    g = {"type": "Point", "coordinates": [x, y]} if -74.3 < x < -73.6 and 40.4 < y < 41.0 else None
                except (TypeError, ValueError, KeyError):
                    g = None
            out.append((g, props))
        last = (feats[-1].get("properties") or {}).get(":id")
        if len(feats) < size or not last:
            break
    # The source's own count, with the same filter, as stage() checks the buildings and lots: a layer whose
    # paging stopped short is refused, so its group is skipped (and the run reports it), never published
    # with part of its rows (review 2026-11-20 M10).
    q = {"$select": "count(*) AS n"}
    if where:
        q["$where"] = where
    src = int((await api.get(f"https://data.cityofnewyork.us/resource/{spec['socrata']}.json", q))[0]["n"])
    if len(out) < MIN_SHARE * src:
        raise RuntimeError(f"{spec['socrata']}: fetched {len(out):,} of {src:,} source rows (<{MIN_SHARE:.0%})")
    return out


PLUTO_NUMBERS = {"yearbuilt", "numfloors", "unitsres", "unitstotal", "assesstot", "bldgarea", "lotarea"}


def _pluto_layer(spec) -> list:
    """Every lot of Databook's PLUTO copy (modules/buildingcopies) as (point, raw properties), its numbers as
    numbers: a year of 0 and a blank are left out, as unknown, never drawn as a value."""
    import duckdb
    path = bc.copy_file("pluto")
    if not os.path.exists(path):
        raise RuntimeError(f"no PLUTO copy at {path}")
    cols = ", ".join(spec["fields"])
    con = duckdb.connect()
    try:
        rows = con.execute(f"SELECT longitude, latitude, {cols} FROM read_parquet(?) "
                           "WHERE bbl IS NOT NULL AND longitude IS NOT NULL AND latitude IS NOT NULL", [path]).fetchall()
    except duckdb.Error as e:
        # a group that cannot be read is skipped with a warning, as a failing City source is: never the whole run
        raise RuntimeError(f"PLUTO copy unreadable: {e}") from e
    finally:
        con.close()
    names = list(spec["fields"])
    out = []
    for r in rows:
        try:
            lng, lat = float(r[0]), float(r[1])
        except (TypeError, ValueError):
            continue
        if not (-74.3 < lng < -73.6 and 40.4 < lat < 41.0):
            continue
        raw = {}
        for k, v in zip(names, r[2:]):
            v = None if v is None else str(v).strip()
            if not v:
                continue
            if k in PLUTO_NUMBERS:                      # the copy holds every column as text
                try:
                    f = float(v)
                except ValueError:
                    continue
                if k == "yearbuilt" and f < 1600:        # 0: not recorded
                    continue
                v = int(f) if f == int(f) else round(f, 1)
            elif k == "bbl":
                v = v.split(".")[0]
            elif k == "landuse":
                v = v.zfill(2)                          # '1' -> '01', as MapPage::LAND_USE keys it
            raw[k] = v
        out.append(({"type": "Point", "coordinates": [round(lng, 6), round(lat, 6)]}, raw))
    return out


def _dobjobs_layer() -> list:
    """Every DOB NOW job first permitted in the map's twelve months (modules/dobpermits: one row a job, its kind
    and net homes, the window the totals use) as (point, properties). A job of another type, or outside the city,
    is left out, as the totals' `placed` leaves it out."""
    import duckdb
    from modules import dobpermits as dp
    path = bc.copy_file("dobjobs")
    if not os.path.exists(path):
        raise RuntimeError(f"no DOB job filings copy at {path}")
    con = duckdb.connect()
    try:
        since, to = dp.window(con, path)
        rows = con.execute(
            "SELECT TRY_CAST(longitude AS DOUBLE), TRY_CAST(latitude AS DOUBLE), job, kind, job_type, filing_status, "
            "first_day, TRY_CAST(existing_dwelling_units AS DOUBLE), TRY_CAST(proposed_dwelling_units AS DOUBLE), net, "
            f"house_no, street_name, bin FROM ({dp.jobs_sql()}) WHERE kind IS NOT NULL", [path, since, to]).fetchall()
    except Exception as e:  # noqa: BLE001 — unreadable or empty: this group is skipped this month, never the run
        raise RuntimeError(f"DOB job filings copy unreadable: {e}") from e
    finally:
        con.close()
    print(f"  overlay permits: first permits after {since} up to {to}: {len(rows):,} jobs", flush=True)
    out = []
    for lng, lat, job, kind, jtype, status, day, existing, proposed, net, num, street, b in rows:
        if lng is None or lat is None or not (-74.3 < lng < -73.6 and 40.4 < lat < 41.0):
            continue
        p = {"job": job, "kind": kind, "type": jtype, "status": status, "permitted": day, "net": int(net or 0),
             "address": " ".join(x.strip() for x in (num, street) if x and x.strip()) or None, "bin": b}
        if existing is not None:
            p["existing"] = int(existing)
        if proposed is not None:
            p["proposed"] = int(proposed)
        out.append(({"type": "Point", "coordinates": [round(lng, 6), round(lat, 6)]}, {k: v for k, v in p.items() if v is not None}))
    return out


async def _carto_layer(session, spec, log) -> list:
    """Every feature of a City Planning Carto table (the tables its ZoLa app reads), paged by cartodb_id.
    Each page's exact bytes go into the page log, as a Socrata page's do.
    ⚠ `session` is its OWN, credential-free: the Socrata client's session carries Databook's Socrata
    credentials, which must never be sent to another host."""
    cols = ", ".join(spec["fields"])
    out, last = [], 0
    while True:
        q = (f"SELECT cartodb_id, the_geom, {cols} FROM {spec['carto']} WHERE cartodb_id > {int(last)} "
             f"ORDER BY cartodb_id LIMIT {OVERLAY_PAGE}")
        body = None
        for attempt in range(1, 4):
            try:
                async with session.get(mt.CARTO_SQL, params={"q": q, "format": "GeoJSON"}) as r:
                    if r.status == 200:
                        body = await r.read()
                        break
                    if r.status < 500 and r.status != 429:
                        raise RuntimeError(f"{spec['carto']}: HTTP {r.status}")
            except (asyncio.TimeoutError, OSError) as e:
                if attempt == 3:
                    raise RuntimeError(f"{spec['carto']}: {e}")
            await asyncio.sleep(5 * attempt)
        if body is None:
            raise RuntimeError(f"{spec['carto']}: no answer after 3 tries")
        page = json.loads(body)
        if log is not None:
            await log.add_async(f"{mt.CARTO_SQL}?q={q}", body)
        feats = page.get("features") or []
        if not feats:
            break
        out.extend((f.get("geometry"), f.get("properties") or {}) for f in feats)
        last = (feats[-1].get("properties") or {}).get("cartodb_id") or 0
        if len(feats) < OVERLAY_PAGE:
            break
    return out


class StagedFile:
    """A layer already written in the stage format (one GeoJSON Feature a line) by a geodatabase read, moved into
    place as it is: its shapes never pass through this process's memory."""

    def __init__(self, path: str, n: int):
        self.path, self.n = path, n


def _gdb_read(gdb: str, layer: str, fields: dict, out: str) -> int:
    """One layer of ONE geodatabase (GDAL's OpenFileGDB, through DuckDB's spatial extension; the api image installs
    it), written to `out` as stage lines by DuckDB itself: every PART of every shape its own feature, reprojected
    from the City's New York Long Island state plane (EPSG:2263, feet) to longitude/latitude, with the spec's fields
    renamed. Returns the number of features.
    ⚠ Never probe: asking GDAL for a layer the geodatabase does not hold crashes the process (measured 2026-11-20).
    ⚠ NOTHING IN PYTHON: DEP's 2080 extreme rain (145,975 shapes, 4.8M vertices) read into Python lists took the
      child past the api container's 3 GB and the kernel killed it (prod, 2026-11-20). DuckDB holds the shapes in a
      table under its own memory limit, spilling to disk, and writes the file. And each shape is split into its parts
      BEFORE ST_MakeValid: that layer is 3 multipolygons of up to 2M vertices, and validating one whole took the
      process to 3 GB on its own."""
    import duckdb
    con = duckdb.connect()
    try:
        con.execute("LOAD spatial")
        con.execute("SET memory_limit = '1GB'")
        con.execute(f"SET temp_directory = '{os.path.dirname(out) or '.'}/duck-tmp'")
        con.execute("SET preserve_insertion_order = false")
        cols = "".join(f', "{src}"' for src in fields)
        props = ("json_object(" + ", ".join(f"'{dst}', \"{src}\"" for src, dst in fields.items()) + ")") if fields else "'{}'::JSON"
        con.execute(
            f"CREATE TEMP TABLE parts AS SELECT ST_Force2D(ST_Transform(ST_MakeValid(p.part), 'EPSG:2263', 'EPSG:4326', true)) AS g{cols} FROM ("
            f"SELECT unnest(ST_Dump(Shape)).geom AS part{cols} FROM st_read(?, layer=?)) p "
            "WHERE NOT ST_IsEmpty(p.part)", [gdb, layer])
        # ST_MakeValid can leave a stray line or point: not an area
        con.execute("DELETE FROM parts WHERE ST_GeometryType(g)::VARCHAR NOT IN ('POLYGON', 'MULTIPOLYGON')")
        bad = con.execute("SELECT count(*), any_value(ST_XMin(g)), any_value(ST_YMin(g)) FROM parts WHERE "
                          "ST_XMin(g) < -74.3 OR ST_XMax(g) > -73.6 OR ST_YMin(g) < 40.4 OR ST_YMax(g) > 41.0").fetchone()
        if bad[0]:
            raise RuntimeError(f"{layer}: {bad[0]} shapes outside the city, e.g. at {bad[1]:.3f},{bad[2]:.3f} (not state plane feet?)")
        n = con.execute("SELECT count(*) FROM parts").fetchone()[0]
        if not n:
            raise RuntimeError(f"{layer}: 0 shapes read")
        con.execute(f"COPY (SELECT 'Feature' AS type, ST_AsGeoJSON(g)::JSON AS geometry, {props} AS properties FROM parts) "
                    f"TO '{out}' (FORMAT json)")
        return n
    finally:
        con.close()


async def _gdb_layer(session, spec, log, files: dict) -> list:
    """A layer of an Open Data FILE dataset (the zip of geodatabases its download link serves), fetched once a run
    however many layers read it; its exact bytes go to the page log like any City fetch."""
    import io
    import pathlib
    import tempfile
    import zipfile
    ds = spec["gdbfile"]
    if ds not in files:
        url = mt.OPENDATA_FILE.format(id=ds)
        body = await _plain_get(session, url)
        if log is not None:
            await log.add_async(url, body)
        tmp = tempfile.mkdtemp(prefix=f"gdb-{ds}-")
        zipfile.ZipFile(io.BytesIO(body)).extractall(tmp)
        files[ds] = (tmp, sorted(str(p) for p in pathlib.Path(tmp).rglob("*.gdb") if p.is_dir()))
        if not files[ds][1]:
            raise RuntimeError(f"{ds}: the file holds no geodatabase")
    gdb = [g for g in files[ds][1] if pathlib.Path(g).stem == spec["gdb"]]
    if len(gdb) != 1:
        raise RuntimeError(f"{ds}: no geodatabase named {spec['gdb']} in the file")
    # In a CHILD process: GDAL can crash outright on a layer it cannot read (a renamed layer, a compressed table),
    # and a crash here would take the whole month's tiles down. A child's crash fails this group only.
    out = os.path.join(files[ds][0], f"{spec['layer']}.geojsonl")
    proc = await asyncio.create_subprocess_exec(sys.executable, os.path.abspath(__file__), "--gdb-read", gdb[0],
                                                spec["layer"], json.dumps(spec["fields"]), out)
    if await proc.wait() != 0 or not os.path.exists(out):
        raise RuntimeError(f"{spec['layer']}: the geodatabase read failed (exit {proc.returncode})")
    with open(out, "rb") as fh:
        n = sum(1 for _ in fh)
    return StagedFile(out, n)


async def _plain_get(session, url, params=None) -> bytes:
    """One GET through the credential-free session, retried; the body's exact bytes."""
    for attempt in range(1, 4):
        try:
            async with session.get(url, params=params) as r:
                if r.status == 200:
                    return await r.read()
                if r.status < 500 and r.status != 429:
                    raise RuntimeError(f"{url}: HTTP {r.status}")
        except (asyncio.TimeoutError, OSError) as e:
            if attempt == 3:
                raise RuntimeError(f"{url}: {e}")
        await asyncio.sleep(5 * attempt)
    raise RuntimeError(f"{url}: no answer after 3 tries")


async def _nysocrata_layer(session, spec, log) -> list:
    """Every feature of a New York State Open Data (data.ny.gov) layer, the MTA's, paged by Socrata's id. A
    layer without a geometry column (`lnglat`: the MTA's station file) gets its point from two fields."""
    fields = list(spec["fields"]) + list(spec.get("lnglat", ()))
    url = f"{mt.NY_SOCRATA}/{spec['nysocrata']}.geojson"
    out, last = [], None
    while True:
        # ⚠ the .geojson endpoint returns a geometry only when its column is selected, under the dataset's own
        # name (`geometry` for the MTA's lines); a layer with `lnglat` has none and builds its point
        cols = ([spec["geom"]] if spec.get("geom") else []) + fields
        p = {"$select": ":id, " + ", ".join(cols), "$order": ":id", "$limit": str(OVERLAY_PAGE)}
        if last:
            p["$where"] = f":id > '{last}'"
        body = await _plain_get(session, url, p)
        if log is not None:
            await log.add_async(f"{url}?offset={last or ''}", body)
        feats = json.loads(body).get("features") or []
        if not feats:
            break
        for f in feats:
            props = f.get("properties") or {}
            geom = f.get("geometry")
            if spec.get("lnglat"):
                try:
                    x, y = (float(props[k]) for k in spec["lnglat"])
                    geom = {"type": "Point", "coordinates": [round(x, 6), round(y, 6)]}
                except (KeyError, TypeError, ValueError):
                    geom = None
            out.append((geom, props))
        last = (feats[-1].get("properties") or {}).get(":id")
        if len(feats) < OVERLAY_PAGE or not last:
            break
    return out


async def _gtfs(session, url, log):
    """One operator's static GTFS feed (the MTA's, the Port Authority's) as an open zip."""
    import io
    import zipfile
    body = await _plain_get(session, url)
    if log is not None:
        await log.add_async(url, body)
    return zipfile.ZipFile(io.BytesIO(body))


def add_main_addresses(rows: list, addresses) -> tuple[int, int]:
    """Give every overlay feature that names a building (`bin`) that building's main address and its lot
    (`bldg_addr`, `bldg_bbl`), in place. Returns (features naming a building, of them with an address)."""
    named = [p for p in rows if mainaddress.valid_bin(p.get("bin"))]      # B000000: a lot with no building
    if addresses is None or not named:
        return len(named), 0
    found = addresses.lookup(p["bin"] for p in named)
    n = 0
    for p in named:
        hit = found.get(mainaddress.valid_bin(p["bin"]))
        if hit:
            p["bldg_addr"], p["bldg_bbl"] = hit
            n += 1
    return len(named), n


async def stage_overlays(api, apply: bool, base: str, groups=None, skipped=None, addresses=None) -> int:
    """Stage every overlay group (mt.OVERLAYS) whole, or not at all: a group whose source fails or comes back
    empty is skipped WITH A WARNING and the rest are staged, so a City Planning outage never blocks the
    buildings and lots. Returns the number of groups staged; none staged (when asked for) is a failure.
    Each skipped group is appended to `skipped` as (group, reason), so the run can report it (review 2026-11-20
    M10: a skipped group disappears from the map until next month, and the job used to report success)."""
    import aiohttp
    from modules.pagelog import PageLog
    # ONE credential-free session for every host but the City's Socrata (City Planning's Carto, data.ny.gov,
    # the MTA's and the Port Authority's feeds): the Socrata client's session carries Databook's credentials
    carto = aiohttp.ClientSession(headers={"User-Agent": "databook.nyc map tiles"},
                                  timeout=aiohttp.ClientTimeout(total=300))
    try:
        return await _stage_overlays(api, carto, apply, base, groups, PageLog, skipped, addresses)
    finally:
        await carto.close()


async def _stage_overlays(api, carto, apply, base, groups, PageLog, skipped=None, addresses=None) -> int:
    done, files = [], {}      # files: an Open Data file dataset's extracted geodatabases, fetched once a run
    for g, gspec in mt.OVERLAYS.items():
        if groups and g not in groups:
            continue
        lines, logs = {}, []
        try:
            for name, spec in gspec["layers"].items():
                if "pluto" in spec:
                    log = None                                  # Databook's own copy: nothing fetched, nothing to log
                    feats = _pluto_layer(spec)
                elif "dobjobs" in spec:
                    log = None                                  # as PLUTO: Databook's own copy
                    feats = _dobjobs_layer()
                elif "gdbfile" in spec:
                    log = PageLog(mt.OPENDATA_FILE.format(id=spec["gdbfile"]), kind="file") if apply and spec["gdbfile"] not in files else None
                    feats = await _gdb_layer(carto, spec, log, files)
                elif "carto" in spec:
                    log = PageLog("https://planninglabs.carto.com", kind="carto-pages") if apply else None
                    feats = await _carto_layer(carto, spec, log)
                elif "nysocrata" in spec:
                    log = PageLog("https://data.ny.gov", kind="socrata-pages") if apply else None
                    feats = await _nysocrata_layer(carto, spec, log)
                    if spec.get("colours_from"):        # the operator's own line colours, from its GTFS
                        colours = mt.gtfs_route_colours(await _gtfs(carto, spec["colours_from"], log))
                        for _g, props in feats:
                            svc = str(props.get("service", "")).strip()
                            props["color"] = colours.get(mt.SUBWAY_SERVICE_ROUTE.get(svc, svc))
                elif any(k in spec for k in ("gtfs_stops", "gtfs_stations", "gtfs_shapes")):
                    src = spec.get("gtfs_stops") or spec.get("gtfs_stations") or spec.get("gtfs_shapes")
                    log = PageLog(src[0] if isinstance(src, list) else src, kind="gtfs") if apply else None
                    if "gtfs_stops" in spec:
                        feats = mt.gtfs_stops([await _gtfs(carto, u, log) for u in spec["gtfs_stops"]])
                    elif "gtfs_stations" in spec:
                        feats = mt.gtfs_stations(await _gtfs(carto, spec["gtfs_stations"], log))
                    else:
                        feats = mt.gtfs_shapes(await _gtfs(carto, spec["gtfs_shapes"], log))
                else:
                    log = _pagelog() if apply else None
                    api.log = log
                    try:
                        feats = await _socrata_layer(api, spec)
                    finally:
                        api.log = None
                if isinstance(feats, StagedFile):      # a geodatabase layer, already in the stage format
                    lines[name] = feats
                    logs.append((name, log, feats.n))
                    print(f"  overlay {g}/{name}: {feats.n:,} features", flush=True)
                    continue
                if "grid" in spec:          # counted into squares (the Public safety map): no row is tiled on its own
                    placed = sum(1 for geom, _r in feats if geom and geom.get("coordinates"))
                    print(f"  overlay {g}/{name}: {len(feats):,} rows, {placed:,} with a point, counted into squares", flush=True)
                    feats = mt.grid_cells(feats, spec["grid"])
                staged = []
                for geom, raw in feats:
                    if not geom or not geom.get("coordinates"):
                        continue
                    props = raw if "grid" in spec else mt.overlay_props(spec, raw) if spec.get("fields") else {k: v for k, v in raw.items() if v}
                    if raw.get("color"):
                        props["color"] = raw["color"]
                    staged.append((geom, props))
                named, addressed = add_main_addresses([p for _g, p in staged], addresses)
                if named:
                    print(f"  overlay {g}/{name}: {addressed:,} of {named:,} features naming a building carry its main "
                          f"address ({named - addressed:,} label by BIN)", flush=True)
                rows = [json.dumps({"type": "Feature", "geometry": geom, "properties": props}, separators=(",", ":"))
                        for geom, props in staged]
                if not rows:
                    raise RuntimeError(f"{g}/{name}: 0 features")
                lines[name] = rows
                logs.append((name, log, len(rows)))
                print(f"  overlay {g}/{name}: {len(rows):,} features", flush=True)
        # ANY failure of one group skips that group, never the whole run: a corrupt GTFS zip (BadZipFile), a
        # body that is not JSON (ValueError), a missing field (KeyError) as well as our own RuntimeErrors
        # (review 2026-11-20 M10: only RuntimeError was caught, so the others aborted every stage).
        except Exception as e:  # noqa: BLE001
            print(f"  WARN: overlay {g} skipped this month ({type(e).__name__}: {e}); the rest are staged", flush=True)
            if skipped is not None:
                skipped.append((g, f"{type(e).__name__}: {e}"))
            continue
        if apply:
            os.makedirs(os.path.dirname(mt.overlay_stage_file(g, "x", base)), exist_ok=True)
            for name, rows in lines.items():
                out = mt.overlay_stage_file(g, name, base)
                if isinstance(rows, StagedFile):
                    shutil.move(rows.path, out + ".next")
                else:
                    with open(out + ".next", "w", encoding="utf-8") as fh:
                        fh.write("\n".join(rows) + "\n")
                os.replace(out + ".next", out)
            for name, log, n in logs:
                _save_manifest(base, f"overlay-{g}-{name}", log, "full", n, source_rows=n)
        done.append(g)
    for tmp, _gdbs in files.values():
        shutil.rmtree(tmp, ignore_errors=True)
    if not apply:
        print(f"  dry run: {len(done)} overlay groups would be staged. Nothing written.", flush=True)
        return len(done)
    if not done:
        raise RuntimeError("overlays: no group could be staged")
    # what build.sh tiles, from here, so the shell never keeps its own copy of mt.OVERLAYS: only the groups
    # staged WHOLE this run (a skipped group keeps last month's file out of current.json, never half of one)
    out = os.path.join(os.path.dirname(mt.overlay_stage_file("x", "x", base)), "overlays.json")
    with open(out + ".next", "w", encoding="utf-8") as fh:
        json.dump({g: {"minzoom": mt.OVERLAYS[g]["minzoom"], "layers": list(mt.OVERLAYS[g]["layers"]),
                       "keep_all": bool(mt.OVERLAYS[g].get("keep_all")),
                       "points": [n for n, sp in mt.OVERLAYS[g]["layers"].items() if sp.get("geometry") == "point"]}
                   for g in done}, fh)
    os.replace(out + ".next", out)
    return len(done)


PARTIAL = 3   # the exit status of a run that staged everything but some overlay groups


async def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--dataset", action="append", choices=sorted(mt.DATASETS) + sorted(mt.HEAT) + ["boundaries", "overlays"])
    a = ap.parse_args(argv)
    keys = a.dataset or sorted(mt.DATASETS)
    base = mt.tiles_dir()
    print(f"map tiles (stage): {'APPLY' if a.apply else 'DRY RUN'} {keys} → {base} at "
          f"{_now().isoformat(timespec='seconds')}", flush=True)
    api = Socrata()
    skipped, addresses = [], None
    try:
        if not a.dataset:
            keys = keys + sorted(mt.HEAT) + ["boundaries", "overlays"]
        extras = pluto_extras() if a.apply and any(k == "lots" or k in mt.HEAT for k in keys) else None
        if a.apply and any(k in ("buildings", "overlays") for k in keys):
            addresses = mainaddress.MainAddresses.from_copies()
            print(f"  main addresses: {addresses.total:,} buildings have one" if addresses.available else
                  "  main addresses: no footprints or PLUTO copy; buildings are labelled by BIN", flush=True)
        for k in keys:
            if k == "boundaries":
                stage_boundaries(a.apply, base)
            elif k == "overlays":
                await stage_overlays(api, a.apply, base, skipped=skipped, addresses=addresses)
            elif k in mt.HEAT:
                await stage_heat(api, k, a.apply, base, extras)
            else:
                await stage(api, k, a.apply, base, extras if k == "lots" else None,
                            addresses=addresses if k == "buildings" else None)
        if skipped:
            # PARTIAL: everything else is staged and is built, but the run must not read as a success
            # (map-tiles-refresh.sh builds on, then pings /fail) (review 2026-11-20 M10).
            print(f"PARTIAL: overlay groups skipped this month: {', '.join(g for g, _ in skipped)}", flush=True)
            return PARTIAL
        return 0
    finally:
        await api.close()
        if addresses is not None:
            addresses.close()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--gdb-read"]:          # the child process of _gdb_layer: one layer to a JSON-lines file
        _gdb, _layer, _fields, _out = sys.argv[2:6]
        try:
            _gdb_read(_gdb, _layer, json.loads(_fields), _out)
        except Exception as e:  # noqa: BLE001 — the parent reports the exit code; say why here
            print(f"  gdb read {_layer}: {e}", file=sys.stderr, flush=True)
            sys.exit(2)
        sys.exit(0)
    try:
        sys.exit(asyncio.run(main()))
    except RuntimeError as e:
        print(f"FAIL: {e}", flush=True)
        sys.exit(1)
