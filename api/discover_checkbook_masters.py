#!/usr/bin/env python3
"""Every master agreement Checkbook registers, so Products can see the ones PASSPort lacks.

Owner, 2026-09-30: add every technology-related master agreement to Products, and
discover them across every agency. Measured the same day: the master-orders
backfill traced 1,463 orders under 21 master agreements the Products page does not
list ($262.3M paid): 13 DOE agreements (DOE procures outside PASSPort), 7 older DCAS
ones, one OTI one. They were found only because their vendors were already on the
page, so a DOE agreement with any other vendor stayed invisible. This job is the
discovery; classifying which masters are technology is a separate, reviewed step.

⚠ HOW, BECAUSE CHECKBOOK ALLOWS NOTHING SHORTER (probed 2026-09-30). The Contracts
API filters by fiscal_year, status, agency_code and a few others; it has no
document-code filter, and `contract_id` takes neither a prefix nor a range. So the
job pages each fiscal year's registered contracts (~19,000 a year) and keeps the
records whose id is a master agreement (modules/contractkind, the one owner).
A contract recurs across fiscal years: the latest version wins.
⚠ Through the shared retrying client (extractors.checkbook_post) with a pause
between pages: Checkbook's WAF has blocked bursts before.

    docker compose run --rm --no-deps -T --entrypoint python api discover_checkbook_masters.py            # dry run, 1 page
    docker compose run --rm --no-deps -T --entrypoint python api discover_checkbook_masters.py --apply
"""
import argparse
import asyncio
import re
import sys
import time
import xml.etree.ElementTree as ET

from modules import autoload  # noqa: F401  (sys.path + config bootstrap)
from postgrex import PostgresModelAsync  # noqa: E402
from extractors import checkbook_post  # noqa: E402
from modules import contractkind  # noqa: E402

PAGE = 1000
FIRST_FY = 2014          # the spending lake's first year with order-level payments

DDL = [
    """CREATE TABLE IF NOT EXISTS checkbook_masters (
        contract_id text PRIMARY KEY,
        document_code text,
        vendor text,
        agency text,
        purpose text,
        contract_type text,
        award_method text,
        industry text,
        current_amount numeric,
        original_amount numeric,
        spent_to_date numeric,
        start_date text,
        end_date text,
        registration_date text,
        version integer,
        pin text,
        in_passport boolean NOT NULL,
        fiscal_years integer[],
        checked_at timestamptz NOT NULL DEFAULT now()
    )""",
]


def _norm(s):
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def _num(s):
    try:
        return float(s) if s not in (None, "", "-") else None
    except ValueError:
        return None


def _int(s):
    try:
        return int(s)
    except (TypeError, ValueError):
        return 0


