"""Write what happened, for everyone following it (docs/FOLLOWING-PLAN.md §5.4; modules/follows).

Four detectors, each writing PUBLIC facts to `follow_event` (never who follows them):
- `titles`: every title's own news from its rollup (title_summary): an exam's application window
  announced, City job postings opening. Compared with the state it last saw (`follow_state`).
- `lists`: every list's news: a certification to an agency (list_certification, how far down the
  list it went), a list established (title_list), and 90 days before a list's expiry date.
- `contracts` (Phase 2): each FOLLOWED contract's registered amount and end date, from its
  current row (contractgrain.current_sql, never the raw amendment rows), and six months before
  it ends; and what the City has paid on it, the contract page's own figure (`contract_spend`,
  City payments only; a master agreement's from `checkbook_master_spent`).
- `solicitations` (Phase 2): every solicitation that appears, and once when it is released.
- `vendors` (§5b): each FOLLOWED vendor (supplier id): a new contract registered, an amendment's
  new registered amount, City payments rising (its non-master contracts), six months before a
  contract ends. Contracts are matched only through names that resolve to that supplier ALONE
  (vendorids.SQL's rule): a name two suppliers share gives no contract events.
- `orgs` (§5a option A): each FOLLOWED organization: its contracts as one line a week (the week
  before this run's), City Record hearings, rules and (option) procurement notices, and from its
  state: budget publications, OMB headcount, payroll years, MMR years, datasets made public, and
  the organization itself (renamed, retired). Its solicitations and job postings are the
  citywide detectors' events, scoped `org:<id>` too.
- `capital` (docs/FOLLOWING-EXPANSION-PLAN.md §4): EVERY capital project, the newest Dashboard
  period against the one before: a new phase, the forecast completion moved, the budget changed by 5%
  or more, spending risen (an option, off), new in the Dashboard; then one line per kind of change per
  council, community and school district, and one line per organization for its projects.
- `buildings` (§6): each FOLLOWED lot (a `place_building` follow), api2's HPD violations, vacate orders
  and housing court cases: a record id not seen before, dated within 60 days. The first look is a baseline.
- `permits` (§6, §6b): DOB NOW's first permits from Databook's own copy: every new building and full
  demolition (with its point, for `near`), and any job at a followed lot.
- `districts` (§6, §6a): each FOLLOWED district's last full week, one count line (HPD violations, DOB permits
  issued, NYPD complaints) from the district tabs' Parquet copies, with the tabs' own filters.
- `notices` (§7): City Record notices of the last week in followable sections, once anyone follows a City
  Record search (a `notices` follow); matched on each follower's words at delivery. Council topics need no
  detector of their own: every `council` event is scoped `council_topics` with the bill's words.
- `saved` (§3a J4): each SAVED posting (a `saved_posting` follow; followed targets only, G5), three
  days before it is listed to close, and once if it leaves the City's list before that date.
- `postings` (docs/FOLLOWING-EXPANSION-PLAN.md §3a J2): each NYC Jobs posting Databook sees for the
  first time (job_posting_seen, build_job_snapshot), one event per posting scoped to its title, or
  one rolled-up line when a title has more than 5 that day. A posting first seen long after the
  City posted it is a baseline (fl.is_posting_news), so a repaired load's backlog is never emailed.

A detector's FIRST run is a baseline: it writes what is already there with `news = false`, so the
feeds have history and nobody is emailed it. Later runs write `news = true`.

Runs in its own container, after the data it reads (the title rollups daily ~04:40 UTC; list
outcomes Mondays 05:20 UTC), never `exec` into the api:
`docker compose run --rm --no-deps -T api python build_follow_events.py --apply </dev/null`
A dry run (no --apply) rolls everything back, DDL included.
`--relabel` (once, 2026-11-25) respells stored follow labels and event sentences with the new title
casing ("Plumber'S Helper" -> "Plumber's Helper"); dry run unless --apply. A run that read no titles or no
certifications fails: a detector that looked at nothing is not a quiet week.
Guarded by test_follows.py.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from modules import contractgrain, contractkind, contractterm, councilhearings as ch, dbcreds, examschedule, follows as fl, vendorids
    from modules import districtweek as dw
except ImportError:                                  # pragma: no cover
    import contractgrain, contractkind, contractterm, councilhearings as ch, dbcreds, examschedule, follows as fl, vendorids  # noqa: E401
    import districtweek as dw
try:
    import orgname
except ImportError:                                  # pragma: no cover
    from modules import orgname
try:
    import projectfeed as pf
    import citynews as cn
except ImportError:                                  # pragma: no cover
    from modules import projectfeed as pf
    from modules import citynews as cn
try:
    from config import Config
except ImportError:
    Config = None

TITLES_SQL = "SELECT title_code, title, next_exam_open, next_exam_close, open_postings FROM title_summary"
# high_12m: the highest number certified from the same list (any agency) in the 365 days up to this certification,
# printed beside a follower's own number (owner, 2026-12-03). A fact, never a forecast: a backtest on prod that day
# found pace estimates off by a median 171 days at 4-8 months, so Databook projects nothing.
CERTS_SQL = f"""SELECT c.cert_issue_no, c.exam_key, c.title_code, c.agency_code, c.certified, c.reached,
       max(c.reached) OVER (PARTITION BY c.exam_key, c.title_code ORDER BY c.certified
                            RANGE BETWEEN INTERVAL '365 days' PRECEDING AND CURRENT ROW) AS high_12m,
       {orgname.sql('w')} AS agency_name, s.title
FROM list_certification c
LEFT JOIN wegov_orgs w ON w.id::text = c.org_id
LEFT JOIN title_summary s ON s.title_code = c.title_code
WHERE c.cert_issue_no IS NOT NULL AND c.exam_key IS NOT NULL AND c.title_code IS NOT NULL AND c.agency_code IS NOT NULL"""
# Certification events stored before high_12m existed (12-03) gain it in place, once: an event is never rewritten
# otherwise, and only this public list figure is added (no sentence, scope or news flag changes).
CERTIFIED_STORED_SQL = "SELECT dedupe, facts ? 'high_12m' AS has_high FROM follow_event WHERE event = 'certified'"
BACKFILL_HIGH_SQL = """UPDATE follow_event f SET facts = f.facts || jsonb_build_object('high_12m', v.h)
FROM unnest($1::text[], $2::float8[]) AS v(d, h)
WHERE f.event = 'certified' AND f.dedupe = v.d AND NOT (f.facts ? 'high_12m')"""
LISTS_SQL = """SELECT l.title_code, l.exam_no, l.established, l.latest_expiry, l.names, s.title
FROM title_list l LEFT JOIN title_summary s ON s.title_code = l.title_code"""


SOLICITATIONS_SQL = ('SELECT "EPIN", "Procurement Name", "Agency", "wegov-org-name", "wegov-org-id", "Procurement Method", '
                     '"Industry", "RFx Status", "Due Date" FROM solicitations WHERE coalesce("EPIN", \'\') <> \'\'')
# Postings Databook first saw in the last POSTINGS_LOOKBACK_DAYS (a missed run catches up; the dedupe
# key, one per Job ID, keeps a posting from being written twice).
POSTINGS_LOOKBACK_DAYS = 8
POSTINGS_SQL = f"""SELECT p.job_id, p.title_code, p.org_id, p.agency, p.posted, p.post_until, p.positions, p.first_seen,
       p.business_title, p.salary_from, p.salary_to, p.salary_frequency, p.full_time, p.borough,
       s.title, {orgname.sql('w')} AS agency_name
FROM job_posting_seen p
LEFT JOIN title_summary s ON s.title_code = p.title_code
LEFT JOIN wegov_orgs w ON w.id::text = p.org_id
WHERE p.title_code IS NOT NULL AND p.first_seen > current_date - {POSTINGS_LOOKBACK_DAYS}"""
# A new posting waits (up to BOROUGH_WAIT_DAYS) until its work location has been looked up, so a
# borough search hears of it with its borough (review 12-02: the borough is fixed when the event is
# written). After that it is written anyway, with no borough.
BOROUGH_WAIT_DAYS = 3
POSTINGS_WAIT_SQL = POSTINGS_SQL + (
    " AND (p.work_location IS NULL OR p.borough IS NOT NULL OR p.first_seen <= current_date - " + str(BOROUGH_WAIT_DAYS) +
    " OR EXISTS (SELECT 1 FROM work_location_borough c WHERE c.location = lower(btrim(regexp_replace(p.work_location, '\\s+', ' ', 'g')))))")
SAVED_SQL = f"""SELECT p.job_id, p.title_code, p.agency, p.post_until, p.last_seen, p.business_title, s.title,
       {orgname.sql('w')} AS agency_name
