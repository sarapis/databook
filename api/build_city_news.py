"""Read the City newsrooms into `feed_item` (modules/citynews; docs/PROJECT-NEWS-PLAN.md, Stage 2).

A source is read when it is due (its `every_hours`, default 12; the core newsrooms 3): one page per source,
one request at a time, PAUSE_S apart, with a named User-Agent. Every response's exact
bytes are hashed and archived (modules/pagelog), and the run writes ONE `pages` provenance record for `feed_item`.
A source that fails (HTTP error, a page that no longer parses, zero items) is marked `failing` in feed_source with
its error and the run goes on; a run where EVERY source fails exits non-zero (healthchecks then alerts), and so
does one after which the MCP's read-only role cannot read the store (mcpprivate.grant).

Dry run by default: fetches and prints what it read; writes nothing, archives nothing.

    docker compose run --rm --no-deps -T api python build_city_news.py </dev/null
    docker compose run --rm --no-deps -T api python build_city_news.py --apply </dev/null

Cron (proposed, every 3 hours at :17): 7 requests a run (5 to nyc.gov), so nyc.gov sees under 2 requests an hour.
Guarded by test_city_news.py.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import os
import sys

import asyncpg

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from modules import citynews as cn, dbcreds, mcpprivate, pagelog
    from modules.errfmt import exc_str
except ImportError:                                  # pragma: no cover
    import citynews as cn, dbcreds, mcpprivate, pagelog  # noqa: E401
    from errfmt import exc_str
try:
    from config import Config
except ImportError:
    Config = None


async def _get(client, url: str):
    r = await client.get(url, headers={"User-Agent": cn.UA, "Accept": "*/*"}, timeout=60, follow_redirects=True)
    return r.status_code, r.content


async def fetch(client, sources: dict, log, pause: float = cn.PAUSE_S) -> dict:
    """{source id: (items, sha256) or (None, error)}: one page each, archived as read."""
    out = {}
    for i, (sid, src) in enumerate(sources.items()):
        if i:
            await asyncio.sleep(pause)
        try:
            status, body = await _get(client, src["url"])
            if status != 200:
                raise ValueError(f"answered HTTP {status}")
            page = await log.add_async(src["url"], body, label=f"{sid} newsroom")
            items = cn.read(src, body)
            if not items:
                raise ValueError("parsed to no item (has the page changed?)")
            out[sid] = (items, page["response_sha256"])
        except Exception as e:  # noqa: BLE001 - one newsroom never stops the others
            out[sid] = (None, exc_str(e)[:300])
    return out


async def build(conn, apply: bool = False, only=None, client=None, every: bool = False) -> dict:
    sources = cn.load_sources()
    if only:
        sources = {k: v for k, v in sources.items() if k in only}
    elif not every:
        checked = {}
        if await conn.fetchval("SELECT to_regclass('public.feed_source') IS NOT NULL"):
            checked = {r["id"]: r["checked_at"] for r in await conn.fetch(cn.CHECKED_SQL)}
        sources = cn.due(sources, checked, dt.datetime.now(dt.timezone.utc))
        if not sources:
            return {"status": "ok" if apply else "dry-run", "sources": {}, "working": 0, "failing": 0,
                    "note": "no source is due"}
    log = pagelog.PageLog("City newsrooms (api/seed/feed_sources.json)", kind="city-news", archive=apply)
    if client is None:
        import httpx
        async with httpx.AsyncClient() as c:
            got = await fetch(c, sources, log)
    else:
        got = await fetch(client, sources, log, pause=0)
    stats = {sid: (len(v[0]) if v[0] is not None else f"FAILED: {v[1]}") for sid, v in got.items()}
    ok = [sid for sid, v in got.items() if v[0] is not None]
    res = {"sources": stats, "working": len(ok), "failing": len(got) - len(ok)}
    if apply:
        await conn.execute(cn.DDL)
        try:                                           # the MCP's read-only role reads the store (search_city_news)
            res["mcp_reads"] = True if await mcpprivate.grant(conn, cn.MCP_TABLES) else None
        except (asyncpg.PostgresError, RuntimeError) as e:
            res["mcp_reads"], res["mcp_error"] = False, exc_str(e)[:300]
        new = 0
        async with conn.transaction():
            for sid, src in sources.items():
                await conn.execute(cn.SOURCE_UPSERT_SQL, sid, src["name"], src.get("org_id"), src["reader"],
                                   src["url"], src.get("home"))
                items, info = got[sid]
                if items is None:
                    await conn.execute(cn.SOURCE_FAIL_SQL, sid, info)
                    continue
                for it in items:
                    when = dt.date.fromisoformat(it["published_on"]) if it["published_on"] else None
                    new += bool(await conn.fetchval(cn.ITEM_UPSERT_SQL, sid, it["url"], it["title"],
                                                    when, it["summary"], info))
                await conn.execute(cn.SOURCE_OK_SQL, sid, len(items))
        res["new_items"] = new
        if ok:
            await log.record(conn, "feed_item", status="success", rows=sum(len(got[s][0]) for s in ok))
    if not ok:
        return {"status": "fail", **res, "error": "every newsroom failed"}
    if res.get("mcp_reads") is False:                  # the news is stored; the MCP and the chat cannot read it
        return {"status": "fail", **res, "error": f"{mcpprivate.MCP_ROLE} cannot read {', '.join(cn.MCP_TABLES)}"}
    return {"status": "ok" if apply else "dry-run", **res}


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write feed_source/feed_item and archive (default: dry run)")
    ap.add_argument("--source", action="append", help="read only this source id (repeatable)")
    ap.add_argument("--all", action="store_true", help="read every source now, due or not")
    args = ap.parse_args()
    cfg = getattr(Config, "db", {}) if Config else {}
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        res = await build(conn, apply=args.apply, only=args.source, every=args.all)
    finally:
        await conn.close()
    for k, v in res.items():
        print(f"{k:11s}: {v}")
    if res["status"] == "fail":
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
