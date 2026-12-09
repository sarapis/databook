"""A district's week in counts, read from the district tabs' Parquet copies (docs/FOLLOWING-EXPANSION-PLAN.md §6,
§6a; the `districts` follow detector, build_follow_events.py).

The copies are modules/opendata's `store: copy` files (refresh_district_copies.py), read here with the tabs' OWN
filters (`opendata.where_duck`), so a follower's weekly line and the district page count the same rows. A stream that
is not a copy (311, owner 2026-12-03) is one live Socrata count with the tab's own SoQL filter. Sync DuckDB and
urllib: this runs in the batch job, never on the api's event loop.
"""
from __future__ import annotations

import datetime as dt
import math
import json
import os

try:  # the batch job imports it as `modules.districtweek`
    from . import follows as fl, opendata as od
except ImportError:  # loaded by path (tests): the test sets `fl` and `od`, its own by-path copies
    fl = od = None


LIVE_TIMEOUT = 180      # seconds: a weekly count took 1-8s on 12-03, and 113s on a cold first call
LIVE_GIVE_UP = 2        # failures in a row before a live stream stops asking this run (Socrata down: not N x 180s)
# A copy counts a week only when its newest row reaches that week's Friday: a stream the City publishes late (NYPD's
# complaints are QUARTERLY: newest 09-30 on 12-04) has not published the week, and its count is not 0 but unknown.
# Until 12-05 a precinct's weekly line said "0 NYPD complaints reported" for every week since 10-01.
COVERS_THROUGH_DAY = 4  # Monday + 4 = Friday


# The newest row is read up to TODAY and in the stream's own unit (fl.COUNT_UNIT): rodent inspections hold rows dated
# 2045-08-28 (x12) and 2029-01-01, "Treatments / Bait applied", so a plain max() read every week as covered while the
# real newest inspection was 11-28 (review 2026-12-05).


def _through(week: dt.date) -> str:
    return (week + dt.timedelta(days=COVERS_THROUGH_DAY)).isoformat()


def _covers(con, path: str, col: str, week: dt.date, key: str | None = None, today: dt.date | None = None) -> bool:
    tomorrow = ((today or dt.date.today()) + dt.timedelta(days=1)).isoformat()
    unit = f" AND ({fl.COUNT_UNIT[key]})" if key in fl.COUNT_UNIT else ""
    newest = con.execute(f'SELECT max("{col}") FROM read_parquet(\'{path}\') WHERE "{col}" < ?{unit}', [tomorrow]).fetchone()[0]
    return bool(newest) and str(newest)[:10] >= _through(week)


REACHED_TRIES, REACHED_BACKOFF = 3, 20     # seconds; Socrata's 503s on 12-05 came and went within a minute


def socrata_reached(key: str, since: str, today: dt.date) -> str | None:
    """The date of ONE row of a live stream dated from `since` (the week's Friday) up to today, or None: whether the
    source has published that far (evictions are filed after the fact; a week read before they are is not 0 but
    unknown). Raises on any failure. A bounded range read of one row: 311 holds tens of millions of rows, and Socrata
    refuses max() or a sort over all of them (12-05: an instant 503, while this answers)."""
    import time
    order = od.DATASETS[key]["order"]
    params = {"$select": f"{order} AS d", "$limit": 1,
              "$where": f"{order} >= '{since}' AND {order} < '{(today + dt.timedelta(days=1)).isoformat()}'"}
    for attempt in range(REACHED_TRIES):
        try:
            rows = _socrata(key, params)
            return (rows[0].get("d") if rows else None) or None
        except Exception:  # noqa: BLE001 - retried: a week's line is written once, so one 503 would lose the stream
            if attempt == REACHED_TRIES - 1:
                raise
            time.sleep(REACHED_BACKOFF * (attempt + 1))


def _live_covers(key: str, week: dt.date, today: dt.date, newest) -> bool:
    """Whether a live stream has published through the week's Friday. A failed read is not covered (left out).
    `newest(key, today)` (tests) gives the source's newest date instead of asking Socrata."""
    try:
        n = newest(key, today) if newest else socrata_reached(key, _through(week), today)
    except Exception:  # noqa: BLE001 - left out of the line (reported as unread), never said as 0
        return False
    return bool(n) and str(n)[:10] >= _through(week)