FROM job_posting_seen p
LEFT JOIN title_summary s ON s.title_code = p.title_code
LEFT JOIN wegov_orgs w ON w.id::text = p.org_id
WHERE p.job_id IN (SELECT DISTINCT target FROM follow WHERE kind = 'saved_posting' AND confirmed_at IS NOT NULL
                   AND unsubscribed_at IS NULL)"""
FOLLOWED_VENDORS_SQL = ("SELECT DISTINCT target FROM follow WHERE kind = 'vendor' AND confirmed_at IS NOT NULL "
                        "AND unsubscribed_at IS NULL")
FOLLOWED_CONTRACTS_SQL = ("SELECT DISTINCT target FROM follow WHERE kind = 'contract' AND confirmed_at IS NOT NULL "
                          "AND unsubscribed_at IS NULL")


class _Rollback(Exception):
    def __init__(self, result):
        self.result = result


async def _first_run(conn, name: str) -> bool:
    return not await conn.fetchval("SELECT 1 FROM follow_state WHERE kind = 'detector' AND target = $1", name)


async def _insert(conn, events: list, news: bool) -> int:
    n = 0
    for e in events:
        n += await conn.fetchval(fl.INSERT_EVENT_SQL, *fl.event_args(e, news)) is not None
    return n


async def titles(conn) -> dict:
    rows = await conn.fetch(TITLES_SQL)
    if not rows:
        raise _Rollback({"status": "fail", "error": "titles: read 0 rows from title_summary"})
    prev = {r["target"]: json.loads(r["state"]) if isinstance(r["state"], str) else r["state"]
            for r in await conn.fetch("SELECT target, state FROM follow_state WHERE kind = 'title'")}
    first = await _first_run(conn, "titles")
    events = []
    for r in rows:
        cur = fl.title_state(dict(r))
        events += fl.title_events(prev.get(r["title_code"]), cur, r["title_code"], r["title"] or r["title_code"])
        if prev.get(r["title_code"]) != cur:
            await conn.execute("INSERT INTO follow_state (kind, target, state) VALUES ('title', $1, $2::jsonb) "
                               "ON CONFLICT (kind, target) DO UPDATE SET state = EXCLUDED.state, updated_at = now()",
                               r["title_code"], fl.as_json(cur))
    written = await _insert(conn, events, news=not first)
    return {"titles_read": len(rows), "title_events": written, "titles_baseline": first}


async def lists(conn, today: dt.date) -> dict:
    certs = await conn.fetch(CERTS_SQL)
    if not certs:
        raise _Rollback({"status": "fail", "error": "lists: read 0 certifications from list_certification"})
    first = await _first_run(conn, "lists")
    stored = {r["dedupe"]: r["has_high"] for r in await conn.fetch(CERTIFIED_STORED_SQL)}
    events, backfill = [], []
    for r in certs:
        e = fl.certified_event(dict(r), r["title"] or r["title_code"], r["agency_name"])
        if not e:
            continue
        if e["dedupe"] not in stored:
            events.append(e)
        elif not stored[e["dedupe"]]:
            backfill.append((e["dedupe"], e["facts"]["high_12m"]))
    certified = await _insert(conn, events, news=not first)
    if backfill:
        await conn.execute(BACKFILL_HIGH_SQL, [d for d, _ in backfill], [h for _, h in backfill])
    lrows = [{**dict(r), "exam_key": examschedule.exam_key(r["exam_no"])} for r in await conn.fetch(LISTS_SQL)]
    other = [e for r in lrows for e in (fl.established_event(r), fl.expiring_event(r, today)) if e]
    # An expiry notice is never a baseline: it is about the next 90 days, whenever it is first seen.
    est = await _insert(conn, [e for e in other if e["event"] == "list_established"], news=not first)
    exp = await _insert(conn, [e for e in other if e["event"] == "list_expiring"], news=True)
    return {"certifications_read": len(certs), "lists_read": len(lrows), "certified_events": certified,
            "certified_high_backfilled": len(backfill),
            "established_events": est, "expiring_events": exp, "lists_baseline": first}


async def contracts(conn, today: dt.date) -> dict:
    """Only FOLLOWED contracts (a contract nobody follows has no news to send, and no feed).
    A contract's first look is its baseline (follow_state), so a new follower is told only
    what changes after they followed, and the six-month notice."""
    ids = [r["target"] for r in await conn.fetch(FOLLOWED_CONTRACTS_SQL)]
    if not ids:
        return {"contracts_followed": 0, "contract_events": 0}
    rows = await conn.fetch(f"SELECT contract_id, contract_title, current_amount, award_amount, end_date "
                            f"FROM ({contractgrain.current_sql('WHERE contract_id = ANY($1::text[])')}) c", ids)
    prev = {r["target"]: json.loads(r["state"]) if isinstance(r["state"], str) else r["state"]
            for r in await conn.fetch("SELECT target, state FROM follow_state WHERE kind = 'contract' "
                                      "AND target = ANY($1::text[])", ids)}
    paid = await _paid(conn, ids)
    events = []
    for r in rows:
        cid = r["contract_id"]
        p = paid.get(fl.norm_contract_key(cid)) if paid is not None else None
        if paid is not None and p is None and not contractkind.is_master(cid):
            p = (0.0, None)                    # the City payments map is warm: no row is no payment yet
        cur = fl.contract_state(dict(r), *(p or (None, None)), master=contractkind.is_master(cid))
        events += fl.contract_events(prev.get(r["contract_id"]), cur, r["contract_id"], r["contract_title"], today)
        if prev.get(r["contract_id"]) != cur:
            await conn.execute("INSERT INTO follow_state (kind, target, state) VALUES ('contract', $1, $2::jsonb) "
                               "ON CONFLICT (kind, target) DO UPDATE SET state = EXCLUDED.state, updated_at = now()",
                               r["contract_id"], fl.as_json(cur))
    return {"contracts_followed": len(ids), "contracts_read": len(rows), "contract_events": await _insert(conn, events, news=True)}


async def _paid(conn, ids: list) -> dict | None:
    """{normalised contract id: (paid, last payment date)} for the followed contracts: City
    payments from `contract_spend` (build_contract_timeline.py, spendgrain.CITY_PAYMENT applied),
    a master agreement's from Checkbook's `checkbook_master_spent` (masterfigures: its spent to
    date, never `checkbook_masters`' columns). None when `contract_spend` is missing or empty: the
    figure is then unknown, never $0."""
    keys = [fl.norm_contract_key(i) for i in ids]
    try:
        if not await conn.fetchval("SELECT EXISTS (SELECT 1 FROM contract_spend)"):
            return None
        out = {r["nkey"]: (float(r["spent_to_date"] or 0), r["last_payment"])
               for r in await conn.fetch("SELECT nkey, spent_to_date, last_payment FROM contract_spend "
                                         "WHERE nkey = ANY($1::text[])", keys)}
    except Exception:                                  # noqa: BLE001 - no table: unknown, not $0
        return None
    masters = [k for i, k in zip(ids, keys) if contractkind.is_master(i)]
    if masters:
        for k in masters:
            out.pop(k, None)                           # a master's figure is Checkbook's, never the lake's
        try:
            for r in await conn.fetch("SELECT master_id, cb_spent_to_date, checked_at FROM checkbook_master_spent "
                                      "WHERE found AND cb_spent_to_date IS NOT NULL AND master_id = ANY($1::text[])", masters):
                out[r["master_id"]] = (float(r["cb_spent_to_date"]), None)
        except Exception:                              # noqa: BLE001 - masters then read unknown
            pass
    return out


async def solicitations(conn) -> dict:
    rows = await conn.fetch(SOLICITATIONS_SQL)
    if not rows:
        raise _Rollback({"status": "fail", "error": "solicitations: read 0 rows"})
    first = await _first_run(conn, "solicitations")
    seen = {r["dedupe"] for r in await conn.fetch(
        "SELECT dedupe FROM follow_event WHERE event IN ('solicitation_new', 'solicitation_released')")}
    events = [e for r in rows for e in fl.solicitation_events(dict(r)) if e["dedupe"] not in seen]
    uniq = list({e["dedupe"]: e for e in events}.values())       # an EPIN repeats at source
    return {"solicitations_read": len(rows), "solicitation_events": await _insert(conn, uniq, news=not first),
            "solicitations_baseline": first}


async def postings(conn) -> dict:
    if not await conn.fetchval("SELECT to_regclass('public.job_posting_seen') IS NOT NULL") or \
            not await conn.fetchval("SELECT EXISTS (SELECT 1 FROM job_posting_seen)"):
        raise _Rollback({"status": "fail", "error": "postings: job_posting_seen is missing or empty"})
    stale = await conn.fetchval("SELECT current_date - max(last_seen) FROM job_posting_seen")
    if stale is not None and stale > 9:
        # The snapshot has stopped (it froze 10-22 to 12-01 unnoticed): fail, never a quiet week.
        raise _Rollback({"status": "fail", "error": f"postings: job_posting_seen last updated {stale} days ago"})
    waits = await conn.fetchval("SELECT to_regclass('public.work_location_borough') IS NOT NULL")
    rows = [dict(r) for r in await conn.fetch(POSTINGS_WAIT_SQL if waits else POSTINGS_SQL)]
    first = await _first_run(conn, "postings")
    # Only postings not written yet (review 12-02): a posting already sent as a single is never rolled
    # up and sent again; a later batch of the same title is its own line (fl.roll_up's contract).
    written = {r["dedupe"] for r in await conn.fetch("SELECT dedupe FROM follow_event WHERE dedupe = ANY($1::text[])",
                                                     [f"posting_new|{(r['job_id'] or '').strip()}" for r in rows])}
    pairs = fl.posting_events(rows, written)
    news = await _insert(conn, [e for e, n in pairs if n], news=not first)
    base = await _insert(conn, [e for e, n in pairs if not n], news=False)
    return {"postings_read": len(rows), "posting_events": news, "posting_baseline_events": base,
            "postings_baseline": first}


# Who runs each followed facility, as a supplier id (modules/follows.py, "a facility": the unique-name map, never a
# City-run operator). Read on every run, so a facility whose operator changes hears the new one.
def facility_operators_sql() -> str:
    return ("SELECT f.target AS uid, m.vendor_id FROM (SELECT DISTINCT target FROM follow WHERE kind = 'facility' "
            "AND confirmed_at IS NOT NULL AND unsubscribed_at IS NULL) f JOIN facilitydb d ON d.uid = f.target "
            f"JOIN ({vendorids.SQL}) m ON m.nm = lower(trim(d.opname)) WHERE coalesce(d.optype, '') <> 'Public'")


async def facility_operators(conn) -> dict:
    """{supplier id: [facility uids it runs]} for followed facilities. Without a facilitydb, none."""
    if not await conn.fetchval("SELECT to_regclass('public.facilitydb') IS NOT NULL"):
        return {}
    out = {}
    for r in await conn.fetch(facility_operators_sql()):
        out.setdefault(r["vendor_id"], []).append(r["uid"])
    return out


async def vendors(conn, today: dt.date) -> dict:
    """Only FOLLOWED vendors (G5), and the operators of followed facilities. A vendor's first look is its baseline
    (follow_state). An operator's events also carry `facility:<uid>` for each followed facility it runs."""
    followed = [r["target"] for r in await conn.fetch(FOLLOWED_VENDORS_SQL)]
    runs = await facility_operators(conn)
    vids = sorted(set(followed) | set(runs))
    if not vids:
        return {"vendors_followed": 0, "facility_operators": 0, "vendor_events": 0}
    names = {}
    for r in await conn.fetch(f"SELECT nm, vendor_id FROM ({vendorids.SQL}) m WHERE vendor_id = ANY($1::text[])", vids):
        names.setdefault(r["vendor_id"], []).append(r["nm"])
    shown = {r["sid"]: r["name"] for r in await conn.fetch(
        'SELECT "PASSPort Supplier-ID" AS sid, min("Vendor Name") AS name FROM vendors '
        'WHERE "PASSPort Supplier-ID" = ANY($1::text[]) GROUP BY 1', vids)}
    every = sorted({n for ns in names.values() for n in ns})
    rows = await conn.fetch(f"SELECT contract_id, contract_title, agency, current_amount, award_amount, end_date, registration_date, "
                            f"lower(trim(vendor_name)) AS nm FROM ({contractgrain.current_sql('WHERE lower(trim(vendor_name)) = ANY($1::text[])')}) c "
                            f"WHERE contract_id IS NOT NULL", every) if every else []
    paid = await _paid(conn, [r["contract_id"] for r in rows]) if rows else {}
    prev = {r["target"]: json.loads(r["state"]) if isinstance(r["state"], str) else r["state"]
            for r in await conn.fetch("SELECT target, state FROM follow_state WHERE kind = 'vendor' "
                                      "AND target = ANY($1::text[])", vids)}
    events = []
    for vid in vids:
        mine = set(names.get(vid, []))
        if not mine:
            # No name resolves to this supplier alone today: no state and no events, so its old
            # contracts are never announced as new when the name resolves again (review 12-02).
            continue
        cur = fl.vendor_state([dict(r) for r in rows if r["nm"] in mine], paid, contractkind.is_master)
        for e in fl.vendor_events(prev.get(vid), cur, vid, (shown.get(vid) or f"vendor {vid}").strip(), today):
            events.append({**e, "scope": e["scope"] + [f"facility:{u}" for u in sorted(runs.get(vid, []))]})
        if prev.get(vid) != cur:
            await conn.execute("INSERT INTO follow_state (kind, target, state) VALUES ('vendor', $1, $2::jsonb) "
                               "ON CONFLICT (kind, target) DO UPDATE SET state = EXCLUDED.state, updated_at = now()",
                               vid, fl.as_json(cur))
    return {"vendors_followed": len(followed), "facility_operators": len(runs), "vendor_contracts_read": len(rows),
            "vendors_without_a_unique_name": sum(1 for v in vids if not names.get(v)),
            "vendor_events": await _insert(conn, events, news=True)}


FOLLOWED_ORGS_SQL = ("SELECT DISTINCT target FROM follow WHERE kind = 'org' AND confirmed_at IS NOT NULL "
                     "AND unsubscribed_at IS NULL")


async def orgs(conn, today: dt.date) -> dict:
    """Only FOLLOWED organizations (G5). A first look is the baseline for the state streams; the
    contracts line covers last week, and a notice is written once (its dedupe), so neither repeats."""
    ids = [r["target"] for r in await conn.fetch(FOLLOWED_ORGS_SQL)]
    # A project's subject organizations are read like followed ones (modules/projectfeed): its news page has them.
    ids = sorted(set(ids) | set(pf.detector_targets(await _project_subjects(conn), "org")))
    if not ids:
        return {"orgs_followed": 0, "org_events": 0}
    week = fl.week_of(today) - dt.timedelta(days=7)
    end = week + dt.timedelta(days=7)
    reg = contractterm.sql_date("registration_date")
    names = {r["id"]: r for r in await conn.fetch(
        f"SELECT w.id::text AS id, {orgname.sql('w')} AS name, w.name AS slug_name, w.retired_at, "
        f"{orgname.sql('s')} AS successor FROM wegov_orgs w LEFT JOIN wegov_orgs s ON s.id = w.merged_into "
        "WHERE w.id::text = ANY($1::text[])", ids)}
    # Contracts: new = first registered in the week; amended = an amendment row registered in it.
    new_rows = await conn.fetch(contractgrain.first_registered_sql(reg), ids, week, end)
    amended = {r["agency_id"]: r["n"] for r in await conn.fetch(contractgrain.amended_count_sql(reg), ids, week, end,
                                                                 list(contractgrain.AMENDMENT_METHODS))}
    events = []
    for org in ids:
        name = (names.get(org) or {}).get("name") or f"organization {org}"
        new = [{"contract_id": r["contract_id"], "title": (r["contract_title"] or "").strip(), "vendor": r["vendor_name"],
                "value": r["value"], "master": contractkind.is_master(r["contract_id"])} for r in new_rows if r["agency_id"] == org]
        e = fl.org_week_contracts(org, name, week, new, int(amended.get(org) or 0),
                                  fl.org_slug((names.get(org) or {}).get("slug_name")))
        if e:
            events.append(e)
    # City Record notices of the last week, in followable sections.
    for r in await conn.fetch('SELECT "RequestID", "SectionName", "ShortTitle", "TypeOfNoticeDescription", "wegov-org-name", '
                              '"AgencyName", start_date_parsed, event_date_parsed, "wegov-org-id" FROM crol '
                              'WHERE "wegov-org-id" = ANY($1::text[]) AND start_date_parsed >= $2', ids, today - dt.timedelta(days=7)):
        e = fl.org_notice_event(dict(r))
        if e:
            events.append(e)
    # The slower streams, from each organization's state.
    budget = {}
    for r in await conn.fetch("SELECT org_id, stage, fiscal_year, publication_date, sum(ps)::float8 AS ps, "
                              "sum(otps)::float8 AS otps FROM budget_stage_agency WHERE org_id = ANY($1::text[]) "
                              "GROUP BY 1, 2, 3, 4", ids):
        budget.setdefault(r["org_id"], []).append({"key": f"{r['stage']}|{r['fiscal_year']}|{r['publication_date']}",
                                                   "stage": r["stage"], "fy": r["fiscal_year"], "published": r["publication_date"],
                                                   "ps": r["ps"], "otps": r["otps"], "total": (r["ps"] or 0) + (r["otps"] or 0)})
    head = {r["org"]: r["d"] for r in await conn.fetch(
        'SELECT "wegov-org-id" AS org, max("Publication Date") AS d FROM fteheadcount WHERE "wegov-org-id" = ANY($1::text[]) '
        'GROUP BY 1', ids)}
    pay = {r["org_id"]: {"fy": r["fiscal_year"], "people": r["people"]} for r in await conn.fetch(
        "SELECT DISTINCT ON (org_id) org_id, fiscal_year, people FROM org_workforce_fy WHERE org_id = ANY($1::text[]) "
        "ORDER BY org_id, fiscal_year DESC", ids)}
    mmr = {r["org"]: r["fy"] for r in await conn.fetch(
        'SELECT "wegov-org-id" AS org, max("Fiscal Year") AS fy FROM mmrindicators WHERE "wegov-org-id" = ANY($1::text[]) '
        'GROUP BY 1', ids)}
    data = {}
    for r in await conn.fetch('SELECT "wegov-org-id" AS org, "UID" AS uid, "Name" AS name FROM locallaw251 '
                              'WHERE "wegov-org-id" = ANY($1::text[])', ids):
        data.setdefault(r["org"], []).append({"uid": r["uid"], "name": (r["name"] or r["uid"]).strip()})
    prev = {r["target"]: json.loads(r["state"]) if isinstance(r["state"], str) else r["state"]
            for r in await conn.fetch("SELECT target, state FROM follow_state WHERE kind = 'org' AND target = ANY($1::text[])", ids)}
    for org in ids:
        n = names.get(org) or {}
        cur = {"budget": sorted(budget.get(org, []), key=lambda b: b["key"]), "headcount": fl._iso(head.get(org)),
               "payroll": pay.get(org), "mmr": mmr.get(org), "datasets": sorted(d["uid"] for d in data.get(org, [])),
               "self": {"name": n.get("name"), "retired": fl._iso(n.get("retired_at")), "successor": n.get("successor")}}
        events += fl.org_state_events(prev.get(org), {**cur, "dataset_rows": data.get(org, [])}, org,
                                      n.get("name") or f"organization {org}", today, fl.org_slug(n.get("slug_name")))
        if prev.get(org) != cur:
            await conn.execute("INSERT INTO follow_state (kind, target, state) VALUES ('org', $1, $2::jsonb) "
                               "ON CONFLICT (kind, target) DO UPDATE SET state = EXCLUDED.state, updated_at = now()",
                               org, fl.as_json(cur))
    return {"orgs_followed": len(ids), "org_events": await _insert(conn, events, news=True)}


async def saved(conn, today: dt.date) -> dict:
    """Only saved postings (G5). Notices are about what is ahead, so never a baseline."""
    rows = [dict(r) for r in await conn.fetch(SAVED_SQL)]
    if not rows:
        return {"saved_postings": 0, "saved_events": 0}
    newest = await conn.fetchval("SELECT max(last_seen) FROM job_posting_seen")
    events = [e for r in rows for e in fl.closing_events(r, today, newest)]
    return {"saved_postings": len(rows), "saved_events": await _insert(conn, events, news=True)}


# The two newest Dashboard periods with each project's phase, forecast, budget and spend (§4), the
# spine's name and agency, its point (capital_project_geometry's centroid) and its districts.
CAPITAL_PERIODS_SQL = ("SELECT DISTINCT period FROM capital_project_history WHERE source = 'dashboard' "
                       "ORDER BY period DESC LIMIT 2")
CAPITAL_ROWS_SQL = """SELECT h.agency_key, h.fms_id, h.phase, h.forecast_completion, h.budget_usd::float8 AS budget_usd,
       h.spend_usd::float8 AS spend_usd
FROM capital_project_history h WHERE h.source = 'dashboard' AND h.period = $1"""
CAPITAL_EVER_SQL = ("SELECT DISTINCT agency_key, fms_id FROM capital_project_history WHERE source = 'dashboard' "
                    "AND period < $1")
CAPITAL_SPINE_SQL = f"""SELECT p.agency_key, p.fms_id, p.description, {orgname.sql('w', 'p.agency_name')} AS agency,
       p.wegov_org_id AS org_id, w.name AS org_slug_name, g.centroid_lat AS lat, g.centroid_lng AS lng
FROM capital_projects p
LEFT JOIN wegov_orgs w ON w.id::text = p.wegov_org_id
LEFT JOIN capital_project_geometry g ON g.agency_key = p.agency_key AND g.fms_id = p.fms_id"""
CAPITAL_DISTRICTS_SQL = "SELECT agency_key, fms_id, dist_type, dist FROM capital_project_districts WHERE dist_type = ANY($1::text[])"


async def capital(conn) -> dict:
    """EVERY project (G5: 17,024, cheap), one period at a time: the newest Dashboard period against
    the one before it. Stateless: the dedupe key (project + period + change) makes a rerun write
    nothing, and a new period's changes are written the first time it is seen. The FIRST run is the
    baseline (the newest period's changes are history, never emailed). A project new in the newest
    period (in no earlier one) is `capital_new`. Districts and organizations get roll-ups."""
    periods = [r["period"] for r in await conn.fetch(CAPITAL_PERIODS_SQL)]
    if len(periods) < 2:
        raise _Rollback({"status": "fail", "error": f"capital: {len(periods)} Dashboard period(s) in capital_project_history"})
    cur_p, prev_p = periods
    cur = {(r["agency_key"], r["fms_id"]): dict(r) for r in await conn.fetch(CAPITAL_ROWS_SQL, cur_p)}
    prev = {(r["agency_key"], r["fms_id"]): dict(r) for r in await conn.fetch(CAPITAL_ROWS_SQL, prev_p)}
    if not cur:
        raise _Rollback({"status": "fail", "error": f"capital: read 0 rows for period {cur_p}"})
    ever = {(r["agency_key"], r["fms_id"]) for r in await conn.fetch(CAPITAL_EVER_SQL, cur_p)}
    spine = {(r["agency_key"], r["fms_id"]): dict(r) for r in await conn.fetch(CAPITAL_SPINE_SQL)}
    dists: dict = {}
    for r in await conn.fetch(CAPITAL_DISTRICTS_SQL, list(fl.CAPITAL_DISTRICTS)):
        dists.setdefault((r["agency_key"], r["fms_id"]), []).append(f"{r['dist_type']}:{int(r['dist']) if str(r['dist']).isdigit() else r['dist']}")
    first = await _first_run(conn, "capital")
    projects, orgs = [], {}
    for k, row in cur.items():
        if k in prev:
            before = prev[k]
        elif k in ever:
            continue                     # back after a gap: not new, and nothing to compare with
        else:
            before = None                # new in the Dashboard
        sp = spine.get(k) or {}
        projects.append({"agency_key": k[0], "fms_id": k[1], "name": (sp.get("description") or k[1]).strip(),
                         "agency": sp.get("agency"), "lat": sp.get("lat"), "lng": sp.get("lng"),
                         "districts": sorted(set(dists.get(k, []))), "prev": before, "cur": row})
        if sp.get("org_id"):
            orgs[f"{k[0]}|{k[1]}"] = (sp["org_id"], sp.get("agency") or sp["org_id"], fl.org_slug(sp.get("org_slug_name")))
    events = fl.capital_events(projects, cur_p)
    events += fl.capital_rollups(events, cur_p, orgs)
    written = await _insert(conn, events, news=not first)
    return {"capital_period": cur_p, "capital_compared_with": prev_p, "capital_projects_read": len(cur),
            "capital_events": written, "capital_baseline": first}


# ── a building, and permits near a place (docs/FOLLOWING-EXPANSION-PLAN.md §6, §6b) ──
NYCDB_API_URL = os.getenv("NYCDB_API_URL", "http://nycdb-api:8000").rstrip("/")
API2_ROWS = 5000                       # every record a lot has in one table (the most HPD violations seen on one lot: thousands)
API2_CONCURRENCY = 4
FOLLOWED_BUILDINGS_SQL = ("SELECT target, min(label) AS label, max(params->>'bin') AS bin FROM follow "
                          "WHERE kind = 'place_building' AND confirmed_at IS NOT NULL AND unsubscribed_at IS NULL GROUP BY target")


async def _api2_tables(bbl: str, session=None) -> dict:
    """{table: rows, or None when api2 did not answer for it} for one lot."""
    import aiohttp
    out = {}
    own = session is None
    session = session or aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30, connect=5))
    try:
        for table, *_rest in fl.BUILDING_TABLES:
            try:
                async with session.get(f"{NYCDB_API_URL}/building/{bbl}", params={"table": table, "limit": str(API2_ROWS)}) as r:
                    data = await r.json() if r.status == 200 else None
                out[table] = data.get(table) if isinstance(data, dict) and isinstance(data.get(table), list) else None
            except Exception:                                  # noqa: BLE001 - a table not read keeps its state
                out[table] = None
    finally:
        if own:
            await session.close()
    return out


