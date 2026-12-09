#!/usr/bin/env python3
"""Which master agreement each delivery order was bought under, from Checkbook.

⚠⚠ WHY THIS EXISTS. Agencies buy under a master agreement (MA/MMA) on their own
delivery and purchase orders, often paid to a reseller, and the PAYMENT record
names only the order. Matched on the licence contracts' own ids, the Products
page showed Microsoft as $10.7M paid, while one order under the Citywide
Microsoft ELA was paid $327.5M on 2026-01-20. The link from order to master
exists in Checkbook's CONTRACT records (`parent_contract_id`), not in its
payments, and the API cannot search by parent. So this job:

  1. reads the master agreements the Products page shows (the api's own payload,
     so the set cannot drift from the page);
  2. finds their vendors' orders (DO…/PO…) in the local payment lake;
  3. asks Checkbook for each order's contract record, ONE AT A TIME, and keeps
     `parent_contract_id` — only for orders it has not already resolved, since
     an order's parent does not change;
  4. records Checkbook's own spent-to-date for each master, the figure the page
     reconciles against.

⚠⚠ THE PIN PASS (2026-10-16) does step 3 in bulk. A master's orders carry its PIN,
and `pin` IS a Checkbook search field (`parent_contract_id` is not), so one paged
search returns them all — no $10k floor, no guessing by vendor and term. But a PIN
is not always one master's: OGS00 (DOE buying off State contracts) holds 613,013
records and LAP00 152,746, and R1151 is shared by ~84 masters. So each master is
searched by PIN + its vendor's FMS code (`vendorids.FMS_SQL`), which cut the page's
masters from 980,644 records to 184,277, and only rows whose parent is a page master
are kept. A master whose vendor has no unique code gets its PIN fetched whole only
when the PIN is small (PIN_WHOLE_MAX); the rest keep the per-order lookup.
Measured 2026-10-16 over the page's 346 masters: 299 searches, 210,690 records,
87,669 orders (13,203 before); with them the api's own coverage rule moves 157 of
the 171 masters stuck at Checkbook's total to measured. The api carries them as it
is: its lake scan went 8.1s -> 20.2s and its peak memory 260 -> 499 MB (cap 3 GB).

Dry run 2026-09-29 (600 largest of 3,523 candidate orders, 98.3% of their $1.12B):
Microsoft's masters reconciled at 98-100% of Checkbook's spent-to-date ($866.8M
of $874.3M), LexisNexis's at 86-90%, Gartner's 2019 agreement at 0%.

Run on the box (never `exec` into the api: the 04:00 restart would kill it):
    docker compose run --rm --no-deps -T --entrypoint python api refresh_master_orders.py           # dry run
    docker compose run --rm --no-deps -T --entrypoint python api refresh_master_orders.py --apply
Dry run touches nothing (no DDL, no writes) and looks up at most --sample orders.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET

from modules import autoload  # noqa: F401  (sys.path + config bootstrap)
from postgrex import PostgresModelAsync  # noqa: E402
from extractors import checkbook_post  # noqa: E402
from modules import contractkind  # noqa: E402
from modules import spendgrain  # noqa: E402
from modules import vendorids  # noqa: E402

API = os.environ.get("MASTER_ORDERS_API", "http://api:8000")
LAKE = os.environ.get("SPENDING_DATA_BASE", "/data/spending")
# Payment-record ids that are orders placed under an agreement.
# ⚠ CTA (2026-10-17): task orders under an MMA. Gartner's and Dataminr's citywide/NYCEM
# masters buy only through them (Gartner 2014: $14.2M spent, $0.58M traced from DO/PO), and
# Checkbook names the master as each CTA's parent. PO covers PON/POD too.
ORDER_ID = r"^(DO|PO|CTA)"
# The 3-digit agency an order's id carries, after any of those prefixes: DO1040… / PON1040… /
# CTA1017… -> 040 / 040 / 017. ⚠ Never a fixed position: substr(id, 4, 3) read "104" for PON
# and "185" for CTA1857, so an agency-scoped master never matched them.
ORDER_AGENCY_RE = r"^(?:DO|PO[A-Z]?|CTA)[0-9]([0-9]{3})"
# Rows per PIN search page: what Checkbook honours (CHECKBOOK_MAX_RECORDS, #109).
PIN_PAGE = 20000
# A PIN searched WITHOUT a vendor code is fetched whole only up to this many records:
# above it the PIN is shared (OGS00, LAP00) and nearly every record is another master's.
PIN_WHOLE_MAX = 20000
# ...except a master's OWN PIN when its vendor has no unique FMS code (not in PASSPort, or
# a name shared by two companies): fetched whole up to here, about 10 pages, and filtered
# to page masters. Measured 2026-10-17: LAP00 (152,746) + B2172 (24,666) took 74s and
# traced every order of Apex, Voyager Sopris and both Follett masters, each summing to
# Checkbook's own figure (Apex $4,191,222 of $4,191,222). OGS00 (613,013) stays out.
SHARED_PIN_WHOLE_MAX = 200000
# ⚠⚠ ORDER PINS (2026-10-16). A master's orders do not always carry the master's PIN:
# Mythics' citywide Oracle master (MA185820171202597, PIN ...KXLA006) has 13 orders
# under its own PIN and 168 ($110.0M) under 85817O0037001 and 85817G8247KXLA002, most
# of them paid to its old name "MYTHICS INC" — which the vendor-name candidate rule
# never looks up either. So the PINs its KNOWN orders carry are searched too. An order
# known only from the per-order lookup has no stored PIN until asked: up to this many
# of a master's largest such orders are looked up (once: the PIN is then stored).
ORDER_PIN_SAMPLE = 3
# A resolved order's parent never changes; an UNFOUND one is re-asked after this.
RECHECK_UNFOUND_DAYS = 30
# ⚠⚠ SETTLED MASTERS (2026-10-18). The 10-18 run took 4h17m, about half of it asking
# Checkbook for all 1,166 masters one at a time and the rest their PIN searches. A master
# is SETTLED, and neither asked nor PIN-searched, when it ended over SETTLED_AFTER_YEARS
# ago, Checkbook found it before, and nothing has moved on it since FY current-
# QUIET_FYS: no City payment on its orders and no order dated in those years. Measured on
# prod 2026-10-18: 692 of 1,157. ⚠ The end date ALONE is not enough: 67 masters that
# "ended" over 2 years ago carry 74,981 orders dated 2+ fiscal years after it (a term
# extended without the list's end date moving), so activity decides, not the date.
# Its links and totals are untouched (totals read every link each run), and every settled
# master is asked again once its last check is RECHECK_SETTLED_DAYS old.
SETTLED_AFTER_YEARS = 2
# ⚠⚠ UNTRACED MASTERS (2026-10-18). 433 of the 1,166 traced masters had no order found;
# 119 of them carry Checkbook spending, $1,079.5M (7.4% of all masters' spent-to-date),
# mostly citywide consulting MMAs of 2013-2024 whose orders the PIN search misses. Their
# vendors' candidate orders are looked up one at a time, LARGEST FIRST, up to this many a
# run: a sample of the 40 largest found 7 that belong to one ($190.6M paid), 32 that
# Checkbook does not know. An order asked once is never asked again by this stage, so a
# run's lookups always go to new orders. 600 at ~5.5s is about 55 minutes.
UNTRACED_LOOKUPS = 600
QUIET_FYS = 2
RECHECK_SETTLED_DAYS = 180
# The fiscal year an order's id carries: DO1858 2024 ... -> 2024.
ORDER_FY_RE = r"^(?:DO|PO[A-Z]?|CTA)[0-9]{4}(20[0-9]{2})"

DDL = [
    """CREATE TABLE IF NOT EXISTS checkbook_order_parent (
        order_id text PRIMARY KEY,
        parent_contract_id text,
        found boolean NOT NULL,
        vendor text, purpose text, agency text,
        cb_spent_to_date numeric,
        checked_at timestamptz NOT NULL DEFAULT now())""",
    "CREATE INDEX IF NOT EXISTS idx_cop_parent ON checkbook_order_parent (parent_contract_id)",
    # The order's own PIN: often NOT its master's (see ORDER PINS below).
    "ALTER TABLE checkbook_order_parent ADD COLUMN IF NOT EXISTS pin text",
    """CREATE TABLE IF NOT EXISTS checkbook_master_spent (
        master_id text PRIMARY KEY,
        found boolean NOT NULL,
        cb_current_amount numeric, cb_spent_to_date numeric,
        vendor text, purpose text,
        checked_at timestamptz NOT NULL DEFAULT now())""",
]


def _norm(s):
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def _num(s):
    try:
        return float(s) if s not in (None, "", "-") else None
    except ValueError:
        return None


class CheckbookRefused(RuntimeError):
    """Checkbook answered (HTTP 200) with a non-success <result>: an ERROR, never
    "not in Checkbook". The existing row is kept and the lookup counted as refused."""


def refusal(root) -> str | None:
    """Why Checkbook refused this request, or None when it answered `success`.
    ⚠ Strict: a reply without a <status><result> of success is a refusal too."""
    result = (root.findtext(".//status/result") or "").strip()
    if result.lower() == "success":
        return None
    msg = " ".join((e.text or "").strip() for e in root.iter() if e.tag in ("description", "message"))
    return f"Checkbook answered {result or 'no result'!r}: {msg[:200]}"


def contract_record(cid: str):
    """Checkbook's registered contract record for one id, or None when absent.
    Raises CheckbookRefused on a `<result>failure</result>` reply (review 2026-11-10
    M8: it was stored as found=false, over the master's good figures)."""
    body = (f"<request><type_of_data>Contracts</type_of_data><records_from>1</records_from>"
            f"<max_records>20</max_records><search_criteria>"
            f"<criteria><name>contract_id</name><type>value</type><value>{cid}</value></criteria>"
            f"<criteria><name>status</name><type>value</type><value>registered</value></criteria>"
            f"<criteria><name>category</name><type>value</type><value>all</value></criteria>"
            f"</search_criteria></request>")
    resp = checkbook_post(body, timeout=120, label="master-orders")
    root = ET.fromstring(resp.content)
    why = refusal(root)
    if why:
        raise CheckbookRefused(f"{cid}: {why}")
    recs = [{e.tag: (e.text or "").strip() for e in t} for t in root.iter("transaction")]
    return recs[0] if recs else None



PIN_COLUMNS = ("document_code", "prime_contract_id", "parent_contract_id", "prime_vendor",
               "prime_vendor_spent_to_date", "prime_contracting_agency", "prime_contract_pin")


def pin_page(pin: str, vendor_code, start: int = 1, size: int = PIN_PAGE):
    """(record_count, rows) for one page of a PIN search, narrowed to one vendor when
    `vendor_code` is given. ⚠ Response columns take `prime_*` names: a plain name is
    an error, not empty data."""
    crit = [("pin", pin)] + ([("vendor_code", vendor_code)] if vendor_code else []) + \
           [("status", "registered"), ("category", "all")]
    body = (f"<request><type_of_data>Contracts</type_of_data><records_from>{start}</records_from>"
            f"<max_records>{size}</max_records><search_criteria>"
            + "".join(f"<criteria><name>{k}</name><type>value</type><value>{v}</value></criteria>"
                      for k, v in crit)
            + "</search_criteria><response_columns>"
            + "".join(f"<column>{c}</column>" for c in PIN_COLUMNS)
            + "</response_columns></request>")
    resp = checkbook_post(body, timeout=300, label="master-orders-pin")
    root = ET.fromstring(resp.content)
    if (root.findtext(".//result") or "").strip() != "success":
        raise RuntimeError(f"PIN {pin}: {(root.findtext('.//description') or 'failure').strip()[:200]}")
    rows = [{e.tag: (e.text or "").strip() for e in t} for t in root.iter("transaction")]
    return int(root.findtext(".//record_count") or 0), rows


def pin_keys(masters, fms):
    """The PIN searches to run: ({(pin, vendor_code or None): [master ids]}, [unsearchable ids]).

    `masters` is [(master id, pin, [vendor names to try])]; `fms` maps vendorids.key(name)
    to the vendor's FMS code. A master whose names resolve to no code gets a whole-PIN
    key (None), which the caller fetches only when the PIN is small."""
    keys, none = {}, []
    for mid, pin, names in masters:
        pin = (pin or "").strip()
        if not pin or pin == "-":
            none.append(mid)
            continue
        code = next((fms[k] for k in (vendorids.key(n) for n in names if n) if k in fms), None)
        keys.setdefault((pin, code), []).append(mid)
    return keys, none


def children_of(rows, master_ids):
    """{order id: row} for the rows whose parent is one of `master_ids` (normalized)."""
    out = {}
    for r in rows:
        parent = _norm(r.get("parent_contract_id"))
        oid = _norm(r.get("prime_contract_id"))
        if parent in master_ids and oid and oid != parent:
            out[oid] = dict(r, parent=parent)
    return out


PROBE_EVERY_S = 15 * 60


def checkbook_up() -> bool:
    """ONE small request, no retries, short timeout: is the API answering at all?
    The shared client retries each request for ~17 minutes, which is right for a
    throttle and wrong for an outage: the night of 2026-09-29/30 the API was down
    ~9h and ten blind attempts each spent 15 minutes timing out."""
    import requests
    body = ("<request><type_of_data>Contracts</type_of_data><records_from>1</records_from>"
            "<max_records>1</max_records><search_criteria><criteria><name>status</name>"
            "<type>value</type><value>registered</value></criteria></search_criteria></request>")
    try:
        r = requests.post("https://www.checkbooknyc.com/api", data=body, timeout=30)
        ET.fromstring(r.content)
        return r.status_code == 200
    except Exception:  # noqa: BLE001 - any failure means "not now"
        return False


def wait_for_checkbook(deadline: float) -> bool:
    """Probe every 15 minutes until the API answers or `deadline` (epoch) passes."""
    while True:
        if checkbook_up():
            return True
        if time.time() + PROBE_EVERY_S > deadline:
            return False
        print(f"  Checkbook API not answering; next probe in {PROBE_EVERY_S // 60} min", flush=True)
        time.sleep(PROBE_EVERY_S)


def masters_from_list():
    """Every technology master agreement the Master agreements list shows (2026-10-17: 1,166,
    of which the Products page's licences are 346), from the api's own payload."""
    with urllib.request.urlopen(f"{API}/oce/digital-reform/masters", timeout=300) as r:
        payload = json.load(r)
    rows = payload.get("rows") or []
    ms = [dict(r, normalized_contract_id=_norm(r.get("contract_id")))
          for r in rows if contractkind.is_master(r.get("contract_id"))]
    # ⚠ A cold or failing scope answers {"available": false}: read as [], the totals were
    # rebuilt from the Products page's masters alone and ~820 masters lost their paid figure.
    if payload.get("available") is False or not ms:
        raise SystemExit("no master agreements in the masters list — refusing to trace the page's alone")
    return ms


def all_masters(page, listed):
    """The Products page's masters first, then the list's others, each id once."""
    seen, out = set(), []
    for m in list(page) + list(listed):
        mid = _norm(m.get("normalized_contract_id") or m.get("contract_id"))
        if mid and mid not in seen:
            seen.add(mid)
            out.append(m)
    return out


def masters_from_page():
    """The master agreements the Products page shows, from the api's own payload."""
    with urllib.request.urlopen(f"{API}/oce/licenses/contracts?limit=5000", timeout=300) as r:
        rows = json.load(r).get("rows") or []
    ms = [r for r in rows if contractkind.is_master(r.get("contract_id"))]
    if not ms:
        raise SystemExit("no master agreements in the licence payload — refusing to run on nothing")
    return ms


# Agencies whose master agreements every agency orders under (DCAS citywide, OTI).
CITYWIDE_AGENCIES = {"857", "858"}
# A payment can trail an agreement's end, or precede its registration, by a while.
TERM_SLACK_DAYS = 365


def _agency_of(cid):
    """The 3-digit agency code an agreement's or order's id carries: MA1040… / DO1040… -> 040."""
    m = re.match(r"^(?:M?MA|DO|PO[A-Z]?|CTA)\d(\d{3})", _norm(cid))
    return m.group(1) if m else None


def _iso(mmddyyyy):
    m = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", (mmddyyyy or "").strip())
    return f"{m.group(3)}-{m.group(1)}-{m.group(2)}" if m else None


def candidate_orders(masters, since_fy):
    """Orders that could sit under these masters, largest first: [(order_id, paid)].

    ⚠⚠ NARROWED (owner, 2026-09-30), because the order -> agreement link exists only
    in each order's own Checkbook record, one lookup per order (the spending feed has
    no parent column and the contracts listing has no orders: both probed). Vendor
    alone gave 87,082 candidates for 348 masters (~4 days of lookups); an order must
    also be placed by the master's agency (its id says which: DO1040… is DOE), unless
    the master is citywide (DCAS 857, OTI 858), and paid within the master's term,
    give or take TERM_SLACK_DAYS. Measured on prod: 36,934 candidates."""
    import duckdb
    if LAKE.startswith(("http://", "https://")):
        raise SystemExit(f"SPENDING_DATA_BASE is remote ({LAKE}); this job reads the local lake only")
    mrows = []
    for m in masters:
        v = _norm(m.get("vendor_name"))
        if not v:
            continue
        ag = _agency_of(m.get("normalized_contract_id") or m.get("contract_id"))
        mrows.append((v, ag or "", bool(ag in CITYWIDE_AGENCIES or not ag),
                      _iso(m.get("start_date")) or "1900-01-01", _iso(m.get("end_date")) or "2999-12-31"))
    con = duckdb.connect()
    con.execute("SET memory_limit='1500MB'; SET threads=2")
    con.execute("CREATE TABLE m (v VARCHAR, ag VARCHAR, cw BOOLEAN, s VARCHAR, e VARCHAR)")
    con.executemany("INSERT INTO m VALUES (?,?,?,?,?)", mrows)
    glob = os.path.join(LAKE, "fiscal_year=*", "*.parquet")
    # ⚠ Filter the RAW columns (no function over contract_id in the predicate
    # beyond the prefix test) and group only this vendor subset: 8.6M distinct
    # ids across the whole lake is the documented OOM.
    rows = con.execute(
        f"WITH o AS (SELECT upper(contract_id) AS k, "
        f"   regexp_replace(upper(payee_name), '[^A-Z0-9]', '', 'g') AS v, "
        f"   min(issue_date) AS d0, max(issue_date) AS d1, sum(TRY_CAST(check_amount AS DOUBLE)) AS paid "
        f" FROM read_parquet('{glob}', union_by_name=true) "
        f" WHERE fiscal_year >= ? AND contract_id IS NOT NULL AND {spendgrain.CITY_PAYMENT} "
        f"   AND regexp_matches(upper(contract_id), '{ORDER_ID}') "
        f"   AND regexp_replace(upper(payee_name), '[^A-Z0-9]', '', 'g') IN (SELECT v FROM m) "
        f" GROUP BY 1, 2) "
        f"SELECT o.k, max(o.paid) FROM o JOIN m ON o.v = m.v "
        f"WHERE (m.cw OR regexp_extract(o.k, '{ORDER_AGENCY_RE}', 1) = m.ag) "
        f"  AND o.d1 >= CAST(CAST(m.s AS DATE) - INTERVAL {TERM_SLACK_DAYS} DAY AS VARCHAR) "
        f"  AND o.d0 <= CAST(CAST(m.e AS DATE) + INTERVAL {TERM_SLACK_DAYS} DAY AS VARCHAR) "
        f"GROUP BY 1 ORDER BY 2 DESC",
        [since_fy]).fetchall()
    con.close()
    return [(k, float(p or 0)) for k, p in rows]


def _record(cid, deadline, args):
    """contract_record, but an outage mid-run waits for the API (up to the run's
    deadline) and asks again, instead of ending the run."""
    while True:
        try:
            return contract_record(cid)
        except CheckbookRefused:
            raise                      # Checkbook answered and refused: not an outage
        except Exception as exc:  # noqa: BLE001 - checkbook_post exhausted its retries
            print(f"  {cid}: {type(exc).__name__} after retries; waiting for the API", flush=True)
            if not wait_for_checkbook(deadline):
                raise SystemExit(f"Checkbook's API stopped answering for the rest of the "
                                 f"{args.wait_hours:g}h window") from exc


def _pin(pin, code, start, size, deadline, args):
    """pin_page, but an outage mid-run waits for the API, as _record does."""
    while True:
        try:
            return pin_page(pin, code, start, size)
        except RuntimeError:
            raise                      # Checkbook answered and refused: not an outage
        except Exception as exc:  # noqa: BLE001 - checkbook_post exhausted its retries
            print(f"  PIN {pin}: {type(exc).__name__} after retries; waiting for the API", flush=True)
            if not wait_for_checkbook(deadline):
                raise SystemExit(f"Checkbook's API stopped answering for the rest of the "
                                 f"{args.wait_hours:g}h window") from exc


class _Conn:
    """provenance.record's connection shape over the shared pool."""
    async def execute(self, sql, *args):
        return await PostgresModelAsync.execute(sql, list(args))


UPSERT_PIN_ORDERS = (
    "INSERT INTO checkbook_order_parent (order_id, parent_contract_id, found, vendor, agency, "
    "cb_spent_to_date, pin, checked_at) "
    "SELECT o, p, true, v, a, NULLIF(s, '')::numeric, NULLIF(n, ''), now() "
    "FROM unnest($1::text[], $2::text[], $3::text[], $4::text[], $5::text[], $6::text[]) AS t(o, p, v, a, s, n) "
    # ⚠ `purpose` is left alone: the PIN search does not ask for it, and the per-order
    # lookup's value must not be overwritten with NULL.
    "ON CONFLICT (order_id) DO UPDATE SET parent_contract_id=EXCLUDED.parent_contract_id, found=true, "
    "vendor=EXCLUDED.vendor, agency=EXCLUDED.agency, cb_spent_to_date=EXCLUDED.cb_spent_to_date, "
    "pin=coalesce(EXCLUDED.pin, checkbook_order_parent.pin), checked_at=now()")

STORE_ORDER_PINS = (
    "UPDATE checkbook_order_parent c SET pin = t.n FROM unnest($1::text[], $2::text[]) AS t(o, n) "
    "WHERE c.order_id = t.o")



async def order_pins(page_ids, resolved, searched_pins, args, deadline):
    """({order id: pin} learned by lookup, {pin not yet searched: [page masters whose orders carry it]}).

    A master's orders' PINs come from this run's PIN rows, from stored PINs, and — for an
    order known only from the per-order lookup — from its own Checkbook record, asked for
    up to ORDER_PIN_SAMPLE of the master's largest such orders."""
    try:
        known = await PostgresModelAsync.select_safe(
            "SELECT parent_contract_id AS m, order_id AS o, pin FROM checkbook_order_parent "
            "WHERE found AND parent_contract_id = ANY($1::text[]) "
            "ORDER BY cb_spent_to_date DESC NULLS LAST", [sorted(page_ids)]) or []
    except Exception as exc:  # noqa: BLE001 - before the first --apply the column does not exist
        print(f"  order PINs: stored PINs unreadable ({type(exc).__name__}); using this run's only", flush=True)
        known = []
    pins, ask = {}, {}
    for oid, r in resolved.items():
        p = (r.get("prime_contract_pin") or "").strip()
        if p and p != "-":
            pins.setdefault(r["parent"], set()).add(p)
    for r in known:
        if r["o"] in resolved:
            continue
        if r.get("pin"):
            pins.setdefault(r["m"], set()).add(r["pin"])
        elif len(ask.setdefault(r["m"], [])) < ORDER_PIN_SAMPLE:
            ask[r["m"]].append(r["o"])
    todo = [o for os_ in ask.values() for o in os_]
    if not args.apply:
        todo = todo[:args.sample]
    print(f"order PINs: asking Checkbook for {len(todo)} orders' PINs "
          f"({len(ask)} masters have orders with none stored)", flush=True)
    learned = {}
    for i, oid in enumerate(todo, 1):
        rec = _record(oid, deadline, args) or {}
        p = (rec.get("prime_contract_pin") or "").strip()
        parent = _norm(rec.get("parent_contract_id"))
        if p and p != "-":
            learned[oid] = p
            if parent in page_ids:
                pins.setdefault(parent, set()).add(p)
        if i % 100 == 0:
            print(f"  {i}/{len(todo)} order PINs asked", flush=True)
        time.sleep(args.delay)
    extra = {}
    for m, ps in pins.items():
        for p in ps - set(searched_pins):
            extra.setdefault(p, []).append(m)
    return learned, extra


async def pin_pass(mpins, args, deadline):
    """Every order of the page's masters that a PIN search finds: returns
    (resolved order ids, records fetched, keys searched, masters left to the per-order lookup)."""
    from extractors import take_pages
    try:
        fms = vendorids.from_rows(await PostgresModelAsync.select_safe(vendorids.FMS_SQL))
    except Exception as exc:  # noqa: BLE001 - whole-PIN keys still run; the gap is printed
        print(f"  ⚠ FMS vendor codes unavailable ({type(exc).__name__}): PINs are searched without them", flush=True)
        fms = {}
    keys, left = pin_keys(mpins, fms)
    page_ids = {mid for mid, _, _ in mpins}
    items = sorted(keys.items(), key=lambda kv: (kv[0][1] is None, kv[0][0], kv[0][1] or ""))
    if not args.apply:
        items = items[:args.sample]
    print(f"PIN pass: {len(keys)} searches ({sum(1 for k in keys if k[1])} narrowed by vendor code) "
          f"for {len(mpins) - len(left)} masters; {len(left)} have no PIN"
          f"{'' if args.apply else f' (DRY RUN: first {len(items)} searches, nothing written)'}", flush=True)
    take_pages()                       # this pass's pages only
    resolved, fetched, searched = {}, 0, 0

    def fetch(pin, code):
        nonlocal fetched
        start, n = 1, None
        while n is None or start <= n:
            n, rows = _pin(pin, code, start, PIN_PAGE, deadline, args)
            fetched += len(rows)
            resolved.update(children_of(rows, page_ids))
            start += PIN_PAGE
            time.sleep(args.delay)

    for (pin, code), mids in items:
        if code is None:
            n, _ = _pin(pin, None, 1, 1, deadline, args)
            time.sleep(args.delay)
            if n > SHARED_PIN_WHOLE_MAX:
                print(f"  PIN {pin}: {n:,} records and no unique vendor code for {len(mids)} master(s) "
                      f"— left to the per-order lookup", flush=True)
                left.extend(mids)
                continue
        searched += 1
        fetch(pin, code)
        if searched % 25 == 0:
            print(f"  {searched}/{len(items)} searches, {fetched:,} records, {len(resolved):,} orders", flush=True)

    # ⚠⚠ ORDER PINS: the PINs a master's known orders carry, searched too (Mythics).
    learned, extra = await order_pins(page_ids, resolved, {p for p, _ in keys}, args, deadline)
    before = len(resolved)
    codes = {}
    for (pin, code), mids in keys.items():
        for m in mids:
            codes.setdefault(m, code)
    for pin, mids in (sorted(extra.items()) if args.apply else sorted(extra.items())[:args.sample]):
        n, _ = _pin(pin, None, 1, 1, deadline, args)
        time.sleep(args.delay)
        # Small: fetched whole (children_of keeps only page masters' orders), so an order
        # paid under a vendor's OLD name and code is found too. Large: narrowed by code.
        if n <= PIN_WHOLE_MAX:
            searched += 1
            fetch(pin, None)
        else:
            for code in sorted({codes.get(m) for m in mids} - {None}):
                searched += 1
                fetch(pin, code)
    print(f"order PINs: {len(learned)} learned by lookup, {len(extra)} new PINs searched, "
          f"{len(resolved) - before:,} more orders", flush=True)
    pages = take_pages()
    print(f"PIN pass: {searched} searches, {fetched:,} records, {len(resolved):,} orders of "
          f"{len({r['parent'] for r in resolved.values()})} page masters", flush=True)
    if not args.apply:
        for oid, r in list(resolved.items())[:5]:
            print(f"  {oid} -> {r['parent']} ({r.get('prime_vendor')})", flush=True)
        return set(resolved), fetched, searched, left
    rows = list(resolved.items())
    for i in range(0, len(rows), 5000):
        chunk = rows[i:i + 5000]
        await PostgresModelAsync.execute(UPSERT_PIN_ORDERS, [
            [o for o, _ in chunk], [r["parent"] for _, r in chunk],
            [r.get("prime_vendor") or None for _, r in chunk],
            [r.get("prime_contracting_agency") or None for _, r in chunk],
            [str(_num(r.get("prime_vendor_spent_to_date")) or "") for _, r in chunk],
            [(r.get("prime_contract_pin") or "").strip().strip("-") for _, r in chunk]])
    if learned:
        await PostgresModelAsync.execute(STORE_ORDER_PINS, [list(learned), list(learned.values())])
    # ⚠ ONE provenance record for the pass (kind 'pages', status 'incremental': it
    # re-asks part of the table) — test_a_manifest_becomes_one_record_of_kind_pages.
    if pages:
        import tempfile
        from extractors import write_page_manifest
        from modules import provenance, rawarchive
        try:
            with tempfile.NamedTemporaryFile(suffix=".manifest.jsonl", delete=False) as fh:
                path = fh.name
            write_page_manifest(path, pages, domain="master-orders-pin", records=len(resolved))
            with open(path, "rb") as fh:
                body = fh.read()
            os.unlink(path)
            src = provenance.manifest_source(body, archive=False)
            rawarchive.archive(body, src["manifest_sha256"], source_url=src["url"], kind="page-manifest",
                               digest=src["sha256"], table="checkbook_order_parent")
            ok = await provenance.record(_Conn(), "checkbook_order_parent",
                                         {"source": src, "status": "incremental", "rows": len(resolved)})
            print(f"provenance {'recorded' if ok else 'NOT recorded'}: {len(pages)} pages", flush=True)
        except Exception as exc:  # noqa: BLE001 - the orders stand; the gap is reported
            print(f"⚠ provenance not recorded for the PIN pass: {exc!r}", flush=True)
    return set(resolved), fetched, searched, left


# ⚠⚠ PER-MASTER TOTALS (2026-10-17). Tracing all 1,166 technology masters finds ~700,000
# orders; the api's in-memory per-order scan was OOM-killed at its 3 GB cap with them
# (97,000 orders: 37s, 705 MB). So the JOB, in its own container, totals each master's City
# payments once a run and writes small tables the api reads whole: by fiscal year, by
# ordering agency, by payee, and its largest orders. The Products page keeps its per-order
# path. Each table is rebuilt as <name>_new and swapped in one transaction.
TOP_PAYEES, TOP_ORDERS = 10, 25
TOTALS_DDL = {
    "master_paid_total": "(master_id text PRIMARY KEY, paid numeric, orders_paid int, orders_linked int, "
                         "lake_as_of text, computed_at timestamptz NOT NULL DEFAULT now())",
    "master_paid_year": "(master_id text, fy int, paid numeric, orders int)",
    "master_paid_agency": "(master_id text, agency text, orders int, paid numeric)",
    "master_paid_payee": "(master_id text, payee text, orders int, paid numeric)",
    "master_top_orders": "(master_id text, order_id text, agency text, payee text, paid numeric, rank int)",
}


def compute_master_totals(links, lake=None):
    """{table: [row tuples]} from [(order_id, master_id, agency)] and the payment lake's
    City payments (spendgrain.CITY_PAYMENT: a sub-vendor row is never City paid). Blocking;
    the job's own process, never the api."""
    import csv
    import duckdb
    import resource
    import tempfile
    lake = lake or LAKE
    if lake.startswith(("http://", "https://")):
        raise SystemExit(f"SPENDING_DATA_BASE is remote ({lake}); this job reads the local lake only")
    with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["o", "m", "ag"])
        w.writerows(links)
        path = fh.name
    t0 = time.time()
    con = duckdb.connect()
    con.execute("SET memory_limit='1500MB'; SET threads=2")
    try:
        con.execute(f"CREATE TABLE l AS SELECT * FROM read_csv('{path}', header=true, all_varchar=true)")
    finally:
        os.unlink(path)
    glob = os.path.join(lake, "fiscal_year=*", "*.parquet")
    # ⚠ The RAW contract_id against the links (the lake stores ids un-dashed and upper-case):
    # a function over the column defeats row-group pruning (#160).
    con.execute(
        f"CREATE TABLE p AS SELECT l.m, l.ag, s.k, s.fy, s.amt, s.payee FROM ("
        f"  SELECT contract_id AS k, TRY_CAST(fiscal_year AS INT) AS fy, "
        f"         TRY_CAST(check_amount AS DOUBLE) AS amt, payee_name AS payee, issue_date "
        f"  FROM read_parquet('{glob}', union_by_name=true) "
        f"  WHERE contract_id IN (SELECT o FROM l) AND {spendgrain.CITY_PAYMENT}) s "
        f"JOIN l ON l.o = s.k")
    q = lambda sql: [tuple(r) for r in con.execute(sql).fetchall()]
    as_of = con.execute(
        f"SELECT max(issue_date) FROM read_parquet('{glob}', union_by_name=true) "
        f"WHERE contract_id IN (SELECT o FROM l) AND issue_date <= ?", [time.strftime("%Y-%m-%d")]).fetchone()[0]
    out = {
        "master_paid_total": q(
            "SELECT l2.m, coalesce(p2.paid, 0), coalesce(p2.n, 0), l2.linked, NULL FROM "
            "(SELECT m, count(*) AS linked FROM l GROUP BY m) l2 LEFT JOIN "
            "(SELECT m, sum(amt) AS paid, count(DISTINCT k) AS n FROM p GROUP BY m) p2 ON p2.m = l2.m"),
        "master_paid_year": q("SELECT m, fy, sum(amt), count(DISTINCT k) FROM p WHERE fy IS NOT NULL GROUP BY m, fy"),
        "master_paid_agency": q("SELECT m, coalesce(ag, ''), count(DISTINCT k), sum(amt) FROM p GROUP BY m, ag"),
        "master_paid_payee": q(
            f"SELECT m, coalesce(payee, ''), count(DISTINCT k), sum(amt) FROM p GROUP BY m, payee "
            f"QUALIFY row_number() OVER (PARTITION BY m ORDER BY sum(amt) DESC) <= {TOP_PAYEES}"),
        "master_top_orders": q(
            f"SELECT m, k, max(ag), arg_max(payee, amt), sum(amt), "
            f"row_number() OVER (PARTITION BY m ORDER BY sum(amt) DESC) AS rk FROM p GROUP BY m, k "
            f"QUALIFY rk <= {TOP_ORDERS}"),
    }
    out["master_paid_total"] = [r[:4] + (str(as_of or ""),) for r in out["master_paid_total"]]
    con.close()
    stats = {"seconds": round(time.time() - t0, 1),
             "peak_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
             "links": len(links), "as_of": str(as_of or "")}
    return out, stats