def _socrata(key: str, params: dict) -> list:
    """One live read from NYC Open Data. Raises on any failure. Sync: the batch job only. Credentials only ever go
    to Socrata."""
    import base64
    import urllib.parse
    import urllib.request
    url = od.resource_url(key) + "?" + urllib.parse.urlencode(params)
    assert od.is_socrata(url), url
    headers = {"Accept": "application/json", "User-Agent": "databook.nyc follow counts"}
    cred = od.socrata_credentials()
    if cred and cred[0] == "basic":
        headers["Authorization"] = "Basic " + base64.b64encode(f"{cred[1]}:{cred[2]}".encode()).decode()
    elif cred:
        headers["X-App-Token"] = cred[1]
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=LIVE_TIMEOUT) as r:
        return json.loads(r.read())


def socrata_count(key: str, where: str) -> int:
    """One live count (a stream that is not a copy: 311, evictions, restaurant inspections), in the stream's own
    unit. Raises on any failure, so the caller leaves the stream out of that line (never 0)."""
    return int(_socrata(key, od.follow_count_params(key, where))[0]["n"])


def socrata_points(key: str, where: str) -> list:
    """A live stream's week as [(lat, lng)], one per unit, None for a unit with no point. Raises on any failure."""
    out = []
    for r in _socrata(key, od.follow_points_params(key, where)):
        try:
            out.append((float(r["lat"]), float(r["lng"])))
        except (KeyError, TypeError, ValueError):
            out.append(None)
    return out


def _in_nyc(p) -> bool:
    return p is not None and 40.4 <= p[0] <= 41 and -74.3 <= p[1] <= -73.6


def _live(key: str, where: str, lo: str, hi: str, get) -> int | None:
    order = od.DATASETS[key]["order"]
    try:
        return int((get or socrata_count)(key, f"({where}) AND {order} >= '{lo}' AND {order} < '{hi}'"))
    except Exception:  # noqa: BLE001 - left out of the line (reported as unread), never said as 0
        return None


def count_copies(targets: list, week: dt.date, base: str | None = None, get=None, newest=None,
                 today: dt.date | None = None) -> tuple[dict, list]:
    """({district: [(copy key, n, sub)]}, [unreadable copy keys]). Sync DuckDB: this is a batch job, never the
    api's loop. A copy with no state (no finished --full), no file, or without the type's filter columns is
    skipped for that district, as the district tab reads live meanwhile (routers/districtdata._copy_query)."""
    import duckdb
    try:
        with open(od.copy_state_file(base), encoding="utf-8") as fh:
            state = json.load(fh)
    except (FileNotFoundError, ValueError):
        state = {}
    lo, hi = week.isoformat(), (week + dt.timedelta(days=7)).isoformat()
    out, unread = {t: [] for t in targets}, []
    con = duckdb.connect()
    try:
        con.execute("SET memory_limit='1GB'; SET threads=2;")
        for key, _, col, sub in fl.COUNT_STREAMS:
            if not od.is_copy(key):
                # A live stream (311, owner 2026-12-03): one count per district, with the tab's own SoQL filter,
                # once the source has published through the week (evictions are filed late).
                if not _live_covers(key, week, today or dt.date.today(), newest):
                    unread.append(key)
                    continue
                failed, in_a_row = False, 0
                for t in targets:
                    if in_a_row >= LIVE_GIVE_UP:
                        break
                    dt_, _, did = t.partition(":")
                    where = od.where_clause(key, dt_, did)
                    if not where:
                        continue
                    n = _live(key, where, lo, hi, get)
                    if n is None:
                        failed, in_a_row = True, in_a_row + 1
                    else:
                        in_a_row = 0
                        out[t].append((key, n, None))
                if failed:
                    unread.append(key)
                continue
            path = od.copy_file(key, base)
            if not state.get(key) or not os.path.exists(path):
                unread.append(key)
                continue
            if not _covers(con, path, col, week, key, today):
                unread.append(key)          # not published that far yet: left out, never 0
                continue
            have = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{path}')").fetchall()}
            for t in targets:
                dt_, _, did = t.partition(":")
                built = od.where_duck(key, dt_, did)
                if not built or not set(od.DATASETS[key]["where"][dt_].columns) <= have:
                    continue
                where, params = built
                sub_sql = f", count(*) FILTER (WHERE {sub[1]})" if sub else ""
                unit = f" AND ({fl.COUNT_UNIT[key]})" if key in fl.COUNT_UNIT else ""
                row = con.execute(f'SELECT count(*){sub_sql} FROM read_parquet(\'{path}\') WHERE {where}{unit} '
                                  f'AND "{col}" >= ? AND "{col}" < ?', params + [lo, hi]).fetchone()
                out[t].append((key, int(row[0]), int(row[1]) if sub else None))
    finally:
        con.close()
    return out, unread


