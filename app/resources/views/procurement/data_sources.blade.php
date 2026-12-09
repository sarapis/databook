@extends('layout')

@section('head')
<link rel="alternate" type="text/markdown" href="{{ route('procurement.datasources.agents') }}" title="A guide for AI agents" />
<style>
    /* How the procurement section is built (rewritten 2026-10-18). Page-specific glue only. */
    /* No scroll-margin here: the jump offset is the html scroll-padding (databook-components.css),
       and the two ADD — an 80px margin landed every heading 80px low. */
    .hb-section { margin-top: var(--db-space-5); }
    .hb-section h2 { font-size: var(--db-text-xl); margin-bottom: var(--db-space-2); }
    .hb-section h3 { font-size: var(--db-text-lg); margin-top: var(--db-space-4); margin-bottom: var(--db-space-1); }
    .hb-prose { max-width: 820px; }
    .hb-prose p, .hb-prose li { line-height: 1.6; }
    .hb-ask { border-left: 3px solid var(--db-accent); padding: var(--db-space-1) var(--db-space-2); margin: var(--db-space-2) 0 var(--db-space-3);
              background: var(--db-navy-050); }
    .hb-ask p { margin: 0 0 var(--db-space-1); }
    .hb-ask p:last-child { margin-bottom: 0; }
    .hb-dated { color: var(--db-text-muted); font-size: var(--db-text-sm); }
</style>
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- ⚠ HOW THE PROCUREMENT SECTION IS BUILT (rewritten 2026-10-18, owner request). It replaced a
     February 2026 table that named OpenCorporates (dropped) and an S3 lake (moved to local disk).
     Every figure is a MEASUREMENT with its date, from the code and records that own it; it is a
     snapshot, not a live number. Sources of record: api/modules/{contractgrain,contractkind,
     vendorids,spendgrain,agencyalias,solicitationlink,resellers}.py, api/refresh_master_orders.py,
     api/routers/{oce,licenses,budget_revenue,payroll}.py, docs/BASELESS-CONTRACTS.md,
     docs/LICENSES-METHODOLOGY.md, docs/data-publisher-improvement-requests.md,
     docs/software-licence-data-asks.md. Wording follows App\Custom\Glossary: a master agreement's
     figure is its REGISTERED AMOUNT (never a cap). --}}