async def buildings(conn, today: dt.date, fetch=None) -> dict:
    """Each FOLLOWED lot (G5): api2's HPD violations, vacate orders and housing court cases. A lot's
    first look is its baseline (follow_state: every record id seen). A run in which api2 answered for
    none of the lots fails: that is not a quiet day."""
    lots = [dict(r) for r in await conn.fetch(FOLLOWED_BUILDINGS_SQL)]
    if not lots:
        return {"buildings_followed": 0, "building_events": 0}
    fetch = fetch or _api2_tables
    sem = asyncio.Semaphore(API2_CONCURRENCY)

    async def one(b):
        async with sem:
            return b, await fetch(b["target"])

    got = await asyncio.gather(*(one(b) for b in lots))
    prev = {r["target"]: json.loads(r["state"]) if isinstance(r["state"], str) else r["state"]
            for r in await conn.fetch("SELECT target, state FROM follow_state WHERE kind = 'building' "
                                      "AND target = ANY($1::text[])", [b["target"] for b in lots])}
    events, read, records = [], 0, 0
    for b, tables in got:
        if all(v is None for v in tables.values()):
            continue
        read += 1
        records += sum(len(v) for v in tables.values() if v)
        evs, state = fl.building_events(prev.get(b["target"]), {k: v for k, v in tables.items() if v is not None},
                                        b["target"], b["label"], b["bin"], today)
        events += evs
        if prev.get(b["target"]) != state:
            await conn.execute("INSERT INTO follow_state (kind, target, state) VALUES ('building', $1, $2::jsonb) "
                               "ON CONFLICT (kind, target) DO UPDATE SET state = EXCLUDED.state, updated_at = now()",
                               b["target"], fl.as_json(state))
    if not read:
        raise _Rollback({"status": "fail", "error": f"buildings: api2 answered for none of {len(lots)} followed lots"})
    return {"buildings_followed": len(lots), "buildings_read": read, "building_records_read": records,
            "building_events": await _insert(conn, events, news=True)}