def count_near(places: dict, week: dt.date, base: str | None = None, get=None, points=None, newest=None,
               today: dt.date | None = None) -> tuple[dict, list]:
    """({place: [(copy key, n, sub)]}, [unread copy keys]) for `near` follows (§6b): `places` is
    {place id: (lat, lng, radius in miles)}. Each copy's week is read ONCE (its rows with a point), then each place
    counts the rows within its radius (a bounding box, then the haversine distance). A copy with no state, no file,
    no point columns, or fewer than fl.NEAR_POINT_SHARE of the week's rows with a point is left out (never 0).
    Sync DuckDB: the batch job only."""
    import duckdb
    try:
        with open(od.copy_state_file(base), encoding="utf-8") as fh:
            state = json.load(fh)
    except (FileNotFoundError, ValueError):
        state = {}
    lo, hi = week.isoformat(), (week + dt.timedelta(days=7)).isoformat()
    streams = {k: (col, sub) for k, _, col, sub in fl.COUNT_STREAMS}
    out, unread = {p: [] for p in places}, []
    con = duckdb.connect()
    try:
        con.execute("SET memory_limit='1GB'; SET threads=2;")
        for key in fl.NEAR_COUNT_STREAMS:
            col, sub = streams[key]
            if not od.is_copy(key) and not _live_covers(key, week, today or dt.date.today(), newest):
                unread.append(key)
                continue
            if not od.is_copy(key) and not od.DATASETS[key].get("near_point"):
                # A live stream with lat/lng columns but no Socrata point (evictions, restaurant inspections): the
                # week's points are fetched ONCE, then each place counts those within its radius, as a copy does.
                order = od.DATASETS[key]["order"]
                try:
                    pts = (points or socrata_points)(key, f"{order} >= '{lo}' AND {order} < '{hi}'")
                except Exception:  # noqa: BLE001 - left out of every place's line (reported as unread), never 0
                    unread.append(key)
                    continue
                inside = [p for p in pts if _in_nyc(p)]
                if not pts or len(inside) / len(pts) < fl.NEAR_POINT_SHARE:
                    unread.append(key)
                    continue
                for p, (lat, lng, r) in places.items():
                    out[p].append((key, sum(1 for a, b in inside if fl.miles_between(lat, lng, a, b) <= float(r)), None))
                continue
            if not od.is_copy(key):
                # A live stream (311): one count per place, `within_circle` over the source's own point column.
                failed, in_a_row = False, 0
                for p, (lat, lng, r) in places.items():
                    if in_a_row >= LIVE_GIVE_UP:
                        break
                    meters = round(float(r) * 1609.344)
                    n = _live(key, f"within_circle({od.DATASETS[key]['near_point']}, {float(lat):.5f}, {float(lng):.5f}, {meters})",
                              lo, hi, get)
                    if n is None:
                        failed, in_a_row = True, in_a_row + 1
                    else:
                        in_a_row = 0
                        out[p].append((key, n, None))
                if failed:
                    unread.append(key)
                continue
            lat_c, lng_c = od.DATASETS[key].get("points") or (None, None)
            path = od.copy_file(key, base)
            if not lat_c or not state.get(key) or not os.path.exists(path):
                unread.append(key)
                continue
            have = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{path}')").fetchall()}
            if not {lat_c, lng_c} <= have:
                unread.append(key)
                continue
            if not _covers(con, path, col, week, key, today):
                unread.append(key)
                continue
            sub_sql = f"({sub[1]})" if sub else "false"
            con.execute("DROP TABLE IF EXISTS wk")
            con.execute(f'CREATE TEMP TABLE wk AS SELECT TRY_CAST("{lat_c}" AS DOUBLE) AS lat, '
                        f'TRY_CAST("{lng_c}" AS DOUBLE) AS lng, {sub_sql} AS s FROM read_parquet(\'{path}\') '
                        f'WHERE "{col}" >= ? AND "{col}" < ?' + (f" AND ({fl.COUNT_UNIT[key]})" if key in fl.COUNT_UNIT else ""),
                        [lo, hi])
            total, pointed = con.execute("SELECT count(*), count(*) FILTER (WHERE lat BETWEEN 40.4 AND 41 "
                                         "AND lng BETWEEN -74.3 AND -73.6) FROM wk").fetchone()
            if not total or pointed / total < fl.NEAR_POINT_SHARE:
                unread.append(key)
                continue
            for p, (lat, lng, r) in places.items():
                dlat = float(r) * fl.MILE_DEG_LAT
                dlng = dlat / math.cos(math.radians(float(lat)))
                row = con.execute(
                    "SELECT count(*), count(*) FILTER (WHERE s) FROM wk WHERE lat BETWEEN ? AND ? AND lng BETWEEN ? AND ? "
                    "AND 3958.8 * 2 * asin(sqrt(pow(sin(radians(lat - ?) / 2), 2) + cos(radians(?)) * cos(radians(lat)) "
                    "* pow(sin(radians(lng - ?) / 2), 2))) <= ?",
                    [lat - dlat, lat + dlat, lng - dlng, lng + dlng, lat, lat, lng, float(r)]).fetchone()
                out[p].append((key, int(row[0]), int(row[1]) if sub else None))
    finally:
        con.close()
    return out, unread


