"""Load the City web estate into Databook, attributed to organisations.

    docker compose exec -T api python load_web_estate.py --export /data/web-estate/inventory_export.json
    docker compose exec -T api python load_web_estate.py --export … --security-txt … --apply

Source: `inventory_export.json` (and optionally `evidence/security_txt.json`)
from the private sarapis/nyc-web-inventory repo. The monthly pull that puts
them in /data is a separate job; this only loads what it is given.

TABLES (each rebuilt whole on --apply, in one transaction)
    web_estate_host           one row per host, PUBLIC fields, + org_id / org_via,
                              + name / name_source / name_captured / name_url: the
                              reader-facing site name (webestate.site_name), never
                              a block page's <title>
    web_estate_component      component observations, PUBLIC fields
    web_estate_host_security  ⚠ the security posture: never read by a public
                              route, REVOKEd from the MCP role (see below)
    web_estate_scan           one row: when it was scanned, loaded, what from

⚠⚠ THE SECURITY TABLE. `modules/webestate.split` is the one owner of which
fields are which. Default privileges grant every table the api role creates to
`databook_mcp` (pg_default_acl, checked 2026-09-24), so after the swap this
REVOKEs the security table from it and then ASSERTS the revoke landed: a
REVOKE that silently did nothing would leave the posture one MCP query away.

ATTRIBUTION, in order, first hit wins (measured 2026-09-24 on the 2026-08-31
scan: 180 hosts by code, 36 by name, 7 names unresolved, 20 with no name)
    code     the aNNN agency number -> 170010NNN, or a CODE_OVERRIDES entry,
             and only if that id is a LIVE org
    name     the export's agency name, trailing "(ACRONYM)" dropped, matched
             exactly to a live org's name / display_name / alternate_name
    prefix   a name cut at 44 characters, matched as a unique prefix
    alias    modules/agencyalias.org_id_for (the curated one owner)
    NULL     left unattributed, with the reason in org_via. The 20 no-name
             hosts are related entities' own domains (EDC, H+H, HDC, …); they
             stay unattributed rather than guessed.

A dry run touches nothing. A load that would write zero hosts, or attribute
fewer than --min-attributed of them, exits non-zero and writes nothing.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import hashlib
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "modules"))

import asyncpg  # noqa: E402

from modules import autoload  # noqa: E402,F401 - loads env.yaml into Config
from config import Config  # noqa: E402
from modules import dbcreds, webestate  # noqa: E402

try:
    from modules import agencyalias  # noqa: E402
except Exception:  # noqa: BLE001 - the alias tier is optional, the others are not
    agencyalias = None

MCP_ROLE = "databook_mcp"
CURATED_NAMES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed", "web_estate_site_names.csv")

DDL = {
    "web_estate_host": """
        host text PRIMARY KEY, agency_code text, agency text, host_kind text,
        discovered_via text, family text, page_kind text, http_status text,
        title text, body_bytes bigint, has_a11y_link boolean, html_lang text,
        has_viewport boolean, has_skiplink boolean, h1_count integer,
        imgs_no_alt integer, org_id integer, org_via text,
        name text, name_source text, name_captured text, name_url text""",
    "web_estate_component": """
        host text, component text, component_kind text, evidence text,
        spdx text, detail text""",
    "web_estate_host_security": """
        host text PRIMARY KEY, has_csp boolean, has_hsts boolean, has_xfo boolean,
        server text, powered_by text, has_security_txt boolean,
        header_details text[], versions text[]""",
    "web_estate_scan": """
        scanned text, generated text, loaded_at timestamptz, source_sha256 text,
        hosts integer, components integer, attributed integer""",
}


def _bool(v):
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "t", "yes")


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


async def _live_orgs(conn):
    rows = await conn.fetch(
        "SELECT id, name, display_name, alternate_name FROM wegov_orgs WHERE retired_at IS NULL")
    return {r["id"]: (r["name"], r["display_name"], r["alternate_name"]) for r in rows}


async def _write(conn, meta, hosts, components, security):
    async with conn.transaction():
        for t, cols in DDL.items():
            await conn.execute(f'DROP TABLE IF EXISTS "_staging_{t}"')
            await conn.execute(f'CREATE TABLE "_staging_{t}" ({cols})')
        await conn.copy_records_to_table("_staging_web_estate_host", records=[
            (h["host"], h["agency_code"], h["agency"], h["host_kind"], h["discovered_via"],
             h["family"], h["page_kind"], None if h["http_status"] is None else str(h["http_status"]),
             h["title"], _int(h["body_bytes"]), _bool(h["has_a11y_link"]), h["html_lang"],
             _bool(h["has_viewport"]), _bool(h["has_skiplink"]), _int(h["h1_count"]),
             _int(h["imgs_no_alt"]), h["org_id"], h["org_via"],
             h.get("name"), h.get("name_source"), h.get("name_captured"), h.get("name_url"))
            for h in hosts])
        await conn.copy_records_to_table("_staging_web_estate_component", records=[
            (c["host"], c["component"], c["component_kind"], c["evidence"], c["spdx"],
             c["detail"]) for c in components])
        await conn.copy_records_to_table("_staging_web_estate_host_security", records=[
            (s["host"], _bool(s["has_csp"]), _bool(s["has_hsts"]), _bool(s["has_xfo"]),
             s["server"], s["powered_by"], s["has_security_txt"], s["header_details"],
             s["versions"]) for s in security])
        await conn.execute(
            'INSERT INTO "_staging_web_estate_scan" VALUES ($1, $2, now(), $3, $4, $5, $6)',
            meta["scanned"], meta["generated"], meta["sha256"], len(hosts), len(components),
            sum(1 for h in hosts if h["org_id"]))
        for t in DDL:
            await conn.execute(f'DROP TABLE IF EXISTS "{t}"')
            await conn.execute(f'ALTER TABLE "_staging_{t}" RENAME TO "{t}"')
        await conn.execute('CREATE INDEX ON web_estate_host (org_id)')
        await conn.execute('CREATE INDEX ON web_estate_component (host)')
        # ⚠⚠ Default privileges have just granted this to the MCP role.
        await conn.execute('REVOKE ALL ON web_estate_host_security FROM PUBLIC')
        # The role exists on prod; a local or CI database may not have it.
        role_exists = await conn.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", MCP_ROLE)
        if role_exists:
            await conn.execute(f'REVOKE ALL ON web_estate_host_security FROM "{MCP_ROLE}"')
        if role_exists and await conn.fetchval(
                "SELECT has_table_privilege($1, 'web_estate_host_security', 'SELECT')", MCP_ROLE):
            raise RuntimeError(f"{MCP_ROLE} can still read web_estate_host_security; rolled back")
    return bool(role_exists)


async def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--export", required=True, help="inventory_export.json")
    ap.add_argument("--security-txt", help="evidence/security_txt.json (optional)")
    ap.add_argument("--names", default=CURATED_NAMES,
                    help="the reviewed site-name list (default: seed/web_estate_site_names.csv)")
    ap.add_argument("--min-attributed", type=float, default=0.8,
                    help="refuse to write if fewer than this share of hosts are attributed")
    ap.add_argument("--apply", action="store_true", help="write the tables (default: report only)")
    args = ap.parse_args(argv)

    raw = open(args.export, "rb").read()
    export = json.loads(raw)
    sectxt = json.load(open(args.security_txt)) if args.security_txt else None
    hosts, components, security = webestate.split(export, sectxt)
    webestate.assert_public(hosts, components)
    # The reader-facing NAME (webestate.site_name, the one owner of the chain).
    curated = webestate.load_curated_names(args.names)
    scanned = (export.get("meta") or {}).get("scanned")
    apps = {a["host"]: a for a in export.get("apps", [])}
    for h in hosts:
        n = webestate.site_name(apps[h["host"]], curated, scanned)
        h.update(name=n["name"], name_source=n["source"], name_captured=n["captured"], name_url=n["url"])
    meta = {"scanned": (export.get("meta") or {}).get("scanned"),
            "generated": datetime.date.today().isoformat(),
            "sha256": hashlib.sha256(raw).hexdigest()}

    conn = await asyncpg.connect(**dbcreds.settings(Config.db))
    try:
        orgs = await _live_orgs(conn)
        how = webestate.attribute(hosts, orgs, agencyalias.org_id_for if agencyalias else None)
        n = len(hosts)
        attributed = sum(1 for h in hosts if h["org_id"])
        print(f"[web-estate] scan {meta['scanned']}: {n} hosts, {len(components)} components, "
              f"{sum(1 for s in security if s['has_security_txt'] is not None)} with a security.txt probe")
        for k, v in sorted(how.items(), key=lambda kv: -kv[1]):
            print(f"  {v:4}  {k}")
        print(f"  attributed {attributed} of {n} ({attributed / n:.1%}) to "
              f"{len({h['org_id'] for h in hosts if h['org_id']})} orgs" if n else "  no hosts")
        by_src = Counter(h["name_source"] or "none (host name)" for h in hosts)
        print(f"  names: {sum(1 for h in hosts if h['name'])} of {n} named; "
              + ", ".join(f"{k} {v}" for k, v in sorted(by_src.items(), key=lambda kv: -kv[1])))
        unused = sorted(set(curated) - set(apps))
        if unused:
            print(f"  ⚠ curated names for hosts not in this scan: {', '.join(unused)}")
        for name in sorted({h["org_via"][len('name unresolved: '):] for h in hosts
                            if (h["org_via"] or "").startswith("name unresolved")}):
            print(f"  unresolved name: {name}")

        if n == 0:
            print("[web-estate] REFUSING: the export has no hosts")
            return 2
        if attributed / n < args.min_attributed:
            print(f"[web-estate] REFUSING: {attributed / n:.1%} attributed is below "
                  f"--min-attributed {args.min_attributed:.0%}")
            return 3
        if not args.apply:
            print("[web-estate] report only; nothing written. Re-run with --apply.")
            return 0
        revoked = await _write(conn, meta, hosts, components, security)
        print(f"[web-estate] wrote {n} hosts, {len(components)} components; security table "
              + (f"revoked from PUBLIC and {MCP_ROLE}" if revoked
                 else f"revoked from PUBLIC ({MCP_ROLE} does not exist here)"))
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()) or 0)