def _read_permits(followed: list) -> tuple[list, str]:
    """(jobs, the copy's newest first permit): every new building and full demolition first permitted
    in the PERMIT_NEWS_DAYS up to the copy's newest first permit, and any job at a followed lot.
    Blocking DuckDB: run in a thread."""
    import duckdb
    try:
        from modules import buildingcopies, dobpermits
    except ImportError:                                  # pragma: no cover
        import buildingcopies, dobpermits  # noqa: E401
    path = buildingcopies.copy_file("dobjobs")
    if not os.path.exists(path):
        raise RuntimeError(f"the DOB job filings copy is missing ({path})")
    con = duckdb.connect()
    try:
        con.execute("SET memory_limit='2GB'; SET threads=2;")
        _since, to = dobpermits.window(con, path)
        since = (dt.date.fromisoformat(to) - dt.timedelta(days=fl.PERMIT_NEWS_DAYS)).isoformat()
        cur = con.execute(
            f"SELECT job, kind, job_type, first_day, house_no, street_name, bbl, bin, latitude, longitude, net "
            f"FROM ({dobpermits.jobs_sql()}) WHERE kind IN ('nb', 'dm') OR bbl IN (SELECT unnest(string_split(?, chr(10))))",
            [path, since, to, "\n".join(followed)])
        names = [d[0] for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()], to
    finally:
        con.close()