# A rebuilt master_paid_total keeping less than this share of the live table's masters or
# paid total is refused: a shrunken master list or a broken lake join, never real change.
TOTALS_MIN_SHARE = 0.5


def totals_shrink_error(live_rows, live_paid, new_rows, new_paid):
    """Why a rebuilt master_paid_total must not replace the live one, or None."""
    if live_rows and new_rows < live_rows * TOTALS_MIN_SHARE:
        return f"{new_rows:,} masters with links vs {live_rows:,} live"
    if live_paid and new_paid < live_paid * TOTALS_MIN_SHARE:
        return f"${new_paid / 1e6:,.1f}M paid vs ${live_paid / 1e6:,.1f}M live"
    return None


async def write_master_totals(totals):
    """Rebuild each table as <name>_new, then swap all five in ONE transaction, so a reader
    never sees a half-written set. Refuses (SystemExit) a set that shrinks the live one."""
    new = totals.get("master_paid_total") or []
    live = {}
    exists = await PostgresModelAsync.select_safe(
        "SELECT to_regclass('public.master_paid_total') IS NOT NULL AS t")
    if exists and exists[0]["t"]:          # a first run has nothing to shrink
        live = (await PostgresModelAsync.select_safe(
            "SELECT count(*) AS n, sum(paid)::float8 AS paid FROM master_paid_total") or [{}])[0]
    why = totals_shrink_error(int(live.get("n") or 0), float(live.get("paid") or 0),
                              len(new), sum(float(r[1] or 0) for r in new))
    if why:
        raise SystemExit(f"refusing to swap the master totals: {why}")
    for name, cols in TOTALS_DDL.items():
        await PostgresModelAsync.execute(f"DROP TABLE IF EXISTS {name}_new")
        await PostgresModelAsync.execute(f"CREATE TABLE {name}_new {cols}")
        rows = totals.get(name) or []
        width = len(rows[0]) if rows else 0
        for i in range(0, len(rows), 5000):
            chunk = rows[i:i + 5000]
            cols_t = [[None if r[j] is None else str(r[j]) for r in chunk] for j in range(width)]
            names = [c.split()[0] for c in cols[1:-1].split(", ") if not c.startswith("computed_at")][:width]
            # Every column travels as text[] and is cast to its declared type in SQL.
            await PostgresModelAsync.execute(
                f"INSERT INTO {name}_new ({', '.join(names)}) SELECT "
                + ", ".join(f"t.c{j}::{_pgtype(cols, names[j])}" for j in range(width))
                + " FROM unnest(" + ", ".join(f"${j + 1}::text[]" for j in range(width)) + ") AS t("
                + ", ".join(f"c{j}" for j in range(width)) + ")", cols_t)
    swap = "; ".join(f"DROP TABLE IF EXISTS {n}; ALTER TABLE {n}_new RENAME TO {n}" for n in TOTALS_DDL)
    await PostgresModelAsync.execute(f"BEGIN; {swap}; COMMIT")


