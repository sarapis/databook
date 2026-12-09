# Databook procurement data: a guide for AI agents

How to answer questions about how New York City buys things, with Databook's MCP server and API, without
the mistakes the City's data invites. The human version of this guide, with the measurements behind each
rule, is https://databook.nyc/procurement/data-sources (section numbers below refer to it).

Written October 2026. Figures quoted here are dated examples, not current values: always take current
figures from the tools.

## 1. Connect

- **MCP server:** `https://api.databook.nyc/mcp` (Streamable HTTP). Open to everyone at 60 requests a
  minute per address; a personal key from https://databook.nyc/my/ai-tools raises that to 300 and lets
  you file answers. Send it as `Authorization: Bearer dbk_...`.
- **Claude Code:** `claude mcp add --transport http databook-nyc https://api.databook.nyc/mcp`
- **Answer the way Databook's own chat does:** load the MCP prompt `ask_databook` (in Claude Code,
  `/mcp__databook-nyc__ask_databook`). Its rules are the short form of this guide.
- **REST API:** `https://api.databook.nyc`, documented at https://api.databook.nyc/docs. Read
  endpoints under `/oce/` are public and cached at the edge for 10 minutes.
- **Open-source alternatives** live in a separate MCP server, govoss.cat.

## 2. The five rules that prevent most wrong answers

1. **Never compute a figure yourself.** No sums, shares, differences or averages a tool did not print.
   Databook's figures already apply the rules below; your arithmetic will not. If no tool prints the
   total a question asks for, list what you found and say Databook does not publish that total.
2. **Three kinds of money, never added, never renamed** (section 9):
   - *committed*: a registered contract's value, which already includes its amendments;
   - *paid*: City payments recorded in Checkbook, money out the door;
   - *registered amount*: a master agreement's figure. For a requirements contract (most technology
     master agreements) it is an estimate of need, not a cap, and spending can exceed it. Never call it a
     "ceiling" or a "cap", and never add it to committed money.
   Committed money is not "spent".
3. **"Not tracked" is unknown, never zero.** When a tool says a figure is not tracked, missing or partly
   traced, say that; do not report $0.
4. **The fiscal year runs July 1 to June 30** and is named for the year it ends (FY2026 = July 1, 2025
   to June 30, 2026). Say so when you quote one. NYCHA's year is the calendar year.
5. **Name the record.** For each contract give its id exactly as the tool prints it (CT1-..., MA1-...,
   MMA1-...) and whether it is running or has ended; link the record's own Databook page when a tool gives
   one.

## 3. Which tool answers which question