async def permits(conn, read=None) -> dict:
    """DOB NOW's first permits (Databook's own copy, refreshed monthly): every new building and full
    demolition (quiet enough for `near`, §6b), and any job at a FOLLOWED lot (an alteration reaches only
    that lot's followers). Each job once (dedupe on the job). The first run is the baseline. A copy
    with no permit in the window fails."""
    followed = [r["target"] for r in await conn.fetch(FOLLOWED_BUILDINGS_SQL)]
    rows, newest = await asyncio.to_thread(read or _read_permits, followed)
    if not rows:
        raise _Rollback({"status": "fail", "error": f"permits: no first permit in the {fl.PERMIT_NEWS_DAYS} days to {newest}"})
    first = await _first_run(conn, "permits")
    events = [e for e in (fl.permit_event(r) for r in rows) if e]
    return {"permits_newest": newest, "permits_read": len(rows), "permit_events": await _insert(conn, events, news=not first),
            "permits_baseline": first}


# ── schools (§6c; Phase 5): SCA work and cafeteria inspections at each FOLLOWED school's building ──────────
# Every register school at a followed school's building is read, so a campus's event names them all and reaches
# a follower of any of them.
FOLLOWED_SCHOOLS_SQL = (
    "SELECT r.dbn, r.location_code AS code, r.name, r.bldg, r.bbl, r.lat, r.lng FROM school_register r "
    "WHERE r.bldg IN (SELECT s.bldg FROM school_register s JOIN follow f ON f.target = s.dbn "
    "WHERE f.kind = 'school' AND f.confirmed_at IS NOT NULL AND f.unsubscribed_at IS NULL AND s.bldg IS NOT NULL) "
    "OR r.dbn IN (SELECT target FROM follow WHERE kind = 'school' AND confirmed_at IS NOT NULL AND unsubscribed_at IS NULL)")
SCA_ROWS_SQL = (
    'SELECT "Project Building Identifier" AS bldg, "Project Description" AS description, "DSF Number(s)" AS dsf, '
    '"Project Phase Name" AS phase, "Project Status Name" AS status, "Project Phase Planned End Date" AS planned_end, '
    '"Project Budget Amount" AS budget FROM scacapitalprojectschedules WHERE "Project Building Identifier" = ANY($1::text[])')
CAFETERIA_ROWS_SQL = (
    # the loader's column type is not pinned: compare as text, without a trailing ".0" (20k rows: no index needed)
    'SELECT split_part("BBL"::text, \'.\', 1) AS bbl, "InspectionDate"::text AS date, "Level" AS level, "Code" AS code, '
    '"ViolationDescription" AS description FROM dohmhinspections WHERE split_part("BBL"::text, \'.\', 1) = ANY($1::text[])')


async def _state_of(conn, kind: str, targets: list) -> dict:
    return {r["target"]: json.loads(r["state"]) if isinstance(r["state"], str) else r["state"]
            for r in await conn.fetch("SELECT target, state FROM follow_state WHERE kind = $1 AND target = ANY($2::text[])",
                                      kind, targets)}


async def _put_state(conn, kind: str, target: str, state: dict) -> None:
    await conn.execute("INSERT INTO follow_state (kind, target, state) VALUES ($1, $2, $3::jsonb) "
                       "ON CONFLICT (kind, target) DO UPDATE SET state = EXCLUDED.state, updated_at = now()",
                       kind, target, fl.as_json(state))