def _pgtype(cols, name):
    """The declared type of `name` in a TOTALS_DDL column list."""
    for c in cols.strip("()").split(", "):
        parts = c.split()
        if parts[0] == name:
            return parts[1]
    raise KeyError(name)


def _fy_of(mmddyyyy):
    s = str(mmddyyyy or "").strip()
    if len(s) != 10 or not s[-4:].isdigit():
        return None
    y, m = int(s[-4:]), int(s[:2])
    return y + 1 if m >= 7 else y      # NYC fiscal year ends June 30


def settled_masters(masters, spent, paid_fys, order_fys, today):
    """The masters this run need not ask Checkbook about (see SETTLED MASTERS).

    masters: the traced rows (end_date MM/DD/YYYY); spent: {id: (found, days since checked)};
    paid_fys: {id: set of fiscal years with City payments}; order_fys: {id: newest order FY}."""
    cur_fy = today.year + 1 if today.month >= 7 else today.year
    since = cur_fy - QUIET_FYS
    out = set()
    for m in masters:
        mid = _norm(m.get("normalized_contract_id") or m.get("contract_id"))
        end = str(m.get("end_date") or "").strip()
        if len(end) != 10 or not end[-4:].isdigit():
            continue                                   # no end date: never settled
        e = (int(end[-4:]), int(end[:2]), int(end[3:5]))
        if e >= (today.year - SETTLED_AFTER_YEARS, today.month, today.day):
            continue
        found, age = spent.get(mid, (False, None))
        if not found or age is None or age >= RECHECK_SETTLED_DAYS:
            continue
        if any(f >= since for f in paid_fys.get(mid, ())) or (order_fys.get(mid) or 0) >= since:
            continue
        out.add(mid)
    return out