<div class="inner_container">
    <div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">

        <div class="db-eyebrow">Procurement</div>
        <h1>How the procurement section is built</h1>
        <p class="db-page-lead">
            Where every figure in Databook's procurement pages comes from: the City's published data we use,
            how we connect records that the City publishes separately, the calculations we make, and the gaps in
            the City's data that we had to work around. Databook is a nonprofit project of
            <a href="https://sarapis.org" target="_blank" rel="noopener">Sarapis</a> and is not affiliated with NYC government. Questions and corrections:
            <a href="mailto:info@wegov.nyc">info@wegov.nyc</a>.
        </p>
        <p class="hb-dated">Written October 2026. Figures in this explanation are measurements, each with the date it was taken;
            the pages themselves show current figures. Terms such as <x-db.term slug="committed">committed</x-db.term>,
            <x-db.term slug="paid">paid</x-db.term> and <x-db.term slug="registered-amount">registered amount</x-db.term>
            are defined in the <a href="{{ route('glossary') }}">glossary</a>.</p>
        <p class="hb-dated"><i class="bi bi-robot"></i> <strong>For AI agents:</strong> a version of this explanation written for AI tools, saying
            which of Databook's MCP tools and API endpoints answers each question and how to read each figure, is at
            <a href="{{ route('procurement.datasources.agents') }}">{{ preg_replace('#^https?://#', '', route('procurement.datasources.agents')) }}</a>.
            How to connect an assistant: <a href="{{ url('/mcp') }}">Databook's MCP server</a>.</p>

        {{-- The page's contents: the shared sidebar (components/db/toc), numbered like the headings. --}}
        @php
            $toc = [
                ['what', 'What the section covers'],
                ['sources', 'The sources at a glance'],
                ['source-detail', 'Each source in detail'],
                ['connections', 'How the sources connect'],
                ['contract-value', 'What a contract is worth'],
                ['payments', 'What counts as a City payment'],
                ['masters', 'Master agreements'],
                ['identity', 'Who a vendor is, and which agency'],
                ['calculations', 'The calculations'],
                ['other-feeds', 'Budget, revenue, payroll and NYCHA'],
                ['digital', 'The Digital Services analysis'],
                ['honest', 'How we keep the figures honest'],
                ['gaps', 'What would help'],
            ];
        @endphp
        <div class="row mt-4">
            <div class="col-md-3">
                <x-db.toc :items="$toc" numbered />
            </div>
            <div class="col-md-9">

        {{-- ============================================================ --}}
        <section class="hb-section hb-prose" id="what">
            <h2>1. What the section covers</h2>
            <p>The procurement section answers questions about how New York City buys things: which contracts an
                agency holds and what they are worth, who the City's vendors are and what it has paid them, what is being
                solicited now, what each agency budgets and spends, and, in the
                <a href="{{ route('research.digital-reform') }}">Digital Services</a> analysis, what the City spends on
                technology and software.</p>
            <p>No single City dataset answers these questions. Contracts are published by the Mayor's Office of Contract
                Services (MOCS) in PASSPort; payments, budgets and payroll by the Comptroller in Checkbook NYC; notices in the
                City Record; vendor details in several MOCS reports and the Doing Business database. Each system names
                contracts, vendors and agencies its own way. Most of the work behind these pages is connecting those records
                to each other, and stating clearly where the connection is incomplete.</p>
        </section>

        {{-- ============================================================ --}}
        <section class="hb-section" id="sources">
            <h2>2. The sources at a glance</h2>
            <div class="db-table-wrap mb-2">
                <div class="table-responsive">
                <table class="db-table">
                    <thead>
                        <tr><th>Source</th><th>Publisher</th><th>What we take</th><th>How and how often</th></tr>
                    </thead>
                    <tbody>
                        <tr><td><strong>PASSPort public data</strong></td><td>MOCS</td>
                            <td>Registered contracts and every amendment, solicitations, vendors</td>
                            <td>The public PASSPort pages' data files, downloaded daily</td></tr>
                        <tr><td><strong>PASSPort vendor reports</strong></td><td>MOCS</td>
                            <td>Entity summary, principals, performance evaluations, related entities, other names</td>
                            <td>CSV exports, checked daily (the exports themselves have not changed since February 2026)</td></tr>
                        <tr><td><strong>Checkbook NYC: spending</strong></td><td>Office of the Comptroller</td>
                            <td>Every City payment, with payee, agency, contract id, category and M/WBE fields</td>
                            <td>Checkbook's API, by fiscal year; the current and prior year re-fetched weekly</td></tr>
                        <tr><td><strong>Checkbook NYC: contracts</strong></td><td>Office of the Comptroller</td>
                            <td>Contract records: purpose, spent-to-date, contract type, and which master agreement each order was placed under</td>
                            <td>Checkbook's API: weekly for contract values, monthly for master-agreement orders</td></tr>
                        <tr><td><strong>Checkbook NYC: budget, revenue, payroll</strong></td><td>Office of the Comptroller</td>
                            <td>Expense budget, revenue budget and collections, payroll totals (no names)</td>
                            <td>Checkbook's API: budget and revenue weekly, payroll monthly</td></tr>
                        <tr><td><strong>Checkbook NYC: NYCHA</strong></td><td>Office of the Comptroller</td>
                            <td>NYCHA's budget, revenue, contracts and spending</td>
                            <td>Checkbook's API, monthly</td></tr>
                        <tr><td><strong>City Record Online</strong></td><td>DCAS, via NYC Open Data</td>
                            <td>Procurement notices: solicitations, awards, hearings</td>
                            <td>NYC Open Data, whenever the dataset changes</td></tr>
                        <tr><td><strong>Certified businesses</strong></td><td>Small Business Services, via NYC Open Data</td>
                            <td>M/WBE and other certifications</td><td>NYC Open Data, whenever it changes</td></tr>
                        <tr><td><strong>Doing Business database (Local Law 34)</strong></td><td>MOCS, via NYC Open Data</td>
                            <td>Entities doing business with the City and their principals</td><td>NYC Open Data, daily check</td></tr>
                        <tr><td><strong>Corporations registry</strong></td><td>NY Department of State</td>
                            <td>Legal entity, status and registered agent for City vendors</td>
                            <td>Monthly, from the copy kept by our NYCDB service</td></tr>
                        <tr><td><strong>Green Book and the City's organization register</strong></td><td>DCAS; Office of Technology and Innovation</td>
                            <td>Agency names, heads and addresses, used to identify agencies across sources</td><td>Weekly, or when the dataset changes</td></tr>
                        <tr><td><strong>Government open-source catalogue</strong></td><td>govoss.cat</td>
                            <td>Open-source alternatives to products the City buys</td><td>Weekly</td></tr>
                        <tr><td><strong>City web estate</strong></td><td>Databook's own passive audit</td>
                            <td>243 City websites: platforms and accessibility signals</td><td>Monthly</td></tr>
                    </tbody>
                </table>
                </div>
            </div>
        </section>

        {{-- ============================================================ --}}
        <section class="hb-section hb-prose" id="source-detail">
            <h2>3. Each source in detail</h2>

            <h3>PASSPort (MOCS): contracts, solicitations and vendors</h3>
            <p>PASSPort is the City's procurement system. Its public pages carry each dataset as one large data file, which we
                download every night. The contract file has one row per <em>amendment</em>, not one per contract: in October 2026
                it held about 62,800 rows for about 41,300 contract ids. PASSPort assigns a contract id only when a contract is
                registered, so agreements still in approval appear without one (2,546 rows worth $14.5B in early October 2026); we list
                those separately and never add them to totals.</p>
            <p>The file needs repair on the way in. Titles containing commas split into extra columns (26 rows); reductions are
                written in accounting style, <code>$(2,354,003.00)</code>, and must keep their minus sign (313 rows, &minus;$789.6M, had been
                read as positive before we caught it on 4 October 2026); and amendments that are not yet registered carry money
                that is not yet committed, which we hold apart as pending (2,756 rows on 5 October 2026).</p>
            <p>PASSPort's servers refuse requests from our server's IPv4 address while answering its IPv6 address, so a separate
                download job runs on the server's own network at 03:30 and hands the exact files to Databook.</p>

            <h3>PASSPort vendor reports (MOCS)</h3>
            <p>Five vendor exports add an entity summary, principals, performance evaluations, related entities and other names. They
                carry no supplier id, so we join them to vendors by name, which matches between 79.6% (evaluations) and 99.5% of their rows (27 July 2026). They have not
                been updated since 3 February 2026, while the main vendor list refreshes daily; the vendor pages say "as of" that date.</p>

            <h3>Checkbook NYC (Office of the Comptroller)</h3>
            <p>Checkbook is the City's record of payments. We fetch every payment by fiscal year through its API and store them in
                files on our own server, partitioned by year (about 47 million payment rows in August 2026). The current and prior fiscal
                years are re-fetched every Sunday, because Checkbook offers no way to ask only for what changed. Each year is fetched in
                slices that are checked against Checkbook's own record count, and a year that does not reconcile is not written.</p>
            <p>We also read Checkbook's <em>contract</em> records, one contract at a time, for three purposes: each contract's purpose and
                spent-to-date; the registered value of contracts that PASSPort's file lists without their original award (below); and the
                <x-db.term slug="master-agreement">master agreement</x-db.term> each <x-db.term slug="order">order</x-db.term> was placed under,
                which exists nowhere else.</p>
            <p>Budget, revenue and payroll come from Checkbook's API too: budget and revenue weekly, payroll monthly (about 10 million rows a
                fiscal year, which we summarize by agency and title; no names are kept). NYCHA has its own budget, revenue, contracts and
                spending feeds, read monthly.</p>
            <p>Checkbook's firewall has blocked our server's address for days at a time, and some failures come back as a normal response
                with an error inside, so the client retries, paces its requests and checks every row count.</p>

            <h3>City Record Online (DCAS, via NYC Open Data)</h3>
            <p>Procurement notices: solicitations, awards and hearings. We connect a notice to its solicitation and contracts by PIN,
                and use award notices to see which resellers sell a product. The notice's contract amount is mostly empty.</p>

            <h3>Certified businesses, Doing Business, and the corporations registry</h3>
            <p>Small Business Services' certified business list, MOCS's Doing Business database (Local Law 34) and the NY Department of
                State's corporations registry enrich vendor profiles. None of them shares an identifier with PASSPort, so every one is
                joined by name, exactly, and an ambiguous match is left unlinked rather than guessed. The Doing Business data has not been
                refreshed since 21 November 2025 despite being described as monthly.</p>

            <h3>Agency names</h3>
            <p>Agencies are spelled differently across PASSPort, Checkbook and the City Record. We resolve each spelling to one
                organization in Databook's directory, using the Green Book and the City's organization register plus a reviewed list of
                aliases.</p>

            <h3>Databook's own inputs</h3>
            <p>Two inputs are ours, not the City's, and are marked as such wherever they appear: an AI classification of contracts for the
                Digital Services analysis (section 11), and a monthly passive audit of 243 City websites, run from a team member's computer, never
                from our server. Open-source alternatives come from the public government open-source catalogue at govoss.cat.</p>
        </section>

        {{-- ============================================================ --}}
        <section class="hb-section hb-prose" id="connections">
            <h2>4. How the sources connect: an overview</h2>
            <p>The City publishes each part of a purchase in a different system, under different names. These are the connections Databook makes,
                each explained in its own section below:</p>
            <ul>
                <li><strong>A PASSPort contract and its Checkbook payments</strong>, through the contract id, which the two systems write differently
                    (sections <a href="#contract-value">5</a> and <a href="#payments">6</a>).</li>
                <li><strong>A master agreement and the orders placed under it</strong>, which no payment records (section <a href="#masters">7</a>).</li>
                <li><strong>A vendor across PASSPort, Checkbook, the City Record, certifications, Doing Business and the State registry</strong>, with no
                    shared identifier, and an <strong>agency</strong> across all of them (section <a href="#identity">8</a>).</li>
                <li><strong>A solicitation and the contracts it produced.</strong> A solicitation's PIN has ten characters and each contract it produces adds
                    an award suffix, so matching on the full PIN connected 0 of 12,379 solicitations, and matching on the first ten characters connects 2,984
                    (5 October 2026). City Record notices connect to solicitations and contracts the same way; about 5 million notices have no PIN at all.</li>
                <li><strong>A contract and the software product it buys</strong>, which no City field records (section <a href="#digital">11</a>).</li>
            </ul>
        </section>

        {{-- ============================================================ --}}
        {{-- ⚠ Sources of record: api/modules/contractgrain.py, api/data_scheduler.py (contracts load, ~2700-3160),
             api/routers/oce.py:1232-1249, 1600-1615, 2324-2330, docs/BASELESS-CONTRACTS.md. --}}
        <section class="hb-section hb-prose" id="contract-value">
            <h2>5. What a contract is worth</h2>
            <p>"How much is this contract for?" sounds like one field. In PASSPort's published file it is not.</p>

            <h3>One row per amendment, not per contract</h3>
            <p>The file has a row for the contract and a row for every amendment: 62,776 rows on 4 October 2026, for about 41,300 contract ids. The
                contract's own row carries its award and a running total; each amendment row carries only its own change. One contract with a $342.2M award
                and a $402.7M running total has amendment rows of $13.2M, $45.4M and $1.9M (8 October 2026). Adding rows together therefore counts money
                several times: before we kept one row per contract, a vendor profile listed one $13.3M contract four times and reported it 197.9% paid. We keep
                the row with the largest current amount, which carries the running total.</p>
            <p>The row id the file provides differs on every amendment, so it cannot identify a contract: using it had added 16,837 phantom rows to "other
                contracts with this vendor" lists across 3,551 contract pages. And 2,546 rows have no contract id yet, because PASSPort assigns one only at
                registration; those are kept separate, never merged with each other.</p>

            <h3>Signs, pending money and end dates</h3>
            <ul>
                <li><strong>Reductions</strong> are written in accounting style, <code>$(2,354,003.00)</code>. Read naively they become increases: 313 rows,
                    &minus;$789.6M, had been loaded as positive (4 October 2026). 57 contracts appear in the file only through reductions, and their value
                    is shown as unknown.</li>
                <li><strong>Unregistered amendments</strong> are in the file alongside registered ones. Their money is not committed yet: 2,756 such rows
                    carry a contract id, 851 contracts have no registered row at all, and $5,634.2M had been counted as committed before we moved it to
                    "pending" (5 October 2026).</li>
                <li><strong>The current end date</strong> is the latest <em>registered</em> row's, not the latest row's: reading it otherwise had shown 177
                    contracts as ended and 61 as still running wrongly (5 October 2026).</li>
                <li><strong>Dates are text</strong> in month/day/year form, so they sort by month unless converted.</li>
            </ul>

            <h3>Contracts published without their award</h3>
            <p>For 6,317 registered contracts (15.3%, 5 October 2026), the file has no row with the original award, only later changes, so the largest change
                was being read as the contract's value. One showed $8,149 where Checkbook records $7,294,787. In a sample of 300, the City had already paid
                291 more than the value shown, a median of 6.9 times as much. We now take Checkbook's registered amount for these contracts, refreshed weekly;
                where both systems have a contract's total, Checkbook's matched PASSPort's on 99 of 99. Adopted on 6 October 2026, this raised the City's
                committed total from $158.3B to $205.7B.</p>

            <h3>Smaller things that still change a total</h3>
            <p>The City's systems store amounts with limited precision, so we add them at full precision (rounding first had shown a $24,006,836 contract
                as $24,006,800). And different amendment rows can record different procurement methods: 117 software licence contracts record more than
                one, and which row is chosen moved the most common method's share from 57% to 61%.</p>
        </section>

        {{-- ============================================================ --}}
        {{-- ⚠ Sources of record: api/modules/spendgrain.py, api/extractors/checkbook_spending.py, api/routers/oce.py:1505-1550,
             1524-1536, 1936-1950, api/build_contract_timeline.py:12-36, handoffs/FINDINGS-2026-10-09-twelve-contracts-and-lake-duplicates.md. --}}
        <section class="hb-section hb-prose" id="payments">
            <h2>6. What counts as a City payment</h2>

            <h3>Most payments are not against contracts</h3>
            <p>Checkbook's spending data held 46.9 million payment rows under 8.65 million distinct ids in August 2026. Almost all of those ids are purchase
                orders, delivery orders and other payment documents, not registered contracts: scoped to the 36,421 registered contracts then in PASSPort,
                1.13 million rows (2.4%) belonged to them, and 31,648 contracts had payments (18 August 2026). Grouping all 8.65 million ids at once to look
                for contracts had exhausted our server's memory, so every contract lookup starts from PASSPort's list.</p>
            <p>Checkbook stores contract ids without dashes, and filtering on a transformed id stops the data files from skipping irrelevant blocks, which
                made those lookups 10 to 34 times slower; we filter on the id exactly as Checkbook writes it.</p>

            <h3>Subcontractor rows are not City payments</h3>
            <p>Checkbook's spending data also holds 199,600 rows that prime contractors report as passed to subcontractors. They carry no City payment
                document, and they repeat money already paid to the prime. Including them made 607 contracts appear paid more than they were worth, against
                32 without them; on the 775 contracts that have such rows, the prime-only total matched Checkbook's own spent-to-date to the cent on 388, and
                prime-plus-subcontractor on none (8 October 2026). We show <x-db.term slug="sub-vendor-payment">sub-vendor payments</x-db.term> beside City
                payments, never inside them.</p>

            <h3>Getting every payment exactly once</h3>
            <p>Paging through a year of payments in the usual way produced duplicate rows: 99,045 to 189,558 duplicated rows per fiscal year from 2023 to
                2026, worth up to $3.88B in one year. Because each year's total row count still came out almost exactly right (3,350,233 against
                Checkbook's 3,350,292 for 2026), the duplicates must have displaced real payments, so a total could be wrong in either direction. Payments are
                now fetched in slices by amount, each checked against Checkbook's own count, and a year that does not reconcile is not saved; older years are
                being fetched again the same way.</p>
            <p>Other failures arrive looking like success: one year was once saved at 460,000 of its 2.85 million rows because an error came back inside a
                normal response. Some rows are dated in the future (one fiscal year's data ran to March 2027), so "as of" dates are capped at today.</p>

            <h3>How close the result comes</h3>
            <p>Compared with Checkbook's own spent-to-date for 5,349 contracts, our City-payment totals matched exactly on 4,206 and within 1% on 4,569
                (9 October 2026). Several of the gaps are capital contracts where our payments come to about 95% of Checkbook's figure, which looks like
                retainage (money held back until work is accepted); that is our reading, and Checkbook does not say.</p>
        </section>

        {{-- ============================================================ --}}
        {{-- ⚠ MASTER AGREEMENTS (owner, 2026-10-18: "add that section"). Sources of record:
             api/refresh_master_orders.py, api/discover_checkbook_masters.py, api/modules/contractkind.py,
             api/routers/licenses.py (coverage, requirements_estimates), api/routers/oce.py:3201-3207. --}}
        <section class="hb-section hb-prose" id="masters">
            <h2>7. Master agreements: tracing what was bought under them</h2>
            <p>A <x-db.term slug="master-agreement">master agreement</x-db.term> is a contract under which agencies place their own
                <x-db.term slug="order">orders</x-db.term>: delivery orders, purchase orders and task orders. Much of the City's technology is bought
                this way, through citywide agreements with resellers such as CDW, SHI and Dell, and through enterprise agreements such as Microsoft's.
                Following that money took more work than any other part of this section.</p>

            <h3>Why the payments do not show it</h3>
            <p>When an agency buys under a master agreement, the City pays the <em>order</em>, and the payment record names only the order. Measured on
                18 September 2026, 0 of 182 master agreements had a single payment under their own contract id, while 8 of 8 ordinary contracts checked
                at the same time did. Before any tracing, the Products page showed Microsoft as $10.7M paid, while one order under the citywide Microsoft
                agreement had been paid $327.5M on a single day in January 2026. After tracing, about $870M was found paid through Microsoft's agreements.</p>
            <p>The link from an order to its agreement exists in exactly one place: the order's own contract record in Checkbook, which names its
                <em>parent contract</em>. Checkbook's API cannot be searched by that field, so the link has to be found order by order or by other routes.</p>

            <h3>Finding the agreements</h3>
            <p>A master agreement's id begins with MA or MMA. Reading the leading letters matters: a simple "starts with MA" test misses every MMA agreement
                (1,180 contracts worth $23.4B, 17 August 2026). PASSPort lists most agreements, but not all. Paging through every contract Checkbook has
                registered since fiscal year 2014 found agreements PASSPort does not carry at all: on 30 September 2026, 1,463 traced orders sat under 21
                agreements missing from PASSPort, with $262.3M paid (13 from the Department of Education, 7 older DCAS agreements, 1 from the Office of
                Technology and Innovation). The two systems also disagree on amounts: the citywide Microsoft agreement is registered at $0 in PASSPort
                and $357.3M in Checkbook. Where PASSPort shows nothing, we use Checkbook's registered amount and say which system it came from.</p>

            <h3>Finding the orders, three ways</h3>
            <ol>
                <li><strong>One order at a time.</strong> For each agreement, candidate orders are drawn from the payment data: the same vendor, an
                    agency that may order under it, paid within its term. Each candidate's Checkbook record is then read to see which agreement it names.
                    This narrowed 87,082 candidates to 36,934 for 348 agreements (30 September 2026), but at a few seconds per lookup it could never
                    cover them all.</li>
                <li><strong>By the procurement PIN.</strong> An order usually carries its agreement's PIN, and Checkbook <em>can</em> be searched by PIN.
                    But some PINs are shared: one used when the Department of Education buys off State contracts holds 613,013 records, another 152,746,
                    and one is shared by about 84 agreements. So each search is narrowed by the vendor's own code in Checkbook, which cut the
                    records to read from 980,644 to 184,277. On 16 October 2026 this found 87,669 orders where the first method had found 13,203, and 157
                    of the 171 agreements that had been unmeasured became measured.</li>
                <li><strong>By the PINs the orders themselves carry.</strong> Orders do not always carry their agreement's PIN. One Oracle reseller
                    agreement had 13 orders under its own PIN and 168, worth $110.0M, under two others, most of them paid to the reseller's former
                    company name. So the PINs found on known orders are searched too.</li>
            </ol>
            <p>Some agreements are bought through task orders rather than delivery or purchase orders: Gartner's 2014 agreement shows $14.2M spent in
                Checkbook, of which only $0.58M had been found through delivery and purchase orders before task orders were included.</p>

            <h3>Adding it up, and checking it</h3>
            <p>Each traced order's City payments are added up by agreement, by fiscal year, by ordering agency and by payee. On 18 October 2026 the
                monthly run linked 700,716 orders to 733 of 1,166 technology master agreements, with $10.38B paid through them. (At that size the
                totals are computed by a separate job rather than when a page loads: holding 700,000 orders in memory had crashed the website's data
                service.)</p>
            <p>The result is checked against Checkbook's own spent-to-date for each agreement. An agreement is <em>measured</em> when the traced orders
                account for at least 80% of it, and <em>partly traced</em> below that, with the gap stated. In the first check (29 September 2026),
                Microsoft's agreements reconciled at 98&ndash;100% of Checkbook's figure ($866.8M of $874.3M). An agreement with no order found reads
                "not tracked here", never $0. Paid through orders is a floor: orders are traced from fiscal year 2016, and Checkbook itself has no
                record of some orders.</p>

            <h3>The registered amount is usually an estimate</h3>
            <p>804 of the 1,166 technology master agreements are <x-db.term slug="requirements-contract">requirements contracts</x-db.term> by Checkbook's
                own contract type (18 October 2026). For these, the <x-db.term slug="registered-amount">registered amount</x-db.term> is the agency's
                estimate of what it will order, not a cap, and the City can and does spend more. An early version of our reconciliation listed 194
                agreements as having "spent above" their amount; every one was a requirements contract, so the list was withdrawn. Instead, the
                <a href="{{ route('research.digital-reform.agreements') }}#requirements-estimates">Master agreements</a> page lists, as information, the
                207 of 678 requirements contracts with spending whose spending ran past their estimate ($5.26B beyond in total; the largest, a CDW
                agreement, $2.64B spent, 4.1 times its $645.3M estimate). One agreement registered at $1, a placeholder rather than an estimate, is left
                out of that ranking.</p>

            <h3>Keeping it current</h3>
            <p>The tracing runs monthly. A full run took over four hours, so agreements that have gone quiet are skipped: those that ended more than two
                years ago, with no payment and no order in the last two fiscal years, 692 of 1,166 (18 October 2026), each still re-checked twice a
                year. The end date alone could not be trusted: 67 agreements that "ended" more than two years ago carry 74,981 orders dated after that,
                because extended terms are not reflected in the published end date.</p>
            <p>433 agreements had no order found at all; 119 of them show spending in Checkbook, $1,079.5M, 7.4% of all master agreements'
                spent-to-date. In a sample of the 40 largest candidate orders for them, 7 belonged to one of these agreements ($190.6M paid) and 32
                were orders Checkbook has no record of. Each monthly run now looks up 600 more of their candidate orders, largest first.</p>
        </section>

        {{-- ============================================================ --}}
        {{-- ⚠ Sources of record: api/modules/vendorids.py, api/enrich_vendor.py, api/enrich_doing_business.py,
             api/build_dos_crosswalk.py, api/build_nycha_vendor_crosswalk.py, api/modules/agencyalias.py, api/routers/oce.py:722-815, 6015-6067,
             api/modules/resellers.py. --}}
        <section class="hb-section hb-prose" id="identity">
            <h2>8. Who a vendor is, and which agency is which</h2>
            <p>No identifier follows a vendor across the City's systems, and agencies are named differently in each. Every connection below is made
                by name, and an ambiguous match is left unlinked rather than guessed.</p>

            <h3>Names are not identifiers</h3>
            <p>48 vendor names in PASSPort belong to more than one supplier id (12 August 2026); joining by name had counted one software contract twice,
                so a page showed 243 licences where there were 242. We link a name to a vendor only when it resolves to exactly one supplier id. The DUNS
                number, a standard business identifier, is empty for every vendor in PASSPort's vendor list. Checkbook names payees, not suppliers: about 11%
                of its 165,540 payees match a PASSPort vendor by name, and a vendor that changed its name appears under the old one (one reseller's orders
                were mostly paid to its former company name).</p>

            <h3>Each vendor source, joined by name</h3>
            <div class="db-table-wrap mb-2">
                <div class="table-responsive">
                <table class="db-table">
                    <thead><tr><th>Source</th><th>How it is joined</th><th>Coverage (date measured)</th></tr></thead>
                    <tbody>
                        <tr><td>PASSPort vendor reports (5)</td><td>Normalized name; the exports carry no supplier id</td>
                            <td>79.6% to 99.5% of rows, by report (27 July 2026)</td></tr>
                        <tr><td>SBS certified businesses</td><td>Normalized name, or the business's "doing business as" name</td>
                            <td>About 6,300 of 11,500 (54%)</td></tr>
                        <tr><td>Doing Business database</td><td>Exact normalized name, plus names the vendor reports using; near-misses held for review</td>
                            <td>5,010 of 10,763 entities (46.6%), plus 66 by other name (27 July 2026)</td></tr>
                        <tr><td>NY Department of State registry</td><td>The registry's own name normalization (below)</td>
                            <td>15,618 of 36,335 vendors (43%, 27 July 2026)</td></tr>
                        <tr><td>NYCHA's Checkbook vendors</td><td>Tiered: reviewed, exact, then similarity of 0.96 or more; 0.86 to 0.96 held for review</td>
                            <td>1,721 exact and 75 by similarity</td></tr>
                    </tbody>
                </table>
                </div>
            </div>
            <p>Two of these needed unusual care. The State registry's names had been normalized with a routine built for <em>addresses</em>, which turns
                "ADAM'S" into "ADAM SOUTH"; a plain match found only 16 vendors, and applying the same routine to our side found 43%. For NYCHA, the
                similarity threshold was raised to 0.96 after unrelated pairs such as "ASR" and "SRA" scored between 0.950 and 0.957.</p>

            <h3>What the vendor sources leave out</h3>
            <p>The PASSPort vendor reports have not been updated since 3 February 2026. The Doing Business database has not refreshed since 21 November
                2025, every start date in it is missing its century, and about 48% of its people rows use role codes that have no published dictionary, so they
                appear on the page as they are given ("Senior manager (MCT)"). The State registry covers the five New York City counties and active entities
                only; 5 vendors match more than one entity there and are left unlinked.</p>

            <h3>Which agency is which</h3>
            <p>On 1 September 2026, 11 of the 46 agency spellings in the contracts data matched no agency: 3,838 contracts worth $23.2B. Automatic fuzzy
                matching would have filed the two largest, $15.4B, under the wrong agencies, so each spelling is resolved by an exact match or a reviewed
                alias. Renamed agencies keep old spellings: 1,381 contracts are filed under the Department of Information Technology and
                Telecommunications, now the Office of Technology and Innovation. Two spellings of one agency are combined before anything is ranked; DCAS
                had appeared as two entries, 1,111 contracts and 1,322, and a chart had understated its share by 36.6% (16 September 2026). In Checkbook,
                every spelling an agency is filed under is gathered first: searching by the agency's name had shown one agency's actual spending as $0
                against $338.8M.</p>
        </section>

        {{-- ============================================================ --}}
        <section class="hb-section hb-prose" id="calculations">
            <h2>9. The calculations</h2>

            <h3>Three kinds of money, never added together</h3>
            <ul>
                <li><strong><x-db.term slug="committed">Committed</x-db.term></strong>: what ordinary contracts obligate, their current amount or, where none
                    is recorded, their award amount, one row per contract (section <a href="#contract-value">5</a>).</li>
                <li><strong><x-db.term slug="registered-amount">Registered amount</x-db.term></strong>: the figure registered for a master agreement, for a
                    <x-db.term slug="requirements-contract">requirements contract</x-db.term> an estimate, not a cap (section <a href="#masters">7</a>). It is
                    never added to committed money.</li>
                <li><strong><x-db.term slug="paid">Paid</x-db.term></strong>: City payments recorded in Checkbook (section <a href="#payments">6</a>); for a
                    master agreement, what was paid on the orders traced to it.</li>
            </ul>
            <p>Where a figure is not known it is left out and the page says so ("not tracked here"), never shown as $0.</p>

            <h3>City spends, one fiscal year</h3>
            <p>To compare products fairly, the <x-db.term slug="city-spends">City spends</x-db.term> figure is what the City paid in the last full
                <x-db.term slug="fiscal-year">fiscal year</x-db.term> (July to June), on a product's own contracts plus the orders under its master
                agreements. All-years paid is shown beside it but is not comparable, because orders are traced only from fiscal year 2016 while a
                contract's own payments go back further.</p>

            <h3>Expiring contracts and renewal flags</h3>
            <p>A contract is <em>expiring</em> when it ends before 2030, or when its term has ended and an unregistered amendment extends it. The renewal
                review flags a contract as non-competitive only when it was awarded by sole source or negotiated acquisition (69 contracts, $632M,
                24 September 2026); a broader rule had flagged 605 of 634. Renewal history is recorded only as words in contract titles ("Renewal #3"), so the
                renewal-chain flag is an estimate, and it says so.</p>
        </section>

        {{-- ============================================================ --}}
        {{-- ⚠ Sources of record: api/routers/budget_revenue.py, api/routers/payroll.py, api/routers/nycha.py:844-847,
             docs/BUDGET-REVENUE.md, docs/data-publisher-improvement-requests.md (Part 1 §6-9). --}}
        <section class="hb-section hb-prose" id="other-feeds">
            <h2>10. Budget, revenue, payroll and NYCHA: adding up Checkbook's other feeds</h2>
            <p>Each of Checkbook's feeds has its own rule for which numbers can be added, and none of them says so.</p>
            <ul>
                <li><strong>Revenue</strong> repeats each line's adopted and modified budget on every detail row beneath it, so a simple sum is about 460 times
                    too high. We take each budget line once and add only the rows of collected revenue; the result matches the City's published figures
                    (adopted about $115.5B and modified about $130.3B in the year we checked).</li>
                <li><strong>NYCHA's spending</strong> repeats each check's amount on every row it is split across, so adding check amounts gives about
                    $1.9 trillion against roughly $6.9B actually spent (about 377 times too high); the amount spent on each row is the figure that adds up.
                    NYCHA's year is the calendar year, not the City's July-to-June fiscal year.</li>
                <li><strong>Payroll</strong> has about 10 million rows a fiscal year and no person identifier, so the pages show payment records and totals,
                    never headcount; its year-to-date gross pay is cumulative and cannot be added, and its annual salary is a rate that is 0 for many titles.</li>
                <li><strong>Budget</strong> pages default to the latest fiscal year that has closed, which only moves forward in October.</li>
                <li>The fiscal year itself is named three different ways across these feeds, and some responses omit it entirely.</li>
                <li>Checkbook's API has no capital domain: capital spending is found by filtering payments to the "Capital Contracts" category, and
                    capital projects come from the Department of City Planning's Capital Projects Database.</li>
            </ul>
            <p>Budget utilization is spent divided by the modified budget, for the same agency, category and year.</p>
        </section>

        {{-- ============================================================ --}}
        {{-- ⚠ Sources of record: api/classify_digital_contracts.py, api/eval_contract_classifier.py, api/build_license_families.py,
             api/build_notice_product_links.py, api/seed/license_product_aliases.csv, docs/LICENSES-METHODOLOGY.md,
             docs/software-licence-data-asks.md. --}}
        <section class="hb-section hb-prose" id="digital">
            <h2>11. The Digital Services analysis: technology and software products</h2>
            <p>The <a href="{{ route('research.digital-reform') }}">Digital Services</a> pages are an <strong>analysis</strong>, marked as such, because the
                City publishes no field saying whether a contract is for technology, what product it buys, or how many seats.</p>

            <h3>Which contracts are technology</h3>
            <p>An AI model reads each contract's title, Checkbook's purpose field (present for about 88% of them), City Record notices and the
                solicitation's commodity code, and records whether the contract is technology, whether it buys a software licence, and the product. The model
                was chosen by measurement: on a 120-contract test set the lighter model agreed with checked labels on 95.8% of technology calls and 97.5% of
                licence calls at $0.00023 a contract, against 97.5% and 96.7% at $0.00378 for the larger one (August 2026). Two things that seemed helpful
                made it worse: given a web search tool, the lighter model answered from memory anyway, and asking for structured output turned off its use of
                sources. Replacing the old rule, a list of technology vendors, raised the scope from 3,343 contracts and $6.5B to 4,397 and $10.6B
                (13 August 2026). Its build-or-buy rating is not tested, and two models agreed on it only 75% of the time, so it is shown only for software
                licences and labelled as AI.</p>

            <h3>Which product a contract buys</h3>
            <p>The model's product names are free text: 948 licence contracts carried 525 different product strings (10 August 2026). They are grouped into
                product lines by automatic normalization plus a reviewed list of merges, and the lines into publishers (the company that makes the product,
                never the reseller), and each publisher is given a purchase class (licence, hosting, support and others) and a function. None of the 948 licences could be traced to a City commodity
                code, against 25% of contracts overall.</p>
            <p>City Record notices that mention a product are found by text search, with two traps: ordinary English word-stemming breaks brand names
                (notices naming Feedly went from 121 to 0), and a short name matches inside other words ("Quest" matched 21,702 notices by substring and 29
                as a whole word). The 3,777 notice links across 430 product lines are context, never evidence of a purchase. Open-source alternatives come from
                the govoss.cat catalogue, where product names differ from the City's (matching on names alone had missed $13.3M of Esri ArcGIS purchases), and an
                alternative is shown only where a person has reviewed the match.</p>

            <h3>Concentration, agreements and marks</h3>
            <p>On the Products page, concentration is the share of last fiscal year's spending held by the largest publishers, the same figure its
                table is ranked by; a publisher is the company that makes the product, not the vendor that sells it. Every value that did not come straight from the City carries a mark:
                <em>Calculated</em> (Databook computed it from City data), <em>AI</em> (model output not reviewed by a person), <em>Reviewed</em> (checked by a
                Databook reviewer) or <em>Volunteer</em>. Only reviewed classifications are presented as findings.</p>
        </section>

        {{-- ============================================================ --}}
        <section class="hb-section hb-prose" id="honest">
            <h2>12. How we keep the figures honest</h2>
            <ul>
                <li><strong>Every City file is fingerprinted and kept.</strong> Each download is hashed before it is read, recorded with its size, time
                    and row count, and archived; for paged sources such as Checkbook, every page is recorded. A figure in a published answer can be traced
                    to the exact bytes the City served.</li>
                <li><strong>Checked against the City's own totals.</strong> Payment years against Checkbook's record counts; contract payments against
                    Checkbook's spent-to-date (section <a href="#payments">6</a>); traced orders against each master agreement's spent-to-date (section
                    <a href="#masters">7</a>).</li>
                <li><strong>A rule per mistake.</strong> Each problem on this page, once found, became an automated test that fails if it comes back, so a
                    fix cannot quietly be undone.</li>
                <li><strong>Missing is not zero.</strong> A figure we cannot measure is labelled as not tracked, with the reason, rather than shown as
                    nothing.</li>
            </ul>
        </section>

        {{-- ============================================================ --}}
        {{-- ⚠ Organized by the sections above (owner, 2026-10-18). Each item: the problem, its measured effect, the change that would remove it.
             The longer, publisher-addressed versions are docs/data-publisher-improvement-requests.md and docs/software-licence-data-asks.md. --}}
        <section class="hb-section hb-prose" id="gaps">
            <h2>13. Where the City's data makes this hard, and what would help</h2>
            <p>Each item is a problem in the City's published data that we had to work around, with its measured effect and the change that would remove
                it, grouped by the sections above. Most would help anyone following City spending, not only Databook. The most valuable single change is the
                first one under master agreements: the agreement's id on every order and payment.</p>

            <h3>Getting the data (section <a href="#source-detail">3</a>)</h3>
            <div class="hb-ask"><p><strong>No way to fetch only what changed.</strong> Checkbook has no change feed, so millions of payment records are fetched
                again every week, and a single payroll year takes about three hours to page through.</p>
                <p><em>What would help:</em> a last-modified date on every record and a way to request changes since a date, or bulk files per fiscal year.</p></div>
            <div class="hb-ask"><p><strong>Silent failures, undocumented limits and blocked access.</strong> Checkbook can return an error inside a normal-looking
                response; its real page size (20,000 rows) had to be found by experiment; its firewall has blocked our server for days at a time; and
                PASSPort refuses our server's IPv4 address.</p>
                <p><em>What would help:</em> errors that are reported as errors, published limits, and a contact and access route for automated users.</p></div>
            <div class="hb-ask"><p><strong>Exports that stop updating without saying so.</strong> PASSPort's five vendor reports have not changed since
                3 February 2026, and the Doing Business database since 21 November 2025, though it is described as monthly.</p>
                <p><em>What would help:</em> an "as of" date on every export, and refresh schedules that hold.</p></div>

            <h3>Connecting the systems (section <a href="#connections">4</a>)</h3>
            <div class="hb-ask"><p><strong>The same contract is written two ways.</strong> PASSPort's ids have dashes and Checkbook's do not, and Checkbook's API
                does not accept the dashed form.</p>
                <p><em>What would help:</em> one canonical contract id, written identically in both systems.</p></div>
            <div class="hb-ask"><p><strong>Solicitations and notices connect only by a partial PIN.</strong> Matching on the full PIN connected 0 of 12,379
                solicitations to their contracts, and about 5 million City Record notices carry no PIN at all.</p>
                <p><em>What would help:</em> the solicitation's id on each contract it produces, and a PIN on every procurement notice.</p></div>

            <h3>What a contract is worth (section <a href="#contract-value">5</a>)</h3>
            <div class="hb-ask"><p><strong>Amendments are rows, with no sequence and no current value.</strong> The file repeats each contract once per amendment,
                and its row id changes on every amendment; 6,317 contracts (15.3%) are published without their original award.</p>
                <p><em>What would help:</em> one row per contract with its current value, a separate amendments table with a sequence number, and the award row
                for every contract.</p></div>
            <div class="hb-ask"><p><strong>Money and dates in display formats.</strong> Reductions are written <code>$(2,354,003.00)</code> (313 rows had been read
                as increases), registered and unregistered amendments are mixed together ($5,634.2M of unregistered money had been counted as committed), and
                dates are month/day/year text.</p>
                <p><em>What would help:</em> signed numeric amounts, a registration status on every row, and ISO dates.</p></div>
            <div class="hb-ask"><p><strong>No id until registration.</strong> 2,546 rows worth $14.5B are agreements still in approval, which cannot be followed
                until they are registered.</p>
                <p><em>What would help:</em> a stable id from the start of a procurement, carried through to the registered contract.</p></div>

            <h3>What counts as a City payment (section <a href="#payments">6</a>)</h3>
            <div class="hb-ask"><p><strong>Subcontractor reports sit inside the payment data.</strong> 199,600 rows that are not City payments look like them;
                counting them made 607 contracts appear overpaid.</p>
                <p><em>What would help:</em> subcontractor payments in their own dataset, or a documented flag on every such row.</p></div>
            <div class="hb-ask"><p><strong>Paging that does not return each record exactly once.</strong> Ordinary paging produced 99,045 to 189,558 duplicate rows a
                year, displacing real payments while leaving totals almost unchanged, and some rows are dated in the future.</p>
                <p><em>What would help:</em> a unique id on every payment row, stable ordering for paging, or bulk files per fiscal year.</p></div>
            <div class="hb-ask"><p><strong>Payment status is not stated.</strong> Some capital contracts' payments come to about 95% of Checkbook's own figure,
                which may be retainage, but nothing in the data says so.</p>
                <p><em>What would help:</em> retainage and other held amounts as their own fields.</p></div>

            <h3>Master agreements (section <a href="#masters">7</a>)</h3>
            <div class="hb-ask"><p><strong>Payments do not say which master agreement they were bought under, and the link cannot be searched.</strong> It exists
                only in each order's own Checkbook record. Finding it took searches of hundreds of thousands of records, and 433 agreements still have no order
                found.</p>
                <p><em>What would help:</em> the master agreement's id on every order and payment, and a searchable parent-contract field in Checkbook's API.
                This one change would replace most of section 7.</p></div>
            <div class="hb-ask"><p><strong>The systems disagree on which agreements exist and what they are worth.</strong> 21 agreements with $262.3M paid are in
                Checkbook but not PASSPort, and one Microsoft agreement is registered at $0 in PASSPort and $357.3M in Checkbook.</p>
                <p><em>What would help:</em> every master agreement in PASSPort, with the same registered amount in both systems.</p></div>
            <div class="hb-ask"><p><strong>The registered amount and the end date do not mean what they appear to.</strong> On 18 October 2026, 804 of 1,166 technology agreements were
                requirements contracts, whose amount is an estimate, and 67 agreements that "ended" years ago carried 74,981 later orders because extended terms
                are not reflected.</p>
                <p><em>What would help:</em> the contract type and the current term on every agreement, and shared PINs replaced by one PIN per agreement.</p></div>

            <h3>Vendors and agencies (section <a href="#identity">8</a>)</h3>
            <div class="hb-ask"><p><strong>No vendor identifier crosses the systems.</strong> 48 names belong to more than one supplier, the DUNS number is empty, the
                five vendor reports carry no supplier id, and only about 11% of Checkbook payees match a PASSPort vendor.</p>
                <p><em>What would help:</em> one populated vendor id (the PASSPort supplier id) on every vendor export, contract and Checkbook payee, and in the
                Doing Business database; and a vendor's former names, linked.</p></div>
            <div class="hb-ask"><p><strong>No agency identifier crosses the systems.</strong> 11 of 46 contract spellings matched no agency ($23.2B), renamed agencies
                keep old names, and one agency's spending showed $0 against $338.8M because Checkbook spells it differently.</p>
                <p><em>What would help:</em> the organization id from the City's own register on every record that names an agency.</p></div>
            <div class="hb-ask"><p><strong>Doing Business is hard to read.</strong> About 48% of its people rows use role codes with no published dictionary, and
                every start date is missing its century.</p>
                <p><em>What would help:</em> the code dictionary and four-digit years.</p></div>

            <h3>Budget, revenue, payroll and NYCHA (section <a href="#other-feeds">10</a>)</h3>
            <div class="hb-ask"><p><strong>Each feed adds up differently, and none says how.</strong> Revenue is about 460 times too high if summed, NYCHA's check
                amounts about 377 times, and the fiscal year is named three ways.</p>
                <p><em>What would help:</em> documentation of which fields can be added, payment-level grain, and one consistent fiscal-year field.</p></div>
            <div class="hb-ask"><p><strong>Payroll cannot count people, and capital has no feed.</strong> Payroll has no person identifier, and Checkbook's API
                has no capital domain.</p>
                <p><em>What would help:</em> a pseudonymous person key in payroll, and a capital domain in Checkbook's API.</p></div>

            <h3>Technology and software (section <a href="#digital">11</a>)</h3>
            <div class="hb-ask"><p><strong>Nothing says what a contract buys.</strong> 948 software licences carry 525 different product names, none reaches a
                commodity code, there is no quantity or unit, and no field says whether a purchase is a licence, hosting or support, so an AI model has to
                infer all of it.</p>
                <p><em>What would help:</em> a product identifier, quantity and unit, purchase type and commodity code on every contract, and a
                technology flag.</p></div>
            <div class="hb-ask"><p><strong>Renewals and use are invisible.</strong> Renewal history exists only as words in titles ("Renewal #3"), and the City
                publishes none of what its own software asset management tools know about licence use.</p>
                <p><em>What would help:</em> renewal lineage as a field, and the output of the City's software asset management.</p></div>

            <p class="mt-4">Questions about any of this, or corrections: <a href="mailto:info@wegov.nyc">info@wegov.nyc</a>.
                Definitions are in the <a href="{{ route('glossary') }}">glossary</a>.</p>
        </section>

            </div>
        </div>
    </div>
</div>
@endsection