async def schools(conn, today: dt.date) -> dict:
    """Each followed school's building: SCA phases (a diff against the last look, follow_state 'sca_building')
    and cafeteria inspections (follow_state 'cafeteria', by lot). A building's first look is its baseline. SCA's
    table unreadable fails the run; the cafeteria table unreadable is reported and skipped (its own savepoint),
    so SCA news is not held back by it."""
    rows = [dict(r) for r in await conn.fetch(FOLLOWED_SCHOOLS_SQL)]
    if not rows:
        return {"schools_followed": 0, "school_events": 0}
    by_bldg, by_lot = {}, {}
    for r in rows:
        if r["bldg"]:
            by_bldg.setdefault(r["bldg"], []).append(r)
        if r["bbl"]:
            by_lot.setdefault(str(r["bbl"]), []).append(r)
    for d in (by_bldg, by_lot):
        for v in d.values():
            v.sort(key=lambda s: s["dbn"])
    events = []
    sca = [dict(r) for r in await conn.fetch(SCA_ROWS_SQL, list(by_bldg))] if by_bldg else []
    prev = await _state_of(conn, "sca_building", list(by_bldg))
    for b, schools_here in by_bldg.items():
        evs, state = fl.sca_events(prev.get(b), [r for r in sca if r["bldg"] == b], b, schools_here)
        events += evs
        if prev.get(b) != state:
            await _put_state(conn, "sca_building", b, state)
    caf, caf_read = [], True
    if by_lot:
        try:
            async with conn.transaction():
                caf = [dict(r) for r in await conn.fetch(CAFETERIA_ROWS_SQL, list(by_lot))]
        except Exception as e:                           # the table absent or renamed: say so, keep SCA's news
            caf_read = False
            print(f"[follows] schools: cafeteria inspections unreadable: {type(e).__name__}: {e}", flush=True)
    if caf_read:
        prevc = await _state_of(conn, "cafeteria", list(by_lot))
        for lot, schools_here in by_lot.items():
            evs, state = fl.cafeteria_events(prevc.get(lot), [r for r in caf if str(r["bbl"]) == lot], lot, schools_here, today)
            events += evs
            if prevc.get(lot) != state:
                await _put_state(conn, "cafeteria", lot, state)
    return {"schools_followed": len({r["dbn"] for r in rows}), "school_buildings": len(by_bldg),
            "sca_phases_read": len(sca), "cafeteria_rows_read": len(caf) if caf_read else None,
            "school_events": await _insert(conn, events, news=True)}


# ── facilities (§6d; Phase 5): each followed facility's own FacDB record ────────────────────────────────────
FOLLOWED_FACILITIES_SQL = ("SELECT target, min(label) AS label FROM follow WHERE kind = 'facility' "
                           "AND confirmed_at IS NOT NULL AND unsubscribed_at IS NULL GROUP BY target")
FACILITY_ROWS_SQL = "SELECT uid, facname, factype, opname, overagency, capacity FROM facilitydb WHERE uid = ANY($1::text[])"


async def facilities(conn, today: dt.date) -> dict:
    """Each followed facility's FacDB row against the last look (follow_state 'facility'). Its building and the
    capital work at it come through the building and capital detectors' events. An EMPTY facilitydb (a failed
    reload) fails the run: it would read as every facility "no longer listed"."""
    fol = [dict(r) for r in await conn.fetch(FOLLOWED_FACILITIES_SQL)]
    if not fol:
        return {"facilities_followed": 0, "facility_events": 0}
    if not await conn.fetchval("SELECT EXISTS (SELECT 1 FROM facilitydb)"):
        raise _Rollback({"status": "fail", "error": "facilities: facilitydb is empty"})
    uids = [f["target"] for f in fol]
    rows = {r["uid"]: dict(r) for r in await conn.fetch(FACILITY_ROWS_SQL, uids)}
    prev = await _state_of(conn, "facility", uids)
    events = []
    for f in fol:
        evs, state = fl.facility_events(prev.get(f["target"]), rows.get(f["target"]), f["target"], f["label"], today)
        events += evs
        if prev.get(f["target"]) != state:
            await _put_state(conn, "facility", f["target"], state)
    return {"facilities_followed": len(fol), "facilities_listed": len(rows),
            "facility_events": await _insert(conn, events, news=True)}


# ── council (§7; Phase 6): bills acted on lately, for council_bill and council_committee follows ──────────────
COUNCIL_ROWS_SQL = (
    "SELECT file, name, title, committee, local_law, sponsors, history FROM council_bills b WHERE jsonb_typeof(history) = 'array' "
    "AND EXISTS (SELECT 1 FROM jsonb_array_elements(b.history) h WHERE h->>'Date' ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}' "
    "AND left(h->>'Date', 10) >= $1)")


async def council(conn, today: dt.date) -> dict:
    """Every bill with a history action in the last COUNCIL_NEWS_DAYS (detect "all": the actions are few and
    public, and an event waits for whoever follows the bill or its committee). An EMPTY council_bills (a failed
    reload) fails the run; a mirror that stopped moving is the legislation copy's own staleness check."""
    if not await conn.fetchval("SELECT EXISTS (SELECT 1 FROM council_bills)"):
        raise _Rollback({"status": "fail", "error": "council: council_bills is empty"})
    since = (today - dt.timedelta(days=fl.COUNCIL_NEWS_DAYS)).isoformat()
    names, by_committee = await council_members(conn)
    events = []
    for r in await conn.fetch(COUNCIL_ROWS_SQL, since):
        bill = dict(r)
        if isinstance(bill["history"], str):
            bill["history"] = json.loads(bill["history"])
        events += fl.council_events(bill, today, names)
    out = {"council_actions": len(events), "council_members": len(names), "council_events": await _insert(conn, events, news=True)}
    return out | await council_hearings(conn, by_committee=by_committee)


# The `council_member` follow (§7): sitting members, by Legistar name (a bill's sponsors) and by committee (a hearing).
# Loaded with the bills (refresh_council_legislation.py, `people/`); before its first load there is none, and member
# follows hear nothing rather than the run failing.
COUNCIL_MEMBERS_SQL = "SELECT slug, name, committees FROM council_members WHERE current"


async def council_members(conn) -> tuple[dict, dict]:
    if not await conn.fetchval("SELECT to_regclass('public.council_members') IS NOT NULL"):
        return {}, {}
    names, by_committee = {}, {}
    for r in await conn.fetch(COUNCIL_MEMBERS_SQL):
        names[fl.member_key(r["name"])] = r["slug"]
        for c in r["committees"] or []:
            by_committee.setdefault(c, []).append(r["slug"])
    return names, by_committee


# The stored calendar (modules/councilhearings, loaded with the bills): hearings in the next UPCOMING_DAYS,
# each against its last look (follow_state 'council_hearing', keyed by event id).
HEARING_ROWS_SQL = ("SELECT event_id, body_name, starts_at, location, status, legistar_url, matters, last_modified "
                    "FROM council_hearings WHERE starts_at >= $1 AND starts_at <= $2")


async def council_hearings(conn, now: dt.datetime | None = None, by_committee: dict | None = None) -> dict:
    """A hearing scheduled, moved or deferred. The FIRST run is a baseline (its hearings are listed, not news):
    a hearing scheduled weeks ago is not news on the day this starts. An EMPTY table fails the run."""
    if not await conn.fetchval("SELECT EXISTS (SELECT 1 FROM council_hearings)"):
        raise _Rollback({"status": "fail", "error": "council: council_hearings is empty"})
    now = now or dt.datetime.now(ch.NY)
    first = await _first_run(conn, "council_hearings")
    rows = []
    for r in await conn.fetch(HEARING_ROWS_SQL, now, now + dt.timedelta(days=ch.UPCOMING_DAYS)):
        r = dict(r)
        if isinstance(r["matters"], str):
            r["matters"] = json.loads(r["matters"])
        rows.append(r)
    ids = [str(r["event_id"]) for r in rows]
    prev = await _state_of(conn, "council_hearing", ids)
    events = []
    for r in rows:
        k = str(r["event_id"])
        events += [fl.hearing_with_members(e, by_committee or {}) for e in ch.hearing_events(prev.get(k), r, now)]
        st = ch.hearing_state(r)
        if prev.get(k) != st:
            await _put_state(conn, "council_hearing", k, st)
    await conn.execute("INSERT INTO follow_state (kind, target, state) VALUES ('detector', 'council_hearings', $1::jsonb) "
                       "ON CONFLICT (kind, target) DO UPDATE SET state = EXCLUDED.state, updated_at = now()",
                       fl.as_json({"ran": now.date().isoformat()}))
    return {"hearings_upcoming": len(rows), "hearing_events": await _insert(conn, events, news=not first)}


# ── districts (§6, §6a; Phase 6): each followed district's last full week, counted from the district copies ─────
FOLLOWED_DISTRICTS_SQL = ("SELECT DISTINCT target FROM follow WHERE kind = 'place_district' AND confirmed_at IS NOT NULL "
                          "AND unsubscribed_at IS NULL")


