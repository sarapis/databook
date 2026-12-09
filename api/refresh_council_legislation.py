"""Copy NYC Council Introductions (bills and the local laws they became) into Postgres.

    docker compose run --rm --no-deps -T -w /app api python refresh_council_legislation.py           # dry run
    docker compose run --rm --no-deps -T -w /app api python refresh_council_legislation.py --apply   # load

Source: the jehiah/nyc_legislation mirror of the Council's Legistar (the data behind
intro.nyc), fetched as ONE archive (`councilbills.TARBALL_URL`, ~95 MB, ~14 s), never
file by file. Tables: `council_bills` (one row per Introduction, every year in the
mirror), `council_hearings` (one row per Legistar event, from the same archive's `events/`;
modules/councilhearings, read by the hearing follows and calendars), `council_members` (one row per person
file in `people/`: the slug, the Legistar name, sitting today or not, today's committees; the `council_member`
follow, modules/councilmembers.member_row) and `council_legislation_sync` (one row per load: the mirror's own sync time,
when it was loaded, how many bills). The legislation MCP tools read these.

⚠⚠ WHY A COPY (defects 21, 22, 31 of 2026-10-12). The tools read the mirror LIVE: a
GitHub contents-API listing per year (capped at 1,000 entries, so in 2026 every bill
after Int 1001 was invisible) and then one intro.nyc request per bill, under GitHub's
unauthenticated 60-an-hour limit: 37 s to six minutes a call, or a failure, and a
search that stopped at its first hit after 100 bills. The archive endpoint is not the
REST API, so neither the cap nor the hourly limit applies.

⚠ A READER NEVER SEES HALF A LOAD: rows go into `council_bills_next`, then one
transaction drops the old table and renames the new one.
⚠ DRY RUN TOUCHES NOTHING: it downloads and parses, says what --apply would load, and
opens no database connection.
⚠ ZERO IS A FAILURE: no bills parsed exits 1; a load short of 99% of the table it
would replace swaps nothing and exits 1 (bills are never deleted at the source); a
mirror that has not synced for STALE_DAYS loads but exits 1, so the check goes red.
⚠ Provenance: the archive's bytes are hashed (modules/provenance, kind `file`) and
archived to the raw buffer (modules/rawarchive) before parsing.
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import sys
import tarfile
import time
import urllib.request
from datetime import date, datetime, timezone

# One connection is all a batch job needs (the shared pool defaults to 20).
os.environ.setdefault("PG_POOL_MAX_SIZE", "2")
os.environ.setdefault("PG_POOL_MIN_SIZE", "1")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "modules"))
from modules import councilbills as cb  # noqa: E402
from modules import councilhearings as ch  # noqa: E402
from modules import councilmembers as cm  # noqa: E402

MIN_SHARE = 0.99
STALE_DAYS = 3
USER_AGENT = "databook.nyc council legislation copy (https://databook.nyc)"

COLUMNS = ["file", "intro_number", "intro_year", "name", "title", "summary", "status", "committee",
           "intro_date", "enactment_date", "local_law", "ll_year", "ll_number", "council_vote_date",
           "mayor_action", "mayor_action_date", "sponsors", "history", "last_modified"]

DDL_NEXT = f"""
DROP TABLE IF EXISTS {cb.TABLE}_next;
CREATE TABLE {cb.TABLE}_next (
    file              TEXT PRIMARY KEY,
    intro_number      TEXT    NOT NULL,
    intro_year        INTEGER NOT NULL,
    name              TEXT    NOT NULL,
    title             TEXT    NOT NULL,
    summary           TEXT    NOT NULL,
    status            TEXT    NOT NULL,
    committee         TEXT    NOT NULL,
    intro_date        DATE,
    enactment_date    DATE,
    local_law         TEXT,
    ll_year           INTEGER,
    ll_number         INTEGER,
    council_vote_date DATE,
    mayor_action      TEXT,
    mayor_action_date DATE,
    sponsors          TEXT[]  NOT NULL,
    history           JSONB   NOT NULL,
    last_modified     TEXT
);
"""

DDL_SYNC = f"""
CREATE TABLE IF NOT EXISTS {cb.SYNC_TABLE} (
    id               BIGSERIAL PRIMARY KEY,
    mirror_synced_at TIMESTAMPTZ,
    loaded_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    bills            INTEGER NOT NULL,
    local_laws       INTEGER NOT NULL,
    source_url       TEXT NOT NULL,
    sha256           CHAR(64) NOT NULL
);
"""


def download(url: str = cb.TARBALL_URL, tries: int = 3) -> bytes:
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=300) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            print(f"  download attempt {i + 1} failed: {e}", flush=True)
            time.sleep(10 * (i + 1))
    raise RuntimeError(f"could not download {url}: {last}")


def parse(body: bytes) -> tuple[list, datetime | None]:
    """(rows, the mirror's own last sync time) from the archive's bytes."""
    rows, synced = [], None
    with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as t:
        for m in t:
            if not m.isfile():
                continue
            parts = m.name.split("/")
            if len(parts) == 2 and parts[1] == "last_sync.json":
                d = json.load(t.extractfile(m))
                v = d.get("LastRun") or d.get("Matters")
                if v:
                    synced = datetime.fromisoformat(v.replace("Z", "+00:00"))
            elif len(parts) == 4 and parts[1] == "introduction" and parts[3].endswith(".json"):
                r = cb.row_from_bill(json.load(t.extractfile(m)))
                if r:
                    rows.append(r)
    # One row per bill: a file filed under a second year directory (introduction/2000/
    # 0291.json is "Int 0291-1998-B") keeps the most recently modified copy.
    keep = {}
    for r in rows:
        k = r["file"]
        if k not in keep or (r["last_modified"] or "") > (keep[k]["last_modified"] or ""):
            keep[k] = r
    return list(keep.values()), synced


def parse_events(body: bytes) -> list:
    """The archive's `events/{year}/*.json` as council_hearings rows (modules/councilhearings), one per event id."""
    keep = {}
    with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as t:
        for m in t:
            parts = m.name.split("/")
            if m.isfile() and len(parts) == 4 and parts[1] == "events" and parts[3].endswith(".json"):
                try:
                    r = ch.row_from_event(parts[3], json.load(t.extractfile(m)))
                except ValueError:
                    r = None
                if r and (r["event_id"] not in keep or (r["last_modified"] or "") > (keep[r["event_id"]]["last_modified"] or "")):
                    keep[r["event_id"]] = r
    return list(keep.values())


MEMBERS_TABLE = "council_members"
MIN_SITTING = 40     # the Council has 51 seats: fewer sitting members parsed than this is a broken archive, not news
DDL_MEMBERS_NEXT = f"""
DROP TABLE IF EXISTS {MEMBERS_TABLE}_next;
CREATE TABLE {MEMBERS_TABLE}_next (
    slug       TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    person_id  TEXT NOT NULL,
    current    BOOLEAN NOT NULL,
    committees TEXT[] NOT NULL
);
"""


def parse_people(body: bytes, today: date | None = None) -> list:
    """The archive's `people/*.json` as council_members rows (modules/councilmembers.member_row), one per slug."""
    today = today or date.today()
    keep = {}
    with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as t:
        for m in t:
            parts = m.name.split("/")
            if m.isfile() and len(parts) == 3 and parts[1] == "people" and parts[2].endswith(".json"):
                try:
                    r = cm.member_row(json.load(t.extractfile(m)), today)
                except ValueError:
                    r = None
                if r:
                    keep[r["slug"]] = r
    return list(keep.values())


def hearing_record(r: dict) -> tuple:
    out = dict(r)
    out["matters"] = json.dumps(out["matters"], ensure_ascii=False)
    out["recorded"] = json.dumps(out["recorded"], ensure_ascii=False)
    return tuple(out[c] for c in ch.COLUMNS)


def _d(s):
    return date.fromisoformat(s) if s else None


def record(r: dict) -> tuple:
    out = dict(r)
    for k in ("intro_date", "enactment_date", "council_vote_date", "mayor_action_date"):
        out[k] = _d(out[k])
    out["history"] = json.dumps(out["history"], ensure_ascii=False)
    return tuple(out[c] for c in COLUMNS)


def summary(rows: list) -> dict:
    years = {}
    for r in rows:
        years[r["intro_year"]] = years.get(r["intro_year"], 0) + 1
    lls = sum(1 for r in rows if r["ll_year"])
    return {"bills": len(rows), "local_laws": lls, "first_year": min(years) if years else None,
            "last_year": max(years) if years else None}


async def load(rows: list, synced, src: dict, hearings: list | None = None, members: list | None = None) -> int:
    """Swap the new rows in (bills, hearings and, when enough sit, members, in ONE transaction). Returns the exit status."""
    from modules import autoload  # noqa: F401  (config bootstrap)
    from postgrex.asyncmodel import _get_pool
    from modules import provenance
    pool = await _get_pool()
    async with pool.acquire() as conn:
        have = await conn.fetchval(f"SELECT to_regclass('public.{cb.TABLE}') IS NOT NULL")
        before = await conn.fetchval(f"SELECT count(*) FROM {cb.TABLE}") if have else 0
        if before and len(rows) < before * MIN_SHARE:
            print(f"REFUSED: parsed {len(rows)} bills, the table holds {before}; nothing swapped", flush=True)
            await provenance.record(conn, cb.TABLE, {"source": src, "status": "fail", "rows": len(rows)})
            return 1
        hearings = hearings or []
        had = await conn.fetchval(f"SELECT to_regclass('public.{ch.TABLE}') IS NOT NULL")
        held = await conn.fetchval(f"SELECT count(*) FROM {ch.TABLE}") if had else 0
        if not hearings or (held and len(hearings) < held * MIN_SHARE):
            print(f"REFUSED: parsed {len(hearings)} hearings, the table holds {held}; nothing swapped", flush=True)
            await provenance.record(conn, ch.TABLE, {"source": src, "status": "fail", "rows": len(hearings)})
            return 1
        members = members or []
        sitting = sum(1 for m in members if m["current"])
        swap_members = sitting >= MIN_SITTING
        if not swap_members:
            print(f"REFUSED members: parsed {sitting} sitting members (< {MIN_SITTING}); the table is kept", flush=True)
        async with conn.transaction():
            if swap_members:
                await conn.execute(DDL_MEMBERS_NEXT)
                await conn.copy_records_to_table(f"{MEMBERS_TABLE}_next", columns=["slug", "name", "person_id", "current", "committees"],
                                                 records=[(m["slug"], m["name"], m["person_id"], m["current"], m["committees"])
                                                          for m in members])
                await conn.execute(f"DROP TABLE IF EXISTS {MEMBERS_TABLE}")
                await conn.execute(f"ALTER TABLE {MEMBERS_TABLE}_next RENAME TO {MEMBERS_TABLE}")
                await conn.execute(f"ALTER INDEX {MEMBERS_TABLE}_next_pkey RENAME TO {MEMBERS_TABLE}_pkey")
            await conn.execute(ch.DDL_NEXT)
            await conn.copy_records_to_table(f"{ch.TABLE}_next", records=[hearing_record(r) for r in hearings], columns=ch.COLUMNS)
            await conn.execute(f"DROP TABLE IF EXISTS {ch.TABLE}")
            await conn.execute(f"ALTER TABLE {ch.TABLE}_next RENAME TO {ch.TABLE}")
            for a, b in (("_next_pkey", "_pkey"), ("_next_starts", "_starts"), ("_next_body", "_body")):
                await conn.execute(f"ALTER INDEX {ch.TABLE}{a} RENAME TO {ch.TABLE}{b}")
            await conn.execute(DDL_NEXT)
            await conn.copy_records_to_table(f"{cb.TABLE}_next", records=[record(r) for r in rows], columns=COLUMNS)
            await conn.execute(f"DROP TABLE IF EXISTS {cb.TABLE}")
            await conn.execute(f"ALTER TABLE {cb.TABLE}_next RENAME TO {cb.TABLE}")
            await conn.execute(f"ALTER INDEX {cb.TABLE}_next_pkey RENAME TO {cb.TABLE}_pkey")
            await conn.execute(DDL_SYNC)
            await conn.execute(
                f"INSERT INTO {cb.SYNC_TABLE} (mirror_synced_at, bills, local_laws, source_url, sha256)"
                " VALUES ($1, $2, $3, $4, $5)",
                synced, len(rows), sum(1 for r in rows if r["ll_year"]), src["url"], src["sha256"])
        after = await conn.fetchval(f"SELECT count(*) FROM {cb.TABLE}")
        await provenance.record(conn, cb.TABLE, {"source": src, "status": "success", "rows": after})
        hafter = await conn.fetchval(f"SELECT count(*) FROM {ch.TABLE}")
        await provenance.record(conn, ch.TABLE, {"source": src, "status": "success", "rows": hafter})
    print(f"loaded {after} bills (was {before}), {hafter} hearings (was {held}), "
          f"{len(members) if swap_members else 'no'} members ({sitting} sitting)", flush=True)
    if hafter != len(hearings):
        print(f"FAIL: wrote {len(hearings)} hearings, the table holds {hafter}", flush=True)
        return 1
    if after != len(rows):
        print(f"FAIL: wrote {len(rows)} rows, the table holds {after}", flush=True)
        return 1
    return 0 if swap_members else 1      # bills and hearings loaded; the members table kept, and the check goes red


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="load (default: dry run, touches nothing)")
    args = ap.parse_args(argv)

    t0 = time.time()
    body = download()
    from modules import provenance
    src = provenance.digest(body, cb.TARBALL_URL)
    print(f"fetched {len(body) / 1e6:.1f} MB in {time.time() - t0:.1f}s, sha256 {src['sha256'][:12]}", flush=True)
    rows, synced = parse(body)
    s = summary(rows)
    print(f"parsed {s['bills']} bills ({s['first_year']}-{s['last_year']}), {s['local_laws']} became local laws; "
          f"mirror synced {synced.isoformat() if synced else 'UNKNOWN'}", flush=True)
    hearings = parse_events(body)
    print(f"parsed {len(hearings)} hearings", flush=True)
    members = parse_people(body)
    print(f"parsed {len(members)} people, {sum(1 for m in members if m['current'])} sitting today", flush=True)
    if not rows:
        print("FAIL: the archive held no bills", flush=True)
        return 1
    if not hearings:
        print("FAIL: the archive held no hearings", flush=True)
        return 1
    stale = synced is None or (datetime.now(timezone.utc) - synced).days >= STALE_DAYS
    if not args.apply:
        print("dry run: nothing written (--apply loads)", flush=True)
        return 1 if stale else 0
    from modules import rawarchive
    rawarchive.archive(body, src["sha256"], source_url=src["url"], kind="council-legislation")
    rc = asyncio.run(load(rows, synced, src, hearings, members))
    if stale:
        print(f"FAIL: the mirror has not synced since {synced} (>= {STALE_DAYS} days): loaded, but stale", flush=True)
        return 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