def page(fy, offset):
    body = (f"<request><type_of_data>Contracts</type_of_data><records_from>{offset}</records_from>"
            f"<max_records>{PAGE}</max_records><search_criteria>"
            f"<criteria><name>fiscal_year</name><type>value</type><value>{fy}</value></criteria>"
            f"<criteria><name>status</name><type>value</type><value>registered</value></criteria>"
            f"<criteria><name>category</name><type>value</type><value>all</value></criteria>"
            f"</search_criteria></request>")
    root = ET.fromstring(checkbook_post(body, timeout=180, label="masters").content)
    total = _int(root.findtext(".//record_count"))
    recs = [{e.tag: (e.text or "").strip() for e in t} for t in root.iter("transaction")]
    return total, recs


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write checkbook_masters (default: dry run, one page)")
    ap.add_argument("--first-fy", type=int, default=FIRST_FY)
    ap.add_argument("--last-fy", type=int, default=0, help="default: the fiscal year in progress")
    ap.add_argument("--delay", type=float, default=1.5, help="seconds between Checkbook pages")
    ap.add_argument("--pages", type=int, default=3, help="dry run: pages of one fiscal year to read")
    args = ap.parse_args()
    t = time.gmtime()
    cur_fy = t.tm_year + (1 if t.tm_mon >= 7 else 0)
    last = args.last_fy or cur_fy
    years = list(range(args.first_fy, last + 1)) if args.apply else [last - 1]

    masters, pages, seen = {}, 0, 0
    prefixes = {}
    for fy in years:
        offset, total = 1, None
        while True:
            total, recs = page(fy, offset)
            pages += 1
            seen += len(recs)
            for r in recs:
                cid = _norm(r.get("prime_contract_id"))
                pre = re.match(r"[A-Z]+", cid or "")
                prefixes[pre.group(0) if pre else "?"] = prefixes.get(pre.group(0) if pre else "?", 0) + 1
                if not cid or not contractkind.is_master(cid):
                    continue
                v = _int(r.get("prime_contract_version"))
                cur = masters.get(cid)
                if cur is None or v >= cur["version"]:
                    fys = (cur["fiscal_years"] if cur else set()) | {fy}
                    masters[cid] = {"contract_id": cid, "document_code": r.get("document_code") or None,
                                    "vendor": r.get("prime_vendor") or None,
                                    "agency": r.get("prime_contracting_agency") or None,
                                    "purpose": r.get("prime_contract_purpose") or None,
                                    "contract_type": r.get("prime_contract_type") or None,
                                    "award_method": r.get("prime_contract_award_method") or None,
                                    "industry": r.get("prime_contract_industry") or None,
                                    "current_amount": _num(r.get("prime_contract_current_amount")),
                                    "original_amount": _num(r.get("prime_contract_original_amount")),
                                    "spent_to_date": _num(r.get("prime_vendor_spent_to_date")),
                                    "start_date": r.get("prime_contract_start_date") or None,
                                    "end_date": r.get("prime_contract_end_date") or None,
                                    "registration_date": r.get("prime_contract_registration_date") or None,
                                    "version": v, "pin": r.get("prime_contract_pin") or None,
                                    "fiscal_years": fys}
                else:
                    cur["fiscal_years"].add(fy)
            print(f"  FY{fy}: {min(offset + PAGE - 1, total)}/{total} read, {len(masters)} masters so far", flush=True)
            if (not args.apply and pages >= args.pages) or not recs or offset + PAGE > total:
                break
            offset += PAGE
            time.sleep(args.delay)
        if not args.apply:
            break

    ids = await PostgresModelAsync.select_safe(
        "SELECT DISTINCT upper(regexp_replace(contract_id, '[^A-Za-z0-9]', '', 'g')) AS k "
        "FROM contracts WHERE contract_id IS NOT NULL") or []
    passport = {r["k"] for r in ids}
    for m in masters.values():
        m["in_passport"] = m["contract_id"] in passport
    off = [m for m in masters.values() if not m["in_passport"]]
    print("id prefixes seen:", sorted(prefixes.items(), key=lambda kv: -kv[1])[:12], flush=True)
    print(f"done: {pages} pages, {seen} records, {len(masters)} master agreements "
          f"({len(off)} not in PASSPort){'' if args.apply else ' — DRY RUN, nothing written'}", flush=True)
    for m in sorted(off, key=lambda m: -(m["spent_to_date"] or 0))[:12]:
        print(f"    {m['contract_id']:20} {(m['agency'] or '')[:26]:26} {(m['vendor'] or '')[:26]:26} "
              f"{(m['purpose'] or '')[:40]:40} spent ${(m['spent_to_date'] or 0) / 1e6:.1f}M", flush=True)

    if not masters:
        sys.exit(2)      # zero masters from Checkbook is a failure, never an empty success
    if args.apply:
        for stmt in DDL:
            await PostgresModelAsync.execute(stmt)
        for m in masters.values():
            await PostgresModelAsync.execute(
                """INSERT INTO checkbook_masters (contract_id, document_code, vendor, agency, purpose,
                       contract_type, award_method, industry, current_amount, original_amount, spent_to_date,
                       start_date, end_date, registration_date, version, pin, in_passport, fiscal_years, checked_at)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18, now())
                   ON CONFLICT (contract_id) DO UPDATE SET document_code=EXCLUDED.document_code,
                       vendor=EXCLUDED.vendor, agency=EXCLUDED.agency, purpose=EXCLUDED.purpose,
                       contract_type=EXCLUDED.contract_type, award_method=EXCLUDED.award_method,
                       industry=EXCLUDED.industry, current_amount=EXCLUDED.current_amount,
                       original_amount=EXCLUDED.original_amount, spent_to_date=EXCLUDED.spent_to_date,
                       start_date=EXCLUDED.start_date, end_date=EXCLUDED.end_date,
                       registration_date=EXCLUDED.registration_date, version=EXCLUDED.version,
                       pin=EXCLUDED.pin, in_passport=EXCLUDED.in_passport,
                       fiscal_years=EXCLUDED.fiscal_years, checked_at=now()""",
                [m["contract_id"], m["document_code"], m["vendor"], m["agency"], m["purpose"],
                 m["contract_type"], m["award_method"], m["industry"], m["current_amount"],
                 m["original_amount"], m["spent_to_date"], m["start_date"], m["end_date"],
                 m["registration_date"], m["version"], m["pin"], m["in_passport"],
                 sorted(m["fiscal_years"])])
        n = await PostgresModelAsync.select_safe("SELECT count(*) AS c FROM checkbook_masters")
        print(f"checkbook_masters now holds {n[0]['c'] if n else '?'} rows", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
