"""The News page's "In the data" band: what changed citywide in the data Databook keeps, over the last DAYS days.
SQL and pure payload code; routers/org_news.py runs the queries.

⚠⚠ CITYWIDE, FROM THE SOURCE TABLES, NEVER THE FOLLOW FEED.  The follow feed writes an event only for something
a person follows (or a project's subject): on 2026-12-07 the local store held 8 non-newsroom events in 14 days, one
agency's contracts among them. A band built on it would say "4 contracts registered" for a City that registered
dozens. Each figure here is counted over the whole City from the table its own page reads:
- contracts: first registered in the window, one row per contract (modules/contractgrain: never the raw amendment
  rows), committed money for ordinary contracts and a master agreement's registered amount said APART, never summed
  (CLAUDE.md money rules); contracts amended in the window are counted, never summed;
- civil service lists established in the window (title_list), with the largest by names;
- exams whose application window is open today (title_summary);
- Council bills introduced in the window (council_bills.intro_date).
Capital projects are not here: the dashboard source changes monthly (capital_project_history periods), so a weekly
line would repeat or mislead.
"""
from __future__ import annotations

import datetime as dt

try:
    import contractgrain
    import contractkind
    import contractterm
except ImportError:                                     # pragma: no cover - the api imports modules as a package
    from modules import contractgrain
    from modules import contractkind
    from modules import contractterm

DAYS = 7
TOP = 3                                                # the largest few named under each figure
BILLS_LISTED = 40                                      # the week's bills, listed on the News page's City Council view

_REG = contractterm.sql_date("registration_date")
CONTRACTS_SQL = (f"WITH r AS (SELECT DISTINCT ON (contract_id) contract_id, {_REG} AS first_reg FROM contracts "
                 f"WHERE contract_id IS NOT NULL ORDER BY contract_id, {_REG} ASC NULLS LAST) "
                 f"SELECT c.contract_id, c.agency_id, c.contract_title, c.vendor_name, "
                 f"coalesce(c.current_amount, c.award_amount)::float8 AS value "
                 f"FROM r JOIN ({contractgrain.current_sql()}) c USING (contract_id) "
                 f"WHERE r.first_reg >= $1 AND r.first_reg < $2")
AMENDED_SQL = (f"SELECT count(DISTINCT contract_id) AS n FROM contracts WHERE contract_id IS NOT NULL "
               f"AND procurement_method = ANY($3::text[]) AND {_REG} >= $1 AND {_REG} < $2")
LISTS_SQL = ("SELECT l.title_code, l.exam_no, l.established, l.names, s.title FROM title_list l "
             "LEFT JOIN title_summary s ON s.title_code = l.title_code WHERE l.established >= $1 AND l.established < $2 "
             "ORDER BY l.names DESC NULLS LAST, l.title_code")
EXAMS_SQL = ("SELECT title_code, title, next_exam_open, next_exam_close FROM title_summary "
             "WHERE next_exam_open IS NOT NULL AND next_exam_close IS NOT NULL "
             "AND next_exam_open::date <= $1 AND next_exam_close::date >= $1 ORDER BY next_exam_close::date, title")
BILLS_SQL = ("SELECT file, name, intro_date FROM council_bills WHERE intro_date >= $1 AND intro_date < $2 "
             "ORDER BY intro_date DESC, file DESC")
SITE = "https://databook.nyc"


def window(today: dt.date) -> tuple[dt.date, dt.date]:
    """[start, end): the last DAYS days through today."""
    return today - dt.timedelta(days=DAYS - 1), today + dt.timedelta(days=1)


def payload(today: dt.date, contracts: list, amended: int, lists: list, exams: list, bills: list) -> dict:
    """{from, to, days, contracts, lists, exams, bills}: each figure with its count and the largest few by name.
    contracts: {committed_count, committed, committed_agencies (ordinary contracts only), masters,
    masters_registered_amount (apart, never summed with committed), amended, largest}."""
    start, end = window(today)
    plain = [c for c in contracts if not contractkind.is_master(c["contract_id"])]
    masters = [c for c in contracts if contractkind.is_master(c["contract_id"])]

    def top(rows):
        return [{"contract_id": c["contract_id"], "title": (c.get("contract_title") or "").strip(),
                 "vendor": c.get("vendor_name"), "value": c.get("value"),
                 "url": f"{SITE}/procurement/contract/{c['contract_id']}"}
                for c in sorted(rows, key=lambda c: -(c.get("value") or 0))[:TOP]]
    return {
        "from": start.isoformat(), "to": today.isoformat(), "days": DAYS,
        # A count beside committed money counts the set the money covers (audit H7, test_count_beside_money.py):
        # `committed_count` and `committed_agencies` are ordinary contracts only; masters are stated apart.
        "contracts": {"committed_count": len(plain), "committed": sum(c["value"] or 0 for c in plain),
                      "committed_agencies": len({c.get("agency_id") for c in plain}),
                      "masters": len(masters), "masters_registered_amount": sum(c["value"] or 0 for c in masters),
                      "amended": int(amended or 0),
                      "largest": top(plain)},
        "lists": {"established": len(lists), "names": sum(int(r.get("names") or 0) for r in lists),
                  "largest": [{"title": r.get("title") or r["title_code"], "title_code": r["title_code"],
                               "exam_no": r.get("exam_no"), "names": r.get("names"),
                               "established": str(r.get("established"))[:10]} for r in lists[:TOP]]},
        "exams": {"open": len(exams),
                  "closing_first": [{"title": r.get("title") or r["title_code"], "title_code": r["title_code"],
                                     "closes": str(r.get("next_exam_close"))[:10]} for r in exams[:TOP]]},
        "bills": {"introduced": len(bills),
                  "newest": [{"file": r["file"], "name": r["name"], "introduced": str(r["intro_date"])[:10]}
                             for r in bills[:BILLS_LISTED]]},
    }
