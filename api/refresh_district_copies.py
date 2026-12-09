"""Copy the slow NYC Open Data datasets behind the district tabs into Parquet.

    docker compose exec -T -w /app api python refresh_district_copies.py            # dry run
    docker compose exec -T -w /app api python refresh_district_copies.py --apply    # incremental
    docker compose exec -T -w /app api python refresh_district_copies.py --full --apply
    … --dataset hpd-violations        (repeatable; default: every `store: copy` dataset)

Which datasets, and why a Parquet file rather than a Postgres table:
`modules/opendata.py`, "copies". Files: `<DISTRICT_COPIES_DIR>/<key>.parquet`
(default /data/district-copies, the lake mount) and `state.json` beside them.

  --full         rebuild the file from nothing: page the whole dataset by Socrata's
                 row id (`:id`, keyset, 50,000 a page) into staging parts, refuse to
                 swap unless they hold at least 99% of the source's own count, write
                 the file sorted, then swap it in with one rename. Run weekly — a row
                 DELETED at the source never appears as an update, so only a rebuild
                 drops it.
  (default)      incremental: every row whose `:updated_at` is newer than the stored
                 watermark, merged over the file on the row id and the file rewritten
                 (HPD, 11.3M rows: 19s measured). Refuses to run before a --full.

⚠ Socrata is always paged UNFILTERED by date. Measured 2026-09-29: the same 50,000-row
HPD page took 4s plain and 15-132s with an `inspectiondate >=` filter.
⚠ A READER NEVER SEES HALF A FILE: every write goes to `<file>.next` and lands with
os.replace (atomic on one filesystem); an open reader keeps the old inode.
⚠ DRY RUN TOUCHES NOTHING: no file, no directory; it fetches one page and the source
counts and says what --apply would do (CLAUDE.md: dry runs run no DDL).
⚠ ZERO IS A FAILURE, NOT A QUIET DAY: a full load that copies no rows exits 1, and an
incremental run exits 1 when the source has not changed for `opendata.stale_days(key)`:
3 days for the daily-published sets (a still source is the signal, dataset-staleness.sh's rule), the
publisher's own cadence plus slack for the quarterly, monthly and annual ones.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import datetime
import fcntl
import json
import os
import shutil
import sys

import aiohttp
import duckdb

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "modules"))
from modules import opendata  # noqa: E402
from modules.pagelog import PageLog  # noqa: E402
from modules.errfmt import exc_str  # noqa: E402

PAGE = 50_000
MIN_SHARE = 0.99      # a full load must hold this share of the source's count
RETRIES = 5
# A batch job, so more than a request gets (they run at 1 GB); spills past it.
DUCK_MEMORY = os.environ.get("DISTRICT_COPIES_DUCK_MEMORY", "2GB")


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


class Socrata:
    def __init__(self):
        # Every URL this loader calls is Socrata's, so credentials may sit on the
        # session (the router, which also calls FactFinder, adds them per request).
        headers = {"Accept": "application/json", "User-Agent": "databook.nyc district copies"}
        auth = None
        cred = opendata.socrata_credentials()
        if cred and cred[0] == "basic":
            auth = aiohttp.BasicAuth(cred[1], cred[2])
        elif cred:
            headers["X-App-Token"] = cred[1]
        print(f"  socrata credentials: {cred[0] if cred else 'none (anonymous)'}", flush=True)
        self.session = aiohttp.ClientSession(headers=headers, auth=auth, timeout=aiohttp.ClientTimeout(total=300))
        # A modules.pagelog.PageLog while a load pages a dataset (None otherwise, so
        # count queries are not evidence): each page's exact bytes, logged before parsing.
        self.log = None

    async def get(self, url, params):
        delay = 5
        for attempt in range(1, RETRIES + 1):
            try:
                async with self.session.get(url, params=params) as r:
                    if r.status == 200:
                        body = await r.read()
                        data = json.loads(body)          # a cut-off body raises ValueError: retried
                        if self.log is not None:
                            await self.log.add_async(str(r.url), body)
                        return data
                    body = (await r.text())[:200]
                    if r.status < 500 and r.status != 429:
                        raise RuntimeError(f"HTTP {r.status}: {body}")
                    err = f"HTTP {r.status}: {body}"
            # ⚠ ValueError: a 200 whose body is CUT OFF mid-string (JSONDecodeError).
            # Measured 2026-09-29: it ended an HPD full load at 3.1M of 11.3M rows,
            # 7.5 minutes in, where one retry would have carried on.
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
                err = exc_str(e)
            if attempt == RETRIES:
                raise RuntimeError(f"gave up after {RETRIES} tries: {err}")
            print(f"    retry {attempt}/{RETRIES - 1} in {delay}s: {err}", flush=True)
            await asyncio.sleep(delay)
            delay *= 2

    async def count(self, key, where=None):
        p = {"$select": "count(*) AS n"}
        if where:
            p["$where"] = where
        r = await self.get(opendata.resource_url(key), p)
        return int(r[0]["n"])

    async def close(self):
        await self.session.close()


# ── Socrata rows → staging parts ─────────────────────────────────────────────

def _select(key):
    return ":id, :updated_at, " + ", ".join(opendata.copy_columns(key)[1:])


def _record(key, row):
    """One Socrata row as a copy row: `sid` is Socrata's row id, `_u` its
    :updated_at (staging only — it orders duplicates, and is not kept)."""
    order = opendata.DATASETS[key]["order"]
    out = {"sid": row.get(":id"), "_u": row.get(":updated_at")}
    for c in opendata.copy_columns(key)[1:]:
        v = None if row.get(c) is None else str(row[c])
        out[c] = opendata.normalize_order(key, v) if c == order else v
    return out


def _columns(key, staging=False):
    cols = opendata.copy_columns(key)
    if staging:
        cols = cols[:1] + ["_u"] + cols[1:]
    return "{" + ", ".join(f"'{c}': 'VARCHAR'" for c in cols) + "}"


def _duck(base):
    con = duckdb.connect()
    tmp = os.path.join(base, ".tmp")
    os.makedirs(tmp, exist_ok=True)
    con.execute(f"SET memory_limit='{DUCK_MEMORY}'; SET threads=2; SET preserve_insertion_order=false; "
                f"SET temp_directory='{tmp}'")
    return con


def _write_part(con, key, rows, stage, n):
    """A page lands as a small zstd Parquet part (through NDJSON: the image has no
    pandas/pyarrow, and DuckDB reads JSON with every column declared TEXT)."""
    js = os.path.join(stage, f"page-{n:05d}.json")
    with open(js, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(_record(key, r)))
            fh.write("\n")
    con.execute(f"COPY (SELECT * FROM read_json('{js}', format='newline_delimited', "
                f"columns={_columns(key, staging=True)})) "
                f"TO '{os.path.join(stage, f'part-{n:05d}.parquet')}' (FORMAT parquet, COMPRESSION zstd)")
    os.remove(js)


def _publish(con, key, select_sql, base):
    """Write the copy file sorted, check it, and swap it in atomically."""
    final = opendata.copy_file(key, base)
    nxt = final + ".next"
    cols = ", ".join(f'"{c}"' for c in opendata.copy_columns(key))
    con.execute(f"COPY (SELECT {cols} FROM ({select_sql}) ORDER BY {opendata.copy_sort(key)}) "
                f"TO '{nxt}' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE {opendata.COPY_ROW_GROUP})")
    n = con.execute(f"SELECT count(*) FROM read_parquet('{nxt}')").fetchone()[0]
    os.replace(nxt, final)
    return n


# ── state: one JSON file ─────────────────────────────────────────────────────

def load_state(base):
    try:
        with open(opendata.copy_state_file(base), encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return {}


def _save_state(base, key, **fields):
    state = load_state(base)
    state.setdefault(key, {}).update(fields)
    path = opendata.copy_state_file(base)
    with open(path + ".next", "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=1, sort_keys=True)
    os.replace(path + ".next", path)


@contextlib.contextmanager
def _staging(base, key):
    stage = os.path.join(base, f".stage-{key}")
    shutil.rmtree(stage, ignore_errors=True)
    os.makedirs(stage)
    try:
        yield stage
    finally:
        shutil.rmtree(stage, ignore_errors=True)


# ── the two modes ────────────────────────────────────────────────────────────

def _pagelog():
    return PageLog("https://data.cityofnewyork.us", kind="socrata-pages")


def _save_manifest(base, key, log, mode, rows, **meta):
    """This load's page manifest, beside the copies: <base>/_provenance/<key>.<mode>.jsonl.
    record_lake_provenance.py turns it into one provenance record (owner, 2026-10-05:
    a manifest per fetch), so this loader stays off Postgres (test_the_copies_never_
    touch_postgres). A FULL load is the copy's citable source (status 'success'); an
    INCREMENTAL one fetched only the changed rows (status 'incremental'), so it is
    never read as "the file this copy came from". Never fails the load."""
    if log is None or not log.pages:
        return
    try:
        d = os.path.join(base, "_provenance")
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, f"{key}.{mode}.jsonl")
        tmp = path + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(log.manifest(table=f"copy:{key}", records=rows, mode=mode,
                                  status="success" if mode == "full" else "incremental", **meta))
        os.replace(tmp, path)
    except Exception as e:  # noqa: BLE001
        print(f"  ⚠ {key}: page manifest not written: {exc_str(e)}", flush=True)


async def full(api, key, apply, base):
    final = opendata.copy_file(key, base)
    src = await api.count(key)
    print(f"  {key}: source holds {src:,} rows → {final}", flush=True)
    if not apply:
        first = await api.get(opendata.resource_url(key), {"$select": _select(key), "$order": ":id", "$limit": "5"})
        print(f"  dry run: would page {src:,} rows in {-(-src // PAGE)} pages of {PAGE:,}; "
              f"first row id {first[0][':id'] if first else None}. Nothing written.")
        return 0
    con = _duck(base)
    last, total, watermark, t0, n = None, 0, "", _now(), 0
    log = _pagelog()
    api.log = log
    with _staging(base, key) as stage:
        while True:
            p = {"$select": _select(key), "$order": ":id", "$limit": str(PAGE)}
            if last:
                p["$where"] = f":id > '{last}'"   # Socrata's own id, fed back verbatim
            rows = await api.get(opendata.resource_url(key), p)
            if not rows:
                break
            _write_part(con, key, rows, stage, n)
            n += 1
            total += len(rows)
            last = rows[-1][":id"]
            watermark = max([watermark] + [r.get(":updated_at") or "" for r in rows])
            print(f"    {total:,} / {src:,}  ({(_now() - t0).seconds}s)", flush=True)
            if len(rows) < PAGE:
                break
        if total == 0:
            raise RuntimeError(f"{key}: the full load copied 0 rows")
        if total < MIN_SHARE * src:
            raise RuntimeError(f"{key}: copied {total:,} of {src:,} source rows (<{MIN_SHARE:.0%}); not swapping")
        written = _publish(con, key, f"SELECT * FROM read_parquet('{stage}/part-*.parquet')", base)
    api.log = None
    con.close()
    if written != total:
        raise RuntimeError(f"{key}: wrote {written:,} rows, fetched {total:,}")
    _save_state(base, key, watermark=watermark, rows=written, source_rows=src, mode="full",
                last_success=_now().isoformat(), last_source_change=watermark,
                bytes=os.path.getsize(final))
    print(f"  ✓ {key}: {written:,} rows swapped in ({os.path.getsize(final) / 1e6:,.0f} MB); "
          f"watermark {watermark} ({(_now() - t0).seconds}s)", flush=True)
    _save_manifest(base, key, log, "full", written, source_rows=src, watermark=watermark)
    return written


async def incremental(api, key, apply, base):
    """⚠⚠ DRIVEN BY THE ROWS, NEVER BY A COUNT. Measured 2026-09-29: Socrata
    caches identical queries, so `count(*) WHERE :updated_at > W` answered 3,448
    on one call and 0 on the next while the row query for the same predicate
    returned rows updated minutes earlier. A count gate would skip real updates
    (or claim changes it then cannot fetch), so this pages the rows themselves
    and the staleness check reads OUR record of the last run that found any."""
    final = opendata.copy_file(key, base)
    st = load_state(base).get(key)
    if not st or not os.path.exists(final):
        raise RuntimeError(f"{key}: no copy yet — run with --full --apply first")
    wm = st["watermark"]

    def page(offset):
        return api.get(opendata.resource_url(key), {
            "$select": _select(key), "$where": f":updated_at > '{wm}'",
            "$order": ":updated_at, :id", "$limit": str(PAGE), "$offset": str(offset)})

    if not apply:
        first = await page(0)
        more = " or more" if len(first) == PAGE else ""
        print(f"  {key}: {len(first):,}{more} rows changed at the source since {wm}; "
              f"dry run: would merge them into {final}. Nothing written.", flush=True)
        return 0
    con = _duck(base)
    done, offset, new_wm, n, t0 = 0, 0, wm, 0, _now()
    log = _pagelog()
    api.log = log
    with _staging(base, key) as stage:
        while True:
            rows = await page(offset)
            if not rows:
                break
            _write_part(con, key, rows, stage, n)
            n += 1
            done += len(rows)
            new_wm = max([new_wm] + [r.get(":updated_at") or "" for r in rows])
            offset += len(rows)
            if len(rows) < PAGE:
                break
        api.log = None
        if done == 0:
            con.close()
            last_change = st.get("last_source_change") or wm
            age = (_now() - datetime.datetime.fromisoformat(last_change.replace("Z", "+00:00"))).days
            print(f"  {key}: no rows changed since {wm} (last change {last_change}, {age}d ago)", flush=True)
            if age >= opendata.stale_days(key):
                raise RuntimeError(f"{key}: the source has not changed in {age} days (since {last_change})")
            # A quiet day still CHECKED the copy: `last_success` is the "copy as of"
            # date the page shows, so it moves; `last_source_change` does not.
            _save_state(base, key, last_success=_now().isoformat())
            return 0
        # Offset paging over a moving set can return a row twice: keep its newest.
        delta = (f"SELECT * EXCLUDE (_u, _rn) FROM (SELECT *, row_number() OVER "
                 f"(PARTITION BY sid ORDER BY _u DESC) AS _rn FROM read_parquet('{stage}/part-*.parquet')) "
                 f"WHERE _rn = 1")
        written = _publish(con, key,
                           f"SELECT * FROM read_parquet('{final}') WHERE sid NOT IN (SELECT sid FROM ({delta})) "
                           f"UNION ALL BY NAME {delta}", base)
    con.close()
    _save_state(base, key, watermark=new_wm, rows=written, mode="incremental",
                last_success=_now().isoformat(), last_source_change=new_wm,
                bytes=os.path.getsize(final))
    print(f"  ✓ {key}: merged {done:,}; copy now {written:,} rows; watermark {new_wm} "
          f"({(_now() - t0).seconds}s)", flush=True)
    _save_manifest(base, key, log, "incremental", done, since=wm, watermark=new_wm)
    return done


@contextlib.contextmanager
def _lock(base):
    """One loader at a time: the daily cron and a hand-run --full share the staging."""
    with open(os.path.join(base, ".lock"), "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("another refresh_district_copies.py is running")
        yield


async def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--dataset", action="append", choices=opendata.copy_keys())
    a = ap.parse_args(argv)
    keys = a.dataset or opendata.copy_keys()
    base = opendata.copies_dir()
    print(f"district copies: {'FULL' if a.full else 'incremental'} {'APPLY' if a.apply else 'DRY RUN'} "
          f"{keys} → {base} at {_now().isoformat(timespec='seconds')}", flush=True)
    if a.apply:
        os.makedirs(base, exist_ok=True)
    api = Socrata()
    failed = []
    try:
        with (_lock(base) if a.apply else contextlib.nullcontext()):
            for key in keys:
                try:
                    await (full if a.full else incremental)(api, key, a.apply, base)
                except Exception as e:
                    print(f"  ✗ {key}: {exc_str(e)}", flush=True)
                    failed.append(key)
    finally:
        await api.close()
    if failed:
        print(f"FAILED: {failed}")
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
