"""Copy PLUTO and the building footprints from NYC Open Data into Parquet.

    docker compose run --rm --no-deps -T --entrypoint python api refresh_building_copies.py            # dry run
    docker compose run --rm --no-deps -T --entrypoint python api refresh_building_copies.py --apply
    … --dataset pluto        (repeatable; default: both)

Which datasets and why: modules/buildingcopies.py (the building pages, map
convergence Phase 2, owner decision 2026-10-01). Files:
`<BUILDING_COPIES_DIR>/<key>.parquet` (default /data/building-copies) and
`state.json` beside them.

Always a FULL rebuild: PLUTO is re-released a few times a year and the footprints
change slowly, so there is no watermark to keep, and a rebuild is the only way a
row deleted at the source disappears. Monthly, from cron.

The machinery is refresh_district_copies.py's, imported, not copied: Socrata
paged by its row id (`:id`, keyset, 50,000 a page), staging parts, a refusal to
swap below 99% of the source's own count, a sorted write, one atomic rename.
⚠ A READER NEVER SEES HALF A FILE (`<file>.next`, then os.replace).
⚠ DRY RUN TOUCHES NOTHING: one page and the source count; no file, no directory.
⚠ ZERO IS A FAILURE: a load that copies no rows exits 1.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import datetime
import fcntl
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "modules"))
from modules import buildingcopies as bc  # noqa: E402
from refresh_district_copies import PAGE, MIN_SHARE, Socrata, _duck, _staging  # noqa: E402

SODA = "https://data.cityofnewyork.us/resource"


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _url(key):
    return f"{SODA}/{bc.DATASETS[key]['id']}.json"


def _select(key):
    """The columns asked of Socrata: a `point` dataset asks for its geometry, not the two columns made from it."""
    d = bc.DATASETS[key]
    if d.get("point"):
        return ":id, " + ", ".join([c for c in d["columns"] if c not in ("latitude", "longitude")] + [d["point"]])
    return ":id, " + ", ".join(d["columns"])


def _point(key, r):
    """A `point` dataset's row with latitude and longitude from its GeoJSON point (none when it has no point)."""
    g = r.get(bc.DATASETS[key].get("point") or "") or {}
    c = g.get("coordinates") if isinstance(g, dict) else None
    if c and len(c) >= 2:
        r = {**r, "longitude": c[0], "latitude": c[1]}
    return r


def _columns_sql(key):
    return "{" + ", ".join(f"'{c}': 'VARCHAR'" for c in bc.DATASETS[key]["columns"]) + "}"


def _write_part(con, key, rows, stage, n):
    """A page lands as a small zstd Parquet part, every column TEXT, BBLs normalised."""
    js = os.path.join(stage, f"page-{n:05d}.json")
    cols = bc.DATASETS[key]["columns"]
    with open(js, "w", encoding="utf-8") as fh:
        for r in rows:
            r = _point(key, r) if bc.DATASETS[key].get("point") else r
            fh.write(json.dumps({c: bc.normalize(c, r.get(c)) for c in cols}))
            fh.write("\n")
    con.execute(f"COPY (SELECT * FROM read_json('{js}', format='newline_delimited', columns={_columns_sql(key)})) "
                f"TO '{os.path.join(stage, f'part-{n:05d}.parquet')}' (FORMAT parquet, COMPRESSION zstd)")
    os.remove(js)


def _publish(con, key, stage, base):
    """Sorted on the lookup key (row-group pruning makes a one-lot read milliseconds),
    rows with no key dropped, then swapped in atomically."""
    k = bc.DATASETS[key]["key"]
    final = bc.copy_file(key, base)
    nxt = final + ".next"
    con.execute(f"COPY (SELECT * FROM read_parquet('{stage}/part-*.parquet') WHERE \"{k}\" IS NOT NULL "
                f"ORDER BY \"{k}\") TO '{nxt}' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE {bc.COPY_ROW_GROUP})")
    n = con.execute(f"SELECT count(*) FROM read_parquet('{nxt}')").fetchone()[0]
    os.replace(nxt, final)
    return n