# ── a quarterly stream's newest quarter (NYPD's complaints: the source is published once a quarter) ──────────────
QUARTER_STREAMS = (("nypd-complaints", "rpt_dt", "\"law_cat_cd\" = 'FELONY'"),)


def last_quarter(newest: dt.date) -> dt.date:
    """The first day of the last calendar quarter that ENDS on or before `newest` (09-30 → July 1; 10-02 → July 1)."""
    q = dt.date(newest.year, 3 * ((newest.month - 1) // 3) + 1, 1)       # the quarter `newest` falls in
    nxt = dt.date(q.year + (q.month == 10), (q.month + 2) % 12 + 1, 1)
    if newest >= nxt - dt.timedelta(days=1):
        return q                                                         # newest is that quarter's last day
    return dt.date(q.year - (q.month == 1), (q.month - 4) % 12 + 1, 1)


def quarter_end(q: dt.date) -> dt.date:
    return dt.date(q.year + (q.month == 10), (q.month + 2) % 12 + 1, 1)  # the day after the quarter


def count_quarters(targets: list, base: str | None = None) -> tuple[dict, list]:
    """({copy key: (quarter start, {district: (n, sub)})}, [unread keys]) for each quarterly stream: its newest FULL
    quarter, counted with the district tab's own filters. A copy with no state or file, or with no row in that quarter
    (the source is year to date: NYPD empties it in January), is unread, never 0. Sync DuckDB: the batch job only."""
    import duckdb
    try:
        with open(od.copy_state_file(base), encoding="utf-8") as fh:
            state = json.load(fh)
    except (FileNotFoundError, ValueError):
        state = {}
    out, unread = {}, []
    con = duckdb.connect()
    try:
        con.execute("SET memory_limit='1GB'; SET threads=2;")
        for key, col, sub in QUARTER_STREAMS:
            path = od.copy_file(key, base)
            if not state.get(key) or not os.path.exists(path):
                unread.append(key)
                continue
            newest = con.execute(f'SELECT max("{col}") FROM read_parquet(\'{path}\')').fetchone()[0]
            try:
                q = last_quarter(dt.date.fromisoformat(str(newest)[:10]))
            except ValueError:
                unread.append(key)
                continue
            lo, hi = q.isoformat(), quarter_end(q).isoformat()
            if not con.execute(f'SELECT count(*) FROM read_parquet(\'{path}\') WHERE "{col}" >= ? AND "{col}" < ?',
                               [lo, hi]).fetchone()[0]:
                unread.append(key)
                continue
            have = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{path}')").fetchall()}
            counts = {}
            for t in targets:
                dt_, _, did = t.partition(":")
                built = od.where_duck(key, dt_, did)
                if not built or not set(od.DATASETS[key]["where"][dt_].columns) <= have:
                    continue
                where, params = built
                row = con.execute(f'SELECT count(*), count(*) FILTER (WHERE {sub}) FROM read_parquet(\'{path}\') '
                                  f'WHERE {where} AND "{col}" >= ? AND "{col}" < ?', params + [lo, hi]).fetchone()
                counts[t] = (int(row[0]), int(row[1]))
            out[key] = (q, counts)
    finally:
        con.close()
    return out, unread