def untraced_masters(masters, linked, spent):
    """The traced masters with Checkbook spending and no order found yet."""
    out = []
    for m in masters:
        mid = _norm(m.get("normalized_contract_id") or m.get("contract_id"))
        if mid not in linked and spent.get(mid, 0) > 0:
            out.append(m)
    return out


async def _settled(ms_all):
    """Reads what settled_masters needs; on any failure nothing is skipped."""
    import datetime
    try:
        spent = {r["m"]: (r["found"], r["age"]) for r in await PostgresModelAsync.select_safe(
            "SELECT master_id AS m, found, extract(day FROM now() - checked_at)::int AS age "
            "FROM checkbook_master_spent") or []}
        paid = {}
        for r in await PostgresModelAsync.select_safe(
                "SELECT master_id AS m, fy FROM master_paid_year WHERE paid > 0") or []:
            paid.setdefault(r["m"], set()).add(int(r["fy"]))
        newest = {r["m"]: int(r["fy"]) for r in await PostgresModelAsync.select_safe(
            "SELECT parent_contract_id AS m, max(substring(order_id from $1)::int) AS fy "
            "FROM checkbook_order_parent WHERE found AND parent_contract_id IS NOT NULL "
            "GROUP BY 1", [ORDER_FY_RE]) or [] if r["fy"] is not None}
    except Exception as exc:  # noqa: BLE001 - a first run, or a missing table: ask everything
        print(f"  settled masters unknown ({type(exc).__name__}): every master is asked", flush=True)
        return set()
    return settled_masters(ms_all, spent, paid, newest, datetime.date.today())


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write the results (default: dry run)")
    ap.add_argument("--sample", type=int, default=20, help="dry run: orders to look up (default 20)")
    ap.add_argument("--max-lookups", type=int, default=5000, help="cap per run (resumes next run)")
    ap.add_argument("--delay", type=float, default=2.0, help="seconds between Checkbook requests")
    # ⚠ Most candidate orders are tiny: 18,306 since FY2016 for 18 vendors, and at
    # ~6s a lookup all of them is ~30h. Orders are taken LARGEST FIRST, and the page
    # only calls a master measured once its traced orders reach 80% of Checkbook's
    # own spent-to-date, so a small-order floor costs accuracy nowhere it is shown.
    ap.add_argument("--min-paid", type=float, default=10000.0,
                    help="skip orders paid less than this in total (default $10,000)")
    ap.add_argument("--scope", choices=("all", "page"), default="all",
                    help="masters to trace: every technology master (default) or the Products page's only")
    ap.add_argument("--wait-hours", type=float, default=6.0,
                    help="how long to wait for Checkbook's API across the run (default 6h)")
    ap.add_argument("--untraced-lookups", type=int, default=UNTRACED_LOOKUPS,
                    help=f"orders looked up for masters with no order found (default {UNTRACED_LOOKUPS}; 0 = off)")
    ap.add_argument("--all-masters", action="store_true",
                    help="ask Checkbook about every master, settled ones too (default: skip settled)")
    args = ap.parse_args()
    t0 = time.time()
    # Elapsed minutes on each phase line: the 10-18 run's log could not say where 4h17m went.
    el = lambda: f"[{(time.time() - t0) / 60:.0f} min]"
    # ⚠ Line-buffered, so the shared client's retry messages reach the log as they
    # happen: unbuffered they surfaced only after a stall had ended.
    sys.stdout.reconfigure(line_buffering=True)
    # A dry run is a quick look: it never sits out an outage.
    deadline = time.time() + (args.wait_hours * 3600 if args.apply else 0)

    ms = masters_from_page()
    # ⚠ Traced: every technology master (PIN pass, Checkbook's own figures, totals). The
    # per-order lookup below stays on the Products page's masters, so its lookups stay bounded.
    ms_all = all_masters(ms, masters_from_list()) if args.scope == "all" else ms
    print(f"{len(ms_all)} master agreements traced ({len(ms)} on the Products page)", flush=True)
    vendors = {_norm(m.get("vendor_name")) for m in ms if m.get("vendor_name")}
    start_fys = [f for f in (_fy_of(m.get("start_date")) for m in ms) if f]
    since = min(start_fys) - 1 if start_fys else 2010
    orders = candidate_orders(ms, since)
    total = sum(p for _, p in orders)
    print(f"{len(ms)} master agreements, {len(vendors)} vendors; {len(orders)} candidate orders "
          f"since FY{since}, ${total / 1e6:.1f}M paid", flush=True)
    if not orders:
        raise SystemExit("zero candidate orders — the vendor match or the lake is broken")
    kept = [(k, p) for k, p in orders if p >= args.min_paid]
    print(f"{len(kept)} orders of at least ${args.min_paid:,.0f}: ${sum(p for _, p in kept) / 1e6:.1f}M "
          f"({100 * sum(p for _, p in kept) / total:.1f}% of the paid total)", flush=True)
    orders = kept

    known = {}
    if args.apply:
        for stmt in DDL:
            await PostgresModelAsync.execute(stmt)
        for r in await PostgresModelAsync.select_safe(
                "SELECT order_id, found, checked_at < now() - make_interval(days => $1) AS stale "
                "FROM checkbook_order_parent", [RECHECK_UNFOUND_DAYS]) or []:
            known[r["order_id"]] = (r["found"], r["stale"])

    if not wait_for_checkbook(deadline):
        waited = f"for {args.wait_hours:g}h" if args.apply else "(dry run: no wait)"
        raise SystemExit(f"Checkbook's API did not answer {waited} — nothing looked up")

    # ⚠ The masters FIRST: the page reconciles every master against Checkbook's own
    # spent-to-date, so without these rows a run that stops half-way (2026-09-30:
    # 1,964 of 5,267 orders, the largest ones) leaves every master unmeasured.
    mfound = 0
    refused = 0                         # lookups Checkbook answered with a failure: rows kept
    mpins = []
    settled = set() if args.all_masters else await _settled(ms_all)
    print(f"{len(settled)} settled masters skipped (ended over {SETTLED_AFTER_YEARS} years ago, nothing paid or "
          f"ordered in the last {QUIET_FYS} fiscal years, checked within {RECHECK_SETTLED_DAYS} days); "
          f"asking Checkbook about {len(ms_all) - len(settled)}", flush=True)
    for m in ms_all:
        if _norm(m.get("normalized_contract_id") or m.get("contract_id")) in settled:
            mfound += 1                 # found on an earlier run (part of the rule)
            continue
        mid = _norm(m.get("normalized_contract_id") or m.get("contract_id"))
        try:
            rec = _record(mid, deadline, args)
        except CheckbookRefused as exc:
            # ⚠ Never "not found": the master's last good row stands (owner 2026-11-15).
            refused += 1
            print(f"  ⚠ master {exc}; its stored figures are kept", flush=True)
            time.sleep(args.delay)
            continue
        mfound += 1 if rec else 0
        mpins.append((mid, (rec or {}).get("prime_contract_pin"),
                      [m.get("vendor_name"), (rec or {}).get("prime_vendor")]))
        if args.apply:
            await PostgresModelAsync.execute(
                "INSERT INTO checkbook_master_spent (master_id, found, cb_current_amount, cb_spent_to_date, "
                "vendor, purpose, checked_at) VALUES ($1,$2,$3,$4,$5,$6, now()) "
                "ON CONFLICT (master_id) DO UPDATE SET found=EXCLUDED.found, "
                "cb_current_amount=EXCLUDED.cb_current_amount, cb_spent_to_date=EXCLUDED.cb_spent_to_date, "
                "vendor=EXCLUDED.vendor, purpose=EXCLUDED.purpose, checked_at=now()",
                [mid, rec is not None, _num((rec or {}).get("prime_contract_current_amount")),
                 _num((rec or {}).get("prime_vendor_spent_to_date")), (rec or {}).get("prime_vendor"),
                 ((rec or {}).get("prime_contract_purpose") or "")[:500] or None])
        time.sleep(args.delay)

    print(f"{el()} masters asked: {len(mpins)} ({mfound} in Checkbook, settled included)", flush=True)
    by_pin, pin_fetched, pin_searched, _left = await pin_pass(mpins, args, deadline)
    print(f"{el()} PIN pass done", flush=True)

    # The per-order lookup is now the FALLBACK: only orders no PIN search resolved.
    todo = [k for k, _ in orders if k not in by_pin
            and (k not in known or (not known[k][0] and known[k][1]))]
    todo = todo[:args.max_lookups] if args.apply else todo[:args.sample]
    print(f"{len(known)} already resolved, {len(by_pin):,} by PIN; looking up {len(todo)} orders"
          f"{'' if args.apply else ' (DRY RUN sample: nothing is written)'}", flush=True)

    looked = found = 0
    hits = []

    async def ask(cid, i, n, targets=None):
        nonlocal looked, found, refused
        try:
            rec = _record(cid, deadline, args)
        except CheckbookRefused as exc:
            refused += 1                # the order's stored row, if any, stands
            print(f"  ⚠ order {exc}; nothing written for it", flush=True)
            time.sleep(args.delay)
            return
        looked += 1
        found += 1 if rec else 0
        # ⚠ NULL, never '': an order Checkbook does not know has no parent, and
        # _norm(None) is the empty string (the first backfill stored '' for them).
        parent = (rec or {}).get("parent_contract_id")
        parent = None if not parent or parent.strip() in ("-", "") else _norm(parent)
        if args.apply:
            await PostgresModelAsync.execute(
                "INSERT INTO checkbook_order_parent (order_id, parent_contract_id, found, vendor, purpose, "
                "agency, cb_spent_to_date, pin, checked_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8, now()) "
                "ON CONFLICT (order_id) DO UPDATE SET parent_contract_id=EXCLUDED.parent_contract_id, "
                "found=EXCLUDED.found, vendor=EXCLUDED.vendor, purpose=EXCLUDED.purpose, "
                "agency=EXCLUDED.agency, cb_spent_to_date=EXCLUDED.cb_spent_to_date, pin=EXCLUDED.pin, "
                "checked_at=now()",
                [cid, parent, rec is not None, (rec or {}).get("prime_vendor"),
                 ((rec or {}).get("prime_contract_purpose") or "")[:500] or None,
                 (rec or {}).get("prime_contracting_agency"),
                 _num((rec or {}).get("prime_vendor_spent_to_date")),
                 ((rec or {}).get("prime_contract_pin") or "").strip().strip("-") or None])
        elif i <= 5:
            print(f"  {cid} -> {parent} ({(rec or {}).get('prime_vendor', 'not in Checkbook')})", flush=True)
        if targets is not None and parent in targets:
            hits.append(cid)
        if i % 100 == 0:
            print(f"  {i}/{n} looked up, {found} found", flush=True)
        time.sleep(args.delay)

    for i, cid in enumerate(todo, 1):
        await ask(cid, i, len(todo))

    # ⚠⚠ UNTRACED MASTERS: the masters with Checkbook spending and no order found.
    if args.untraced_lookups > 0:
        # Reads only, so a dry run measures the stage too.
        linked = {r["m"] for r in await PostgresModelAsync.select_safe(
            "SELECT DISTINCT parent_contract_id AS m FROM checkbook_order_parent "
            "WHERE found AND parent_contract_id IS NOT NULL") or []}
        spent = {r["m"]: float(r["s"] or 0) for r in await PostgresModelAsync.select_safe(
            "SELECT master_id AS m, cb_spent_to_date AS s FROM checkbook_master_spent WHERE found") or []}
        untraced = untraced_masters(ms_all, linked, spent)
        targets = {_norm(m.get("normalized_contract_id") or m.get("contract_id")) for m in untraced}
        fys = [f for f in (_fy_of(m.get("start_date")) for m in untraced) if f]
        cands = candidate_orders(untraced, min(fys) - 1) if fys else []
        asked = set(known) | set(todo) | set(by_pin)
        utodo = [k for k, p in sorted(cands, key=lambda kp: -kp[1]) if p >= args.min_paid and k not in asked]
        utodo = utodo[:args.untraced_lookups] if args.apply else utodo[:args.sample]
        print(f"{el()} untraced: {len(untraced)} masters with Checkbook spending and no order found "
              f"(${sum(spent.get(t, 0) for t in targets) / 1e6:,.1f}M); {len(cands):,} candidate orders, "
              f"looking up the {len(utodo)} largest never asked", flush=True)
        for i, cid in enumerate(utodo, 1):
            await ask(cid, i, len(utodo), targets)
        print(f"{el()} untraced: {len(hits)} orders found under {len(targets)} untraced masters", flush=True)

    print(f"{el()} done: {looked} orders looked up ({found} in Checkbook); "
          f"{mfound} of {len(ms_all)} masters in Checkbook; {refused} lookups refused by Checkbook "
          f"(rows kept){'' if args.apply else ' — DRY RUN, nothing written'}",
          flush=True)
    # ⚠⚠ PER-MASTER TOTALS, last: from every link to a traced master (this run's and earlier).
    ids = sorted({_norm(m.get("normalized_contract_id") or m.get("contract_id")) for m in ms_all})
    links = [(r["o"], r["m"], (r.get("a") or "").strip()) for r in await PostgresModelAsync.select_safe(
        "SELECT order_id AS o, parent_contract_id AS m, agency AS a FROM checkbook_order_parent "
        "WHERE found AND parent_contract_id = ANY($1::text[])", [ids]) or []]
    totals, tstats = await asyncio.to_thread(compute_master_totals, links)
    paid_masters = sum(1 for r in totals["master_paid_total"] if float(r[1] or 0) > 0)
    print(f"totals: {len(links):,} links, {paid_masters} of {len(ids)} masters with City payments, "
          f"${sum(float(r[1] or 0) for r in totals['master_paid_total']) / 1e6:,.1f}M paid; "
          f"rows {', '.join(f'{k} {len(v):,}' for k, v in totals.items())}; "
          f"{tstats['seconds']}s, peak RSS {tstats['peak_rss_mb']} MB, lake as of {tstats['as_of']}"
          f"{'' if args.apply else ' (DRY RUN: nothing written)'}", flush=True)
    # Links and no City payment matched at all: the lake or the id form is broken.
    # ⚠ BEFORE the write: after it, every master already read "$0 paid".
    if links and paid_masters == 0:
        sys.exit(5)
    if args.apply:
        await write_master_totals(totals)
    # ⚠ A job that looked nothing up must not read as success.
    if todo and looked == 0:
        sys.exit(2)
    if mfound == 0:
        sys.exit(3)
    # ⚠ PINs searched and not one record back is a broken search, not an empty answer.
    if pin_searched and pin_fetched == 0:
        sys.exit(4)


if __name__ == "__main__":
    asyncio.run(main())