def _save_state(base, key, **fields):
    path = bc.state_file(base)
    try:
        with open(path, encoding="utf-8") as fh:
            state = json.load(fh)
    except FileNotFoundError:
        state = {}
    state[key] = {**state.get(key, {}), **fields}
    with open(path + ".next", "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=1, sort_keys=True)
    os.replace(path + ".next", path)


async def _count(api, key):
    r = await api.get(_url(key), {"$select": "count(*) AS n"})
    return int(r[0]["n"])


async def full(api, key, apply, base):
    final = bc.copy_file(key, base)
    src = await _count(api, key)
    print(f"  {key}: source holds {src:,} rows → {final}", flush=True)
    if not apply:
        first = await api.get(_url(key), {"$select": _select(key), "$order": ":id", "$limit": "3"})
        print(f"  dry run: would page {src:,} rows in {-(-src // PAGE)} pages of {PAGE:,}; first row "
              f"{({c: first[0].get(c) for c in bc.DATASETS[key]['columns'][:4]} if first else None)}. Nothing written.")
        return 0
    con = _duck(base)
    last, total, t0, n = None, 0, _now(), 0
    with _staging(base, key) as stage:
        while True:
            p = {"$select": _select(key), "$order": ":id", "$limit": str(PAGE)}
            if last:
                p["$where"] = f":id > '{last}'"   # Socrata's own id, fed back verbatim
            rows = await api.get(_url(key), p)
            if not rows:
                break
            _write_part(con, key, rows, stage, n)
            n += 1
            total += len(rows)
            last = rows[-1][":id"]
            print(f"    {total:,} / {src:,}  ({(_now() - t0).seconds}s)", flush=True)
            if len(rows) < PAGE:
                break
        if total == 0:
            raise RuntimeError(f"{key}: the load copied 0 rows")
        if total < MIN_SHARE * src:
            raise RuntimeError(f"{key}: copied {total:,} of {src:,} source rows (<{MIN_SHARE:.0%}); not swapping")
        written = _publish(con, key, stage, base)
    version = None
    if key == "pluto":
        v = con.execute(f"SELECT max(version) FROM read_parquet('{final}')").fetchone()
        version = v[0] if v else None
    con.close()
    if written < MIN_SHARE * total:
        raise RuntimeError(f"{key}: wrote {written:,} rows of {total:,} fetched (rows with no key dropped)")
    _save_state(base, key, rows=written, fetched=total, source_rows=src, version=version,
                last_success=_now().isoformat(), bytes=os.path.getsize(final))
    print(f"  ✓ {key}: {written:,} rows swapped in ({os.path.getsize(final) / 1e6:,.0f} MB)"
          f"{f', release {version}' if version else ''} ({(_now() - t0).seconds}s)", flush=True)
    return written


@contextlib.contextmanager
def _lock(base):
    with open(os.path.join(base, ".lock"), "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("another refresh_building_copies.py is running")
        yield


async def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--dataset", action="append", choices=sorted(bc.DATASETS))
    a = ap.parse_args(argv)
    keys = a.dataset or sorted(bc.DATASETS)
    base = bc.copies_dir()
    print(f"building copies: {'APPLY' if a.apply else 'DRY RUN'} {keys} → {base} at "
          f"{_now().isoformat(timespec='seconds')}", flush=True)
    api = Socrata()
    try:
        if not a.apply:
            for k in keys:
                await full(api, k, False, base)
            return 0
        os.makedirs(base, exist_ok=True)
        with _lock(base):
            for k in keys:
                await full(api, k, True, base)
        return 0
    finally:
        await api.close()


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except RuntimeError as e:
        print(f"FAIL: {e}", flush=True)
        sys.exit(1)