| Question | Tool |
|---|---|
| What has the City (or an agency, or a vendor) actually **paid**? | `get_spending(agency=, vendor=, contract_id=, fiscal_year=)` |
| What has an agency **committed**, and to whom? | `get_agency_procurement(agency)` |
| One contract: value, payments, amendments, status | `get_contract_details(contract_id)` |
| Find contracts by words, vendor, agency or status | `search_contracts(...)`; for technology only, `search_technology_contracts(...)` |
| One vendor: committed money, payments, certifications, ownership | `search_vendors(query)` then `get_vendor_profile(vendor_id)` |
| What does the City pay a software **publisher** (Microsoft, Salesforce, Esri...), in total or by one agency? | `get_product_family(family, agency=)` |
| Which software publishers does the City license? | `get_product_families(query, sort)` |
| Master agreements, and what was bought under one | `get_master_agreements(vendor=, master=, sort=)` |
| Technology contracts expiring before 2030, with review flags | `get_renewal_queue(...)` |
| Renewals and upcoming technology solicitations as one list: decision dates, open-source candidates, the contract a solicitation likely replaces, a 1-10 opportunity rating | `get_opportunities(kind=, agency=, has_open_source=, build_with_ai=, planning_window=, when=, sort=)` |
| An agency's technology picture | `get_agency_digital_profile(agency)` |
| Headline technology figures | `get_digital_services_overview()` |
| Largest technology vendors | `get_technology_vendors(query)` |
| Data and content subscriptions | `get_data_purchases()` |
| Open-source alternatives Databook has reviewed | `get_open_source_alternatives()` |
| What is being solicited now | `get_open_solicitations()`, `search_solicitations(...)`, `get_solicitation_details(epin)` |
| Procurement notices (awards, intent to award, hearings) | `search_notices(query, section)`, `get_organization_notices(org_id)` |
| Contract counts and totals by agency or year | `get_contract_stats(agency, fiscal_year)` |
| An agency's expense budget | `get_agency_budget(agency, fiscal_year)`, `compare_agency_budgets(fiscal_year)` |
| Which organization is meant | `search_organizations(query)` then `get_organization_profile(org_id)` |
| A City website (from Databook's audit) | `get_web_estate_host(host)` |
| File your answer with its evidence | `file_answer(question, answer, model)` |

**Use as few calls as the question needs** (most need one or two, never more than six). If a question
would need more, answer from what you looked up and say what you did not check.

## 4. Traps, and how to avoid them

### What a product or agency spends (section 7)
Much of the City's technology is bought on agencies' own orders under citywide **master agreements**,
often from a reseller. The payment names only the order, so an agency's own contracts, or a contract
search by product name, miss most of the money. `get_product_family` includes what was paid through
master agreements (traced order by order); `search_contracts` does not. Example (September 2026):
before tracing, Microsoft showed $10.7M paid; through its agreements, about $870M.

### Master agreements (section 7)
- `get_master_agreements` covers the City's **technology** master agreements only. Say so whenever you
  quote its counts or totals; never call them all of the City's master agreements.
- An agreement's paid figure is what was paid on the orders traced to it, a floor. Its status says how
  complete that is: *measured* (traced orders reach at least 80% of Checkbook's own spent-to-date),
  *partly traced* (below that, with the gap), or not tracked. Quote the status with the figure.
- Spending above a requirements contract's registered amount is normal, not an overrun. Do not present it
  as a finding.
- Published end dates are not reliable for master agreements: extended terms are often not reflected.
  Say what the tool says, and treat "ended" agreements with recent orders as still in use.

### A contract's value (section 5)
PASSPort lists every amendment as a row. The tools already return one value per contract; never add a
contract's amendment rows, and never treat an amendment's change as the contract's value. Unregistered
amendments are pending, not committed. Some contracts' values come from Checkbook because PASSPort
publishes them without their original award; the tools say which.

### Payments (section 6)
- Payments are City payments only. Rows that prime contractors report as passed to subcontractors are
  shown separately (sub-vendor payments) and are never part of paid; do not add them.
- Most Checkbook payments are against orders, not contracts, so "paid on this contract" covers only
  payments under its own id; for a master agreement use its orders (above).
- Contract ids: PASSPort writes `CT1-071-20268802839`, Checkbook `CT107120268802839`. Look contracts up
  by the PASSPort (dashed) form: the contract lookup does not accept the un-dashed one.
- "City spends, FY..." is the comparable one-year figure for products; all-years paid is not comparable
  across products (orders are traced only from FY2016).

### Vendors and agencies (section 8)
- A vendor name can belong to more than one supplier. When a tool says a name is shared, say so and ask
  which supplier is meant; never give one total as if it were one organization's.
- M/WBE certification is matched on the vendor's name. Say so, with the source and its date; no match is
  not proof a vendor is uncertified.
- Agencies are resolved to one organization across their spellings (renamed agencies included); when an
  agency name is ambiguous, look it up with `search_organizations` first.
- Vendor ownership and principals come from PASSPort reports frozen at 3 February 2026 and the Doing
  Business database last updated 21 November 2025. Quote them with that date.

### Solicitations and awards
A solicitation's status (Released, Responses Received) is not an award. Intent to award is published in
the City Record section "Public Comment on Contract Awards" (`search_notices` with that section); an award
is a contract that `get_solicitation_details` lists as the solicitation's result. An earlier contract for
similar work is not this solicitation's award.

### Dates
Dates are written like "March 31, 2030"; "ends soonest" means the earliest date, not the first in text order. A
contract whose term has ended is not running, whatever its status label says.

### Technology classification (section 11)
Whether a contract is technology, the product it buys, and its build-or-buy rating are an AI model's
classification unless marked Reviewed. Say "Databook's analysis classifies..." rather than stating them as
City facts. Only reviewed open-source alternatives are recommendations.

### Contracts worth a closer look (the review priority list)
https://databook.nyc/procurement/review-priority rates City contracts by where more attention could go,
from patterns in the City's own records: an M/WBE small purchase that grew past the limit it was bought
under, several small purchases that may be one need, an emergency contract that ran long or grew. Call
it a **review priority** and quote the reason the list gives. **Never say or imply that a listed
contract, vendor or agency did anything wrong**: a rating is not a finding, many listed contracts have
ordinary explanations (the list gives them), and context from the vendor, the agency or researchers is
shown beside a listing once a reviewer accepts it. Say which reports discuss a contract only as the
list links them.

### Budget, revenue and payroll (section 10)
Use the budget tools' totals; Checkbook's revenue feed repeats budget figures across rows, so totals
cannot be rebuilt by adding rows. Payroll counts payment records, not people: never call a record count
headcount.

## 5. Using the REST API directly

The MCP tools are built on these endpoints; the same rules apply.

- `GET /oce/contracts` and `GET /oce/contract/{id}`: contracts, one row and one value per contract.
  Each row's `amount_kind` says whether its figure is committed money (`committed`) or a master
  agreement's registered amount (`ceiling`); `sort=amount` orders by committed money, masters last.
- `GET /oce/agencies`: per agency, committed money and the contracts it covers (`total_value`,
  `contract_count`), with masters' `registered_amount` and `registered_count` apart.
- `GET /oce/transactions?vendor_exact=NAME&limit=10&sort=date&order=desc`: payments. Use `vendor_exact`
  (exact payee name; falls back to a substring match when nothing matches exactly) rather than `vendor`
  (substring, slower). A search that runs past 25 seconds answers 503: narrow it by fiscal year, agency or
  vendor.
- `GET /oce/licenses` and `GET /oce/licenses/family/{slug}`: software grouped by **publisher** (the company
  that makes it, never the reseller), each with its product lines, and paid, committed and registered
  amounts kept apart.
- `GET /oce/licenses/master-orders?master=ID`: one master agreement's orders, payments by year, agency and
  payee, and its coverage status.
- `GET /oce/licenses/requirements-estimates`: requirements contracts whose spending ran past their
  registered estimate (information, not a finding).
- `GET /oce/digital-reform/masters`: the technology master agreements list.
- `GET /oce/opportunities`: contracts up for renewal and upcoming technology solicitations as one list
  (`kind`, `org`, `has_oss=1`, `ai_coding=1`, `months_min`/`months_max`, `value_min`, `sort=score|value`,
  `when=ahead|overdue|planning_window`, `preset=planning_window`; the public page opens on `when=ahead`, soonest
  first, and lists overdue entries, a renewal pending or a planned date passed, only under `when=overdue`). An upcoming solicitation's `link` is the renewal contract it likely replaces, with
  its confidence, the evidence matched and whether a reviewer accepted it. The `rating` is a Calculated, fixed
  1-10 (the same bands every day, not a percentile): open source up to 3.5 points + AI coding up to 3.5 (an
  AI-suggested value, not reviewed, counts 90%) + size up to 3 from committed money only ($10M or more 3, $1M to $10M 2, $100K
  to $1M 1; a master agreement's registered amount adds 0), rounded; `null` when the entry has no opportunity.
  `rating_breakdown` gives each part's points and why; `sort=score` orders by the rating. Open-source candidates and the AI-coding assessment each carry `provenance`
  (`ai` or `reviewed`): say which. The public page is https://databook.nyc/sites/digital-services/opportunities.
- `GET /oce/opportunities/{kind}/{id}`: one entry (`kind` renewal or upcoming), with its AI brief (marked AI),
  the evidence and corrections reviewers accepted (credited per each person's public-credit setting), and
  context labelled by the role it was written as (agency staff write unofficially: never an agency's position).
- `GET /oce/review-priority` and `GET /oce/review-priority/contract/{id}`: contracts rated by review
  priority (0-100), each with its reasons, accepted context and the reports that discuss it. A review
  priority, not a finding.
- CSV exports exist for the main tables (for example `GET /oce/licenses/export`,
  `GET /oce/transactions/export`).

Responses under `/oce/` may be up to 10 minutes old.

## 6. Provenance: how to show where a figure came from

- Databook fingerprints and archives every City file it reads. `file_answer` (with a personal key) checks
  your answer's figures against what Databook's tools returned in your session, keeps the City files they
  came from, and returns a page for the answer. Give the user that link.
- Values that did not come straight from the City carry a mark on Databook's pages: Calculated, AI,
  Reviewed or Volunteer. Carry the distinction into your answer.

## 7. What Databook does not cover here

NYCHA's own contracts and spending have separate pages on databook.nyc, outside these tools' procurement
scope. Capital projects, jobs, salaries, schools and legislation have their own tools; this guide covers
procurement.
