"""Link each upcoming technology solicitation to the renewal contract it likely replaces.

    docker compose run --rm --no-deps -T --entrypoint python api build_opportunity_links.py
    docker compose run --rm --no-deps -T --entrypoint python api build_opportunity_links.py --apply

Daily (scripts/opportunity-links-refresh.sh). modules/opportunities.py owns the rule
(LINK_RULES, LINK_THRESHOLD); this job only runs it and stores the result, so the
endpoint never computes a link per request (docs/OPPORTUNITIES-PLAN.md §5 step 2).

INPUTS, read from their owners, never re-derived:
  - the Renewal Review Queue's rows: GET /oce/digital-reform/all (every page);
  - the upcoming technology solicitations: GET /oce/digital-reform/solicitations;
  - `license_family` (product line + publisher), the agency identities
    (modules/agencyalias), and reviewers' accepted "contract this solicitation
    replaces" corrections (`annotation_overlay`, field current_contract).
The api is reached over the internal network (OPPORTUNITY_API, default http://api:8000).

TABLE (rebuilt whole on --apply, swapped in one transaction; a dry run writes nothing)
    opportunity_link   up to LINK_KEEP candidate contracts per solicitation, with the
                       confidence, the evidence matched on, and `reviewed`.
A reviewer's accepted answer replaces the automatic candidates for that solicitation:
the contract they named (confidence 1), or "a new purchase" (contract_id '').

Exit non-zero when an input is missing or empty: a run that links nothing because it
read nothing must not look like a run that found no links.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "modules"))

import asyncpg  # noqa: E402

from modules import autoload  # noqa: E402,F401 - loads env.yaml into Config
from config import Config  # noqa: E402
from modules import dbcreds, agencyalias, solicitationbriefs, opportunities as opp  # noqa: E402

API = os.environ.get("OPPORTUNITY_API", "http://api:8000")
UA = "databook-opportunity-links/1 (+https://databook.nyc)"


def _get(path):
    req = urllib.request.Request(API + path, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)


def renewal_rows() -> tuple:
    """(rows, count): every row of the Renewal Review Queue, as its page counts it."""
    rows, page = [], 1
    while True:
        q = (_get(f"/oce/digital-reform/all?expiring_page={page}&expiring_limit=1000"
                  "&contract_limit=1&vendor_limit=1").get("expiring") or {})
        got = q.get("contracts") or []
        rows += got
        count = (q.get("summary") or {}).get("count")
        if not got or len(rows) >= int(q.get("total") or 0):
            return rows, count
        page += 1


def solicitation_rows() -> list:
    d = _get("/oce/digital-reform/solicitations")
    if not d.get("available"):
        raise SystemExit("solicitations are not classified yet: nothing to link")
    return d.get("rows") or []


class _PG:
    """The `select_safe` interface modules/agencyalias expects, over one asyncpg connection."""

    def __init__(self, conn):
        self.conn = conn

    async def select_safe(self, sql, params=None):
        return [dict(r) for r in await self.conn.fetch(sql, *(params or []))]


def compute(renewals, solicitations, families, idents, reviewed) -> list:
    """The link rows to store. `reviewed`: {epin: contract_id or None (a new purchase)}."""
    idx = opp.family_index(families)

    def side(row, product):
        prod = opp.resolve_product(product, idx)
        a = idents.get((row.get("agency") or "").strip()) or {}
        return {"agency_group": a.get("group") or ("name:" + (row.get("agency") or "")),
                "agency_label": a.get("label") or row.get("agency"),
                "product_line": prod["product_line"], "publisher": prod["publisher"]}

    ren = [{**side(r, r.get("license_product")), "contract_id": r["contract_id"],
            "contract_title": r.get("contract_title"), "vendor_name": r.get("vendor_name")}
           for r in renewals if r.get("contract_id")]
    out = []
    for s in solicitations:
        epin = s["epin"]
        if epin in reviewed:
            cid = reviewed[epin]
            out.append({"epin": epin, "contract_id": cid or "", "rank": 1, "confidence": 1.0,
                        "matched_on": {"reviewed": "accepted correction" if cid else "a new purchase"},
                        "reviewed": True})
            continue
        sol = side(s, s.get("license_product") or "")
        tokens = opp.link_tokens(s.get("name"), solicitationbriefs.name_tokens)
        for i, c in enumerate(opp.link_candidates(sol, ren, tokens), 1):
            out.append({"epin": epin, "contract_id": c["contract_id"], "rank": i,
                        "confidence": c["confidence"], "matched_on": c["matched_on"], "reviewed": False})
    return out


async def reviewed_links(conn) -> dict:
    if not await conn.fetchval("SELECT to_regclass('public.annotation_overlay') IS NOT NULL"):
        return {}
    out = {}
    for r in await conn.fetch(
            """SELECT target_id, value FROM annotation_overlay
                WHERE target_kind = 'solicitation' AND field = 'current_contract' AND superseded_at IS NULL"""):
        v = r["value"] if isinstance(r["value"], dict) else json.loads(r["value"] or "{}")
        out[r["target_id"]] = v.get("contract_id") or None
    return out


async def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write opportunity_link (default: report only)")
    ap.add_argument("--show", type=int, default=0, help="print this many links with their evidence")
    args = ap.parse_args(argv)
    renewals, rcount = renewal_rows()
    sols = solicitation_rows()
    if not renewals or rcount is None or len(renewals) != rcount:
        print(f"the renewal queue read {len(renewals)} rows against its count {rcount}: refusing")
        return 2
    if not sols:
        print("no upcoming technology solicitations: refusing to write an empty link table")
        return 2
    conn = await asyncpg.connect(**dbcreds.settings(Config.db))
    try:
        families = [dict(r) for r in await conn.fetch(
            "SELECT product_raw, product_norm, family, product_line, slug, is_generic FROM license_family")]
        idents = await agencyalias.identities(_PG(conn), [r.get("agency") for r in renewals + sols])
        reviewed = await reviewed_links(conn)
        links = compute(renewals, sols, families, idents, reviewed)
        shown = [l for l in links if l["rank"] == 1 and opp.shown_link(l)]
        bands = {}
        for l in links:
            if l["rank"] == 1:
                b = f"{int(float(l['confidence']) * 20) / 20:.2f}"
                bands[b] = bands.get(b, 0) + 1
        print(f"renewals {len(renewals)}; upcoming technology solicitations {len(sols)}; "
              f"with any candidate {len({l['epin'] for l in links})}; shown (>= {opp.LINK_THRESHOLD} or reviewed) "
              f"{len(shown)}; reviewed {sum(1 for l in links if l['reviewed'])}")
        print("best candidate per solicitation, by confidence band:", dict(sorted(bands.items())))
        by_sol = {s["epin"]: s for s in sols}
        by_cid = {r["contract_id"]: r for r in renewals}
        for l in sorted(links, key=lambda x: (-float(x["confidence"]), x["epin"]))[:args.show]:
            if l["rank"] != 1:
                continue
            s, r = by_sol.get(l["epin"], {}), by_cid.get(l["contract_id"], {})
            print(f"{l['confidence']:.3f} {l['epin']} {(s.get('name') or '')[:60]!r} -> {l['contract_id']} "
                  f"{(r.get('contract_title') or '')[:60]!r} [{(r.get('vendor_name') or '')[:30]}] "
                  f"{json.dumps(l['matched_on'])}")
        if not args.apply:
            print("dry run: nothing written")
            return 0
        records = [(l["epin"], l["contract_id"], l["rank"], l["confidence"], json.dumps(l["matched_on"]),
                    l["reviewed"], opp.RULE_VERSION) for l in links]
        async with conn.transaction():
            await conn.execute("DROP TABLE IF EXISTS _staging_opportunity_link")
            await conn.execute(opp.LINK_DDL.replace("CREATE TABLE IF NOT EXISTS opportunity_link",
                                                    "CREATE TABLE _staging_opportunity_link", 1))
            await conn.copy_records_to_table("_staging_opportunity_link", records=records,
                                             columns=list(opp.LINK_COLUMNS))
            await conn.execute("DROP TABLE IF EXISTS opportunity_link")
            await conn.execute("ALTER TABLE _staging_opportunity_link RENAME TO opportunity_link")
            await conn.execute(opp.LINK_INDEX_DDL)
        print(f"wrote {len(records)} link row(s) at {datetime.datetime.now(datetime.timezone.utc).isoformat()}")
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