async def districts(conn, today: dt.date, count=None, quarter=None) -> dict:
    """One count line per FOLLOWED district (G5) for the last full week (fl.count_week): its HPD violations
    (class C apart), DOB permits issued and NYPD complaints, each from the stream's copy where the type maps.
    Written once per district and week (its dedupe), so a daily run repeats nothing."""
    targets = [r["target"] for r in await conn.fetch(FOLLOWED_DISTRICTS_SQL)]
    if not targets:
        return {"districts_followed": 0, "district_count_events": 0}
    week = fl.count_week(today)
    counts, unread = (count or dw.count_copies)(targets, week)
    events = [e for e in (fl.district_counts_event(t, week, counts.get(t) or []) for t in targets) if e]
    # A quarterly stream (NYPD's complaints) is its own line when a new quarter lands: the weekly line leaves out the
    # weeks it has not published. Written once per district, stream and quarter (its dedupe), so each run repeats nothing.
    quarters, q_unread = (quarter or dw.count_quarters)(targets)
    for stream, (q, by) in quarters.items():
        events += [fl.district_quarter_event(t, stream, q, n, sub_n) for t, (n, sub_n) in by.items()]
    return {"districts_followed": len(targets), "district_week": week.isoformat(), "district_copies_unread": unread,
            "district_quarters": {k: q.isoformat() for k, (q, _) in quarters.items()}, "district_quarters_unread": q_unread,
            "district_count_events": await _insert(conn, events, news=True)}


# ── near a place, as counts (§6b): busy streams within each `near` follow's radius, one line a week ──────────
FOLLOWED_NEAR_SQL = ("SELECT target, params, options FROM follow WHERE kind = 'near' AND confirmed_at IS NOT NULL "
                     "AND unsubscribed_at IS NULL")


async def near_counts(conn, today: dt.date, count=None) -> dict:
    """One count line per `near` follow that asked for it (option near_counts), for the last full week: HPD violations
    (class C apart), DOB permits issued and requests to 311 within its radius, from the district copies' points.
    Scoped to the place, never the point (the point is private: it is read here and never written or printed).
    Written once per place, radius and week (its dedupe)."""
    places = {}
    for r in await conn.fetch(FOLLOWED_NEAR_SQL):
        params = r["params"] if isinstance(r["params"], dict) else json.loads(r["params"] or "{}")
        options = r["options"] if isinstance(r["options"], dict) else json.loads(r["options"] or "{}")
        if params.get("lat") is None or params.get("lng") is None or not fl.opted("near", options, "near_counts"):
            continue
        radius = str(params.get("radius") or fl.DEFAULT_RADIUS)
        places[(r["target"], radius)] = (float(params["lat"]), float(params["lng"]), radius)
    if not places:
        return {"near_followed": 0, "near_count_events": 0}
    week = fl.count_week(today)
    counts, unread = (count or dw.count_near)(places, week)
    events = [e for e in (fl.near_counts_event(place, radius, week, counts.get((place, radius)) or [])
                          for place, radius in places) if e]
    return {"near_followed": len(places), "near_week": week.isoformat(), "near_copies_unread": unread,
            "near_count_events": await _insert(conn, events, news=True)}


# ── notices (§7; Phase 6): City Record notices of the last week, for `notices` follows (words) ───────────────
FOLLOWED_NOTICES_SQL = ("SELECT 1 FROM follow WHERE kind = 'notices' AND confirmed_at IS NOT NULL "
                        "AND unsubscribed_at IS NULL LIMIT 1")
NOTICE_ROWS_SQL = ('SELECT "RequestID", "SectionName", "ShortTitle", "TypeOfNoticeDescription", "wegov-org-name", "AgencyName", '
                   'start_date_parsed, event_date_parsed, "wegov-org-id" FROM crol '
                   'WHERE "SectionName" = ANY($1::text[]) AND start_date_parsed >= $2')


async def notices(conn, today: dt.date) -> dict:
    """Every notice of the last week in a followable section (fl.CROL_SECTIONS; never court notices or changes in
    personnel), once anyone follows a City Record search (G5: nothing is written for nobody). Each is one event
    (`org_notice|{RequestID}`, the org detector's own dedupe and scopes), matched at delivery against each follower's
    words. The FIRST run is a baseline: last week's notices are not news on the day the first search is saved."""
    if not await conn.fetchval(FOLLOWED_NOTICES_SQL) and not any(
            s["kind"] == "notices" for subs, _ in (await _project_subjects(conn)).values() for s in subs):
        return {"notices_followed": 0, "notice_events": 0}
    first = await _first_run(conn, "notices")
    rows = await conn.fetch(NOTICE_ROWS_SQL, list(fl.CROL_SECTIONS), today - dt.timedelta(days=7))
    events = [e for e in (fl.org_notice_event(dict(r)) for r in rows) if e]
    await conn.execute("INSERT INTO follow_state (kind, target, state) VALUES ('detector', 'notices', $1::jsonb) "
                       "ON CONFLICT (kind, target) DO UPDATE SET state = EXCLUDED.state, updated_at = now()",
                       fl.as_json({"ran": today.isoformat()}))
    return {"notices_read": len(rows), "notice_events": await _insert(conn, events, news=not first),
            "notices_baseline": first}


# ── projects (docs/TASKS-PLAN.md §4; docs/PROJECT-NEWS-PLAN.md): every public site's decisions, questions and pages ──
PUBLIC_PROJECTS_SQL = ("SELECT l.project, v.manifest, v.fragments FROM project_site_live l "
                       "JOIN project_site_version v ON v.id = l.version_id "
                       "WHERE coalesce(v.manifest -> 'project' ->> 'read', 'public') = 'public'")


async def org_news(conn) -> dict:
    """Each City newsroom item (modules/citynews, build_city_news.py) first seen and published in the last
    DIGEST_DAYS, as an `org_news` event for the organization that published it: an org follow hears it under its
    "press releases and news" option. Every newsroom's items, followed or not (a handful a day): a new follower's
    Feed starts with them. Nothing before the newsroom job's first run."""
    if not await conn.fetchval(cn.EXISTS_SQL):
        return {"org_news_events": 0}
    rows = [dict(r) for r in await conn.fetch(cn.FRESH_SQL, cn.DIGEST_DAYS)]
    return {"org_news_read": len(rows), "org_news_events": await _insert(conn, cn.org_events(rows, cn.load_sources()), news=True)}


async def _project_subjects(conn) -> dict:
    """{project: (subjects, public)} for every live site that names subjects (projectfeed.live_subjects)."""
    return pf.live_subjects(await conn.fetch(pf.LIVE_PROJECTS_SQL))


async def projects(conn, today: dt.date) -> dict:
    """New public decisions and questions, and new or revised public pages, on every PUBLIC project's LIVE site,
    against the last look (follow_state 'project'). Every public site, followed or not, since its news page lists
    them (docs/PROJECT-NEWS-PLAN.md; it had been followed sites only). Posts are not here: the app writes a post's
    event when it is published. A private project is not looked at at all, so going public later is a baseline."""
    live = {}
    for r in await conn.fetch(PUBLIC_PROJECTS_SQL):
        m, frag = r["manifest"], r["fragments"]
        live[r["project"]] = (json.loads(m) if isinstance(m, str) else m, json.loads(frag) if isinstance(frag, str) else (frag or {}))
    if not live:
        return {"projects_live": 0, "project_events": 0}
    prev = await _state_of(conn, "project", sorted(live))
    events = []
    for p, (m, frag) in sorted(live.items()):
        if fl.project_private(m):
            continue                    # belt and braces: the read above takes public ones only
        evs, state = fl.project_site_events(prev.get(p), m, p, today, frag)
        events += evs
        if prev.get(p) != state:
            await _put_state(conn, "project", p, state)
    return {"projects_live": len(live), "project_events": await _insert(conn, events, news=True)}


def _baseline_in(state):
    """A stored baseline (ISO text in follow_state) as a datetime, for comparing with created_at."""
    b = (state or {}).get("baseline")
    return {"baseline": dt.datetime.fromisoformat(b)} if isinstance(b, str) and b else None


async def project_feed(conn, today: dt.date) -> dict:
    """The digest's half of a project's news (modules/projectfeed): each PUBLIC project's subjects tag the data events of
    the last TAG_DAYS that they hear with `project:<slug>`, and a tag a subject no longer hears comes off, so a
    project follower's email carries them (fl.wants: option project_data). Runs LAST, after every detector has written
    today's events. A private project is never tagged (its news page reads at request time, behind its gate).
    Then each PUBLIC project's City newsroom links (modules/citynews) write one `city_news` event per item they
    publish that was first seen in the last DIGEST_DAYS (dedupe per project and item)."""
    by = await _project_subjects(conn)
    tagged = untagged = 0
    state = await _state_of(conn, pf.STATE_KIND, sorted(by)) if by else {}
    now = await conn.fetchval("SELECT now()")
    for p, (subs, public) in sorted(by.items()):
        tag = f"project:{p}"
        if not public:
            if (state.get(p) or {}).get("baseline"):
                await _put_state(conn, pf.STATE_KIND, p, {"baseline": None})   # going public again starts over
            # A project that went private: every data tag of its comes off (its own site events stay as they were).
            ids = [r["id"] for r in await conn.fetch(pf.TAGGED_SQL, tag, 36500, list(pf.OWN_EVENTS))]
            if ids:
                await conn.execute(pf.UNTAG_SQL, tag, ids, list(pf.OWN_EVENTS))
                untagged += len(ids)
            continue
        rows = await conn.fetch(pf.NEWS_SQL, pf.read_keys(p, subs), pf.wildcard_events(subs), pf.TAG_DAYS)
        have = {r["id"] for r in await conn.fetch(pf.TAGGED_SQL, tag, pf.TAG_DAYS, list(pf.OWN_EVENTS))}
        since, first = pf.baseline_of(_baseline_in(state.get(p)), now)
        if first:
            # First pass: record the baseline and tag nothing older, so no follower is mailed the project's history.
            await _put_state(conn, pf.STATE_KIND, p, {"baseline": since.isoformat()})
        add, drop = pf.tag_changes(p, subs, [dict(r) for r in rows], have, since)
        if add:
            await conn.execute(pf.TAG_SQL, tag, add)
        if drop:
            await conn.execute(pf.UNTAG_SQL, tag, drop, list(pf.OWN_EVENTS))
        tagged, untagged = tagged + len(add), untagged + len(drop)
    news = await _city_news(conn, by)
    return {"projects_with_subjects": len(by), "project_feed_tagged": tagged, "project_feed_untagged": untagged, **news}


async def _city_news(conn, by: dict) -> dict:
    """One `city_news` event per newsroom item each PUBLIC project's links publish (modules/citynews.events)."""
    if not await conn.fetchval(cn.EXISTS_SQL):          # build_city_news.py has never run here
        return {"projects_with_news_sources": 0, "city_news_events": 0}
    sources = cn.load_sources()
    linked = {p: v for p, v in cn.live_sources(await conn.fetch(pf.LIVE_PROJECTS_SQL), sources).items() if v[1]}
    if not linked:
        return {"projects_with_news_sources": 0, "city_news_events": 0}
    events = []
    state = await _state_of(conn, cn.STATE_KIND, sorted(linked))
    now = await conn.fetchval("SELECT now()")
    for p, (links, _) in sorted(linked.items()):
        since, first = pf.baseline_of(_baseline_in(state.get(p)), now)
        if first:
            # First pass: record the baseline and write nothing older, so no follower is mailed a week of releases.
            await _put_state(conn, cn.STATE_KIND, p, {"baseline": since.isoformat()})
        rows = [dict(r) for r in await conn.fetch(cn.RECENT_SQL, [l["source"] for l in links], cn.DIGEST_DAYS)]
        events += cn.events(p, links, (by.get(p) or ([], True))[0], rows, sources, since)
    return {"projects_with_news_sources": len(linked), "city_news_events": await _insert(conn, events, news=True)}


DETECTORS = ("titles", "lists", "contracts", "solicitations", "postings", "saved", "vendors", "orgs", "capital",
             "buildings", "permits", "schools", "facilities", "council", "notices", "districts", "near_counts", "org_news",
             "projects", "project_feed")


async def build(conn, apply: bool = False, which=DETECTORS, today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    res: dict = {}
    # With --apply the schema is ensured FIRST, in its own short transaction (review): inside the
    # job's transaction its advisory lock would hold a cold api's first follow request until the
    # job commits. A dry run ensures inside, so its DDL rolls back too (CLAUDE.md: dry runs touch nothing).
    if apply:
        await fl.ensure(conn)
    run = {"titles": lambda: titles(conn), "lists": lambda: lists(conn, today),
           "contracts": lambda: contracts(conn, today), "solicitations": lambda: solicitations(conn),
           "postings": lambda: postings(conn), "saved": lambda: saved(conn, today),
           "vendors": lambda: vendors(conn, today), "orgs": lambda: orgs(conn, today),
           "capital": lambda: capital(conn), "buildings": lambda: buildings(conn, today),
           "permits": lambda: permits(conn), "schools": lambda: schools(conn, today),
           "facilities": lambda: facilities(conn, today),
           "council": lambda: council(conn, today), "notices": lambda: notices(conn, today),
           "districts": lambda: districts(conn, today), "near_counts": lambda: near_counts(conn, today),
           "org_news": lambda: org_news(conn),
           "projects": lambda: projects(conn, today), "project_feed": lambda: project_feed(conn, today)}
    failed: dict = {}
    try:
        async with conn.transaction():
            if not apply:
                await fl.ensure(conn)             # rolled back too on a dry run
            # Each detector in its OWN savepoint (review 12-02): one that fails (a source table
            # missing, the postings history stopped) rolls back only its own writes; the others still
            # write, and the run still fails (exit 1, the healthcheck's /fail), naming it.
            for name in [n for n in DETECTORS if n in which]:
                try:
                    async with conn.transaction():
                        res.update(await run[name]())
                        await conn.execute("INSERT INTO follow_state (kind, target, state) VALUES ('detector', $1, $2::jsonb) "
                                           "ON CONFLICT (kind, target) DO UPDATE SET state = EXCLUDED.state, updated_at = now()",
                                           name, fl.as_json({"ran": today.isoformat()}))
                except _Rollback as r:
                    failed[name] = r.result.get("error") or "failed"
                except Exception as e:                     # noqa: BLE001 - reported, and the run fails
                    failed[name] = f"{type(e).__name__}: {e}"[:300]
            if not apply:
                raise _Rollback({"status": "dry-run", **res})
    except _Rollback as r:
        out = {**res, **r.result}
        if failed:
            out |= {"status": "fail", "error": "; ".join(f"{k}: {v}" for k, v in failed.items()), "failed": sorted(failed)}
        return out
    if failed:
        return {**res, "status": "fail", "error": "; ".join(f"{k}: {v}" for k, v in failed.items()), "failed": sorted(failed)}
    return {"status": "ok", **res}


async def relabel(conn, apply: bool = False) -> dict:
    """The one-time respelling (fl.relabel), in one transaction: a dry run rolls back and writes
    nothing (it only counts, but the rule is the rule)."""
    try:
        async with conn.transaction():
            res = await fl.relabel(conn, apply=apply)
            if not apply or res["status"] == "fail":
                raise _Rollback(res)
    except _Rollback as r:
        return r.result
    return res


async def recase(conn, apply: bool = False) -> dict:
    """The one-time recasing of stored derived addresses (fl.recase_addresses; #1622), in one transaction: a dry
    run rolls back and writes nothing."""
    try:
        async with conn.transaction():
            res = await fl.recase_addresses(conn, apply=apply)
            if not apply or res["status"] == "fail":
                raise _Rollback(res)
    except _Rollback as r:
        return r.result
    return res


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write the events (default: dry run)")
    ap.add_argument("--only", choices=DETECTORS, help="run one detector")
    ap.add_argument("--relabel", action="store_true",
                    help="once (2026-11-25): respell stored follow labels and event sentences with the new title casing")
    ap.add_argument("--recase-addresses", action="store_true",
                    help="once (2026-12-04, #1622): recase the addresses str.title() wrote into building follow labels and "
                         "building / DOB permit event sentences ('72Nd' -> '72nd'); prints counts and 20 samples")
    args = ap.parse_args()
    cfg = getattr(Config, "db", {}) if Config else {}
    import asyncpg
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        if args.recase_addresses:
            res = await recase(conn, apply=args.apply)
        elif args.relabel:
            res = await relabel(conn, apply=args.apply)
        else:
            res = await build(conn, apply=args.apply, which=(args.only,) if args.only else DETECTORS)
    finally:
        await conn.close()
    for k, v in res.items():
        if k == "samples":
            print(f"{k:22s}: {len(v)} (before -> after)")
            for line in v:
                print(f"  {line}")
            continue
        print(f"{k:22s}: {v}")
    if res["status"] == "fail":
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
