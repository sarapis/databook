<?php

namespace App\Custom;

/**
 * The site's glossary (/glossary): ONE owner of every term's wording (2026-10-18, owner).
 * A page links a term with <x-db.term slug="…">, which reads the short definition from here,
 * so a definition is never re-typed and never drifts between pages.
 *
 * Each term: 'term' (display name), 'short' (one sentence, the hover text), 'body' (plain
 * text paragraphs), optional 'aka' (other names, including former ones) and 'see' (slugs).
 */
class Glossary
{
    const TERMS = [
        'registered-amount' => [
            'topic' => 'procurement',
            'term'  => 'Registered amount',
            'short' => 'The amount registered for a master agreement. For a requirements contract it is an estimate of need, not a cap, and spending can exceed it.',
            'body'  => [
                'The amount registered for a master agreement with the City: the figure PASSPort and Checkbook NYC record for it. It is not money spent and is never added to money committed or paid.',
                'For a requirements contract, which is most of the City\'s technology master agreements, the registered amount is the agency\'s estimate of what it will order, not a cap. Agencies order what they need under the agreement, each order is approved and registered on its own, and the total can exceed the registered amount.',
                'Until October 2026 Databook called this figure the "authorized limit". That name suggested a cap, which most of these agreements do not have, so it was changed.',
            ],
            'aka'   => ['authorized limit (former name)', 'ceiling'],
            'see'   => ['requirements-contract', 'master-agreement', 'spent-to-date'],
        ],
        'requirements-contract' => [
            'topic' => 'procurement',
            'term'  => 'Requirements contract',
            'short' => 'A contract whose registered amount is the agency\'s estimate of what it will order, not a cap.',
            'body'  => [
                'A contract under which an agency buys goods or services as it needs them, at agreed prices, over a set term. Its registered amount is an estimate of need, not a limit: spending can exceed it, and Checkbook NYC often reports more spent than registered.',
                'Databook names a contract a requirements contract when Checkbook NYC\'s contract type says so (for example "DOITT-REQUIREMENTSCONTRACT(RC)" or "DEPT OF ED-REQUIREMENT CONTRACT").',
            ],
            'see'   => ['registered-amount', 'master-agreement'],
        ],
        'master-agreement' => [
            'topic' => 'procurement',
            'term'  => 'Master agreement',
            'short' => 'An agreement (ids starting MA or MMA) under which agencies place their own orders.',
            'body'  => [
                'An agreement with a vendor under which one or many agencies place their own orders. Its id starts with MA or MMA. Money is paid on the orders, not on the agreement itself, so Databook traces each order back to its agreement to show what was paid through it.',
            ],
            'see'   => ['order', 'registered-amount', 'traced'],
        ],
        'order' => [
            'topic' => 'procurement',
            'term'  => 'Order (delivery, purchase or task order)',
            'short' => 'A purchase placed under a master agreement, with its own id (DO, PO or CTA).',
            'body'  => [
                'A purchase an agency places under a master agreement: a delivery order (id starting DO), a purchase order (PO) or a task order (CTA). Payments are recorded against the order, and Checkbook NYC\'s contract record for the order names the agreement it was placed under.',
            ],
            'aka'   => ['delivery order', 'purchase order', 'task order'],
            'see'   => ['master-agreement', 'traced'],
        ],
        'traced' => [
            'topic' => 'procurement',
            'term'  => 'Traced, measured and partly traced',
            'short' => 'How completely Databook has matched an agreement\'s orders to the money Checkbook reports spent through it.',
            'body'  => [
                'Traced: Databook found the agreement\'s orders through Checkbook NYC\'s contract records, which name each order\'s parent agreement.',
                'Measured: the payments on those orders reach at least 80% of what Checkbook reports spent through the agreement. Partly traced: they reach less. Not tracked here: Databook has not found the agreement\'s orders, which says nothing about whether money was spent.',
            ],
            'see'   => ['order', 'spent-to-date', 'paid'],
        ],
        'paid' => [
            'topic' => 'procurement',
            'term'  => 'Paid',
            'short' => 'City payments recorded in Checkbook NYC.',
            'body'  => [
                'Payments the City made, as recorded in Checkbook NYC. Payments a prime vendor reports passing on to its sub-vendors are not counted again (see sub-vendor payment).',
            ],
            'see'   => ['sub-vendor-payment', 'committed', 'city-spends'],
        ],
        'committed' => [
            'topic' => 'procurement',
            'term'  => 'Committed',
            'short' => 'The value of an ordinary contract: its current amount, or its award amount when no current amount is recorded.',
            'body'  => [
                'The value of an ordinary (non-master) contract: its current amount, or its award amount when no current amount is recorded. It is not money paid, and a master agreement\'s registered amount is never added to it.',
            ],
            'see'   => ['paid', 'registered-amount'],
        ],
        'city-spends' => [
            'topic' => 'procurement',
            'term'  => 'City spends (fiscal year)',
            'short' => 'What the City paid for a product in the last full fiscal year, on its own contracts and on orders under its master agreements.',
            'body'  => [
                'What the City paid for a product in the last full fiscal year: payments on the product\'s own contracts plus payments on orders placed under its master agreements. It is the one figure that compares products fairly, because it uses the same window for all of them.',
            ],
            'see'   => ['paid', 'fiscal-year', 'order'],
        ],
        'spent-to-date' => [
            'topic' => 'procurement',
            'term'  => 'Spent to date (Checkbook)',
            'short' => 'Checkbook NYC\'s own cumulative figure of money spent under a contract or agreement.',
            'body'  => [
                'Checkbook NYC\'s own running total of money spent under a contract or agreement. Databook compares it with the payments it traces, and states both.',
            ],
            'see'   => ['traced', 'checkbook'],
        ],
        'sub-vendor-payment' => [
            'topic' => 'procurement',
            'term'  => 'Sub-vendor payment',
            'short' => 'Money a prime vendor reports passing on to a sub-vendor: part of what the City paid the prime, never added again.',
            'body'  => [
                'Checkbook NYC lists payments a prime vendor reports making to its sub-vendors. That money is already inside what the City paid the prime, so Databook shows it beside paid figures, labelled, and never adds it to them.',
            ],
            'see'   => ['paid'],
        ],
        'fiscal-year' => [
            'topic' => 'sources',
            'term'  => 'Fiscal year (FY)',
            'short' => 'New York City\'s year, July 1 to June 30, named for the year it ends.',
            'body'  => [
                'New York City\'s budget and spending year runs from July 1 to June 30 and is named for the calendar year it ends in: FY2026 is July 1, 2025 to June 30, 2026.',
            ],
        ],
        'pin' => [
            'topic' => 'procurement',
            'term'  => 'PIN',
            'short' => 'A procurement identification number, shared by a solicitation\'s contracts and often by the orders placed under them.',
            'body'  => [
                'A procurement identification number. A master agreement\'s orders often carry its PIN, but not always, and some PINs are shared by many agreements, so Databook uses the PIN together with the vendor and Checkbook\'s parent-agreement link.',
            ],
            'see'   => ['order', 'traced'],
        ],
        'checkbook' => [
            'topic' => 'sources',
            'term'  => 'Checkbook NYC',
            'short' => 'The New York City Comptroller\'s public record of City spending and contracts.',
            'body'  => [
                'The New York City Comptroller\'s public site and data feed of City payments, contracts, budget and revenue. Databook reads its payments, its contract records (including which agreement each order was placed under) and its spent-to-date figures.',
            ],
            'see'   => ['passport', 'spent-to-date'],
        ],
        'passport' => [
            'topic' => 'sources',
            'term'  => 'PASSPort',
            'short' => 'The City\'s procurement system, run by the Mayor\'s Office of Contract Services.',
            'body'  => [
                'The City\'s procurement system, run by the Mayor\'s Office of Contract Services (MOCS): solicitations, awards, contracts and their amendments, and vendors. Some agreements, such as many Department of Education ones and older citywide agreements, are in Checkbook NYC but not in PASSPort.',
            ],
            'see'   => ['checkbook'],
        ],
        'provenance-marks' => [
            'topic' => 'sources',
            'term'  => 'Calculated, AI, Reviewed and Volunteer marks',
            'short' => 'Marks on any value that is not straight from the City: how it was made, and by whom.',
            'body'  => [
                'A value straight from City data carries no mark. Calculated: Databook computed it from City data. AI: a model produced it and no person has reviewed it. Reviewed: a Databook reviewer checked it. Volunteer: a volunteer contributed it.',
            ],
            'aka'   => ['Calculated', 'AI', 'Reviewed', 'Volunteer'],
        ],

        // ---- Budget (Checkbook NYC's budget and revenue feeds, as the Budget pages read them) ----
        'adopted-budget' => [
            'topic' => 'budget',
            'term'  => 'Adopted budget',
            'short' => 'The budget the City Council adopted for a fiscal year, before any change during the year.',
            'body'  => [
                'The expense (or revenue) budget as adopted for a fiscal year, before the modifications made during the year. Databook reads it from Checkbook NYC\'s budget feed, by agency and expense category.',
            ],
            'see'   => ['modified-budget', 'fiscal-year'],
        ],
        'modified-budget' => [
            'topic' => 'budget',
            'term'  => 'Modified budget',
            'short' => 'The current budget: the adopted budget plus every change made during the year.',
            'body'  => [
                'The adopted budget as modified during the fiscal year, so the current figure. It is the denominator of utilization on the Budget page.',
            ],
            'see'   => ['adopted-budget', 'budget-utilization'],
        ],
        'budget-committed' => [
            'topic' => 'budget',
            'term'  => 'Committed (budget)',
            'short' => 'Checkbook NYC\'s committed amount against an expense budget line: money set aside for spending.',
            'body'  => [
                'On the Budget pages, Checkbook NYC\'s committed figure for an expense budget line. It is a budget measure and is not the same as a contract\'s committed value on the procurement pages.',
            ],
            'see'   => ['committed', 'budget-spent'],
        ],
        'budget-spent' => [
            'topic' => 'budget',
            'term'  => 'Spent (budget)',
            'short' => 'Checkbook NYC\'s cash expense against an expense budget line.',
            'body'  => [
                'On the Budget pages, spent is Checkbook NYC\'s cash expense for the budget line in the fiscal year.',
            ],
            'see'   => ['budget-utilization', 'paid'],
        ],
        'budget-utilization' => [
            'topic' => 'budget',
            'term'  => 'Utilization',
            'short' => 'Spent as a share of the modified budget.',
            'body'  => [
                'Spent divided by the modified budget, for the same agency, category and fiscal year. Calculated by Databook from Checkbook NYC\'s figures.',
            ],
            'see'   => ['budget-spent', 'modified-budget'],
        ],
        'recognized-revenue' => [
            'topic' => 'budget',
            'term'  => 'Recognized revenue',
            'short' => 'Revenue the City has recorded as received for a fiscal year, set against its revenue budget.',
            'body'  => [
                'Checkbook NYC\'s recognized revenue for a revenue budget line. The Revenue page compares it with the adopted and modified revenue budget.',
            ],
            'see'   => ['adopted-budget', 'modified-budget'],
        ],

        // ---- The expense budget as OMB publishes it (the Finances budget explorer, 2026-10-27) ----
        'budget-stage' => [
            'topic' => 'budget',
            'term'  => 'Preliminary, Executive and Adopted budget',
            'short' => 'The three stages at which the City publishes its expense budget for a fiscal year.',
            'body'  => [
                'The Mayor publishes a Preliminary budget for the next fiscal year in January (sometimes February) and an Executive budget in April or May. The City Council adopts the budget in June. Each is a complete snapshot of the plan at that stage, so the three are compared with each other, never added together.',
                'Databook reads them from the Office of Management and Budget\'s Expense Budget on NYC Open Data. The Adopted stage is the same figure as Checkbook NYC\'s adopted budget.',
            ],
            'aka'   => ['Preliminary budget', 'Executive budget'],
            'see'   => ['adopted-budget', 'personal-services', 'financial-plan'],
        ],
        'personal-services' => [
            'topic' => 'budget',
            'term'  => 'Personal services (PS)',
            'short' => 'The part of an agency\'s budget that pays its employees: salaries, overtime and other pay.',
            'body'  => [
                'Personal services are an agency\'s spending on its own staff. Fringe benefits such as health insurance and pensions are budgeted centrally rather than in each agency\'s budget, so an agency\'s PS is mostly salaries.',
            ],
            'aka'   => ['PS'],
            'see'   => ['otps', 'budgeted-position'],
        ],
        'otps' => [
            'topic' => 'budget',
            'term'  => 'Other than personal services (OTPS)',
            'short' => 'Everything else an agency\'s budget pays for: contracts, supplies, equipment, rent.',
            'body'  => [
                'Other than personal services is the part of an agency\'s budget that does not pay its own staff, such as contracted services, supplies, equipment and leases.',
            ],
            'aka'   => ['OTPS'],
            'see'   => ['personal-services'],
        ],
        'budgeted-position' => [
            'topic' => 'budget',
            'term'  => 'Budgeted position',
            'short' => 'A full-time job the budget funds, filled or not.',
            'body'  => [
                'The number of full-time positions an agency\'s budget funds at a stage. A budgeted position may be vacant, so this is not the number of people employed. "Per budgeted position" divides personal services by these positions.',
            ],
            'see'   => ['personal-services', 'position-schedule'],
        ],
        'financial-plan' => [
            'topic' => 'budget',
            'term'  => 'Financial plan',
            'short' => 'OMB\'s plan for the current year and the four years after it.',
            'body'  => [
                'With each Executive budget, the Office of Management and Budget publishes a financial plan for each agency: the current year\'s budget and forecast, and estimates for the following four years, for personal services and other than personal services, by source of funds. Amounts are published in thousands of dollars.',
            ],
            'see'   => ['budget-stage'],
        ],
        'unit-of-appropriation' => [
            'topic' => 'budget',
            'term'  => 'Unit of appropriation',
            'short' => 'The level at which the City Council appropriates an agency\'s budget.',
            'body'  => [
                'The Council adopts each agency\'s budget in units of appropriation, each holding either personal services or other than personal services for a program or part of the agency. Money moves between them only with Council approval.',
            ],
            'aka'   => ['U/A'],
            'see'   => ['personal-services', 'otps'],
        ],

        // ---- Capital projects. ⚠ Each measure's definition is the PUBLISHER'S, quoted verbatim
        // from api/modules/capitalmoney.py (test_glossary_capital_terms_quote_the_publisher). ----
        'capital-money-measures' => [
            'topic' => 'capital',
            'term'  => 'Capital money measures',
            'short' => 'Six separate figures for a capital project, not stages of one pot: they do not sum or nest.',
            'body'  => [
                'These are six separate measures, not stages of one pot, and they do not sum or nest. They cover different windows — committed funding is what was committed within the current plan period, while spent is cumulative over the project\'s whole life — and each is published for a different set of projects, shown beside it. Citywide, adopted funding is more than twice planned commitments and committed is a third of spent. Subtracting one from another does not give an amount outstanding.',
            ],
            'aka'   => ['planned commitments, adopted, allocated, committed, spent, paid'],
            'see'   => ['planned-commitments', 'capital-projects-database', 'capital-commitment-plan'],
        ],
        'planned-commitments' => [
            'topic' => 'capital',
            'term'  => 'Planned commitments',
            'short' => 'The sum of the planned commitments funding a capital project in the current Capital Commitment Plan.',
            'body'  => [
                'The sum of the individual planned commitments funding this project in the current Capital Commitment Plan. One project is funded by many commitments. (NYC Department of City Planning, Capital Projects Database.)',
            ],
            'see'   => ['capital-money-measures', 'capital-commitment-plan'],
        ],
        'capital-commitment-plan' => [
            'topic' => 'capital',
            'term'  => 'Capital Commitment Plan',
            'short' => 'The Office of Management and Budget\'s plan scheduling agencies\' capital spending, published three times a year.',
            'body'  => [
                'Published by the Mayor\'s Office of Management and Budget three times a year, with the Preliminary, Executive and Adopted budgets. It schedules agency capital spending; its commitments make funding available to projects.',
            ],
            'see'   => ['planned-commitments', 'capital-budget-line'],
        ],
        'capital-projects-database' => [
            'topic' => 'capital',
            'term'  => 'Capital Projects Database (CPDB)',
            'short' => 'The Department of City Planning\'s dataset of capital projects, their money measures and locations.',
            'body'  => [
                'Published by the NYC Department of City Planning. In its own words: the Capital Projects Database is not a project or financial management system, and its budgetary information may be incomplete. Databook reads its money measures and its project locations.',
            ],
            'aka'   => ['CPDB'],
            'see'   => ['capital-money-measures'],
        ],
        // The school project tiles (/schools, a district's schools, a school's profile, the
        // home page's Schools card) count and sum ONE set: modules/schoolfigures.projects_sql.
        'school-capital-project' => [
            'topic' => 'capital',
            'term'  => 'School capital project',
            'short' => 'A School Construction Authority project at a school building, counted once however many phases it has.',
            'body'  => [
                'A capital project the New York City School Construction Authority (SCA) schedules at a school building: a new school or an addition, or a repair or upgrade such as a boiler, a roof or accessibility work. Databook counts the projects in the SCA\'s Capital Project Schedules and Budgets in every status (not started, in progress and complete), once each however many phases they have.',
                'The projects budget is the sum of their phase budgets, for the projects that have a dollar budget: many list a funding programme in place of an amount, and those are counted but add nothing to the budget. Spent is the actual spending to date across every phase. The projects under construction now come from a second SCA list, Active Projects Under Construction.',
            ],
            'aka'   => ['SCA project'],
        ],
        'capital-budget-line' => [
            'topic' => 'capital',
            'term'  => 'Budget line (capital)',
            'short' => 'The line of the capital budget a project is funded through, such as HW-0001.',
            'body'  => [
                'An agency code and a number naming a line of the City\'s capital budget. One project can be funded through several lines. The City\'s sources punctuate the same line differently (AG 0001, AG0001, AG-0001), so Databook normalises them before joining.',
            ],
            'see'   => ['capital-commitment-plan'],
        ],

        // ---- Civil service (the City's titles, its position schedule and the Civil List) ----
        'civil-list' => [
            'topic' => 'civil-service',
            'term'  => 'Civil List',
            'short' => 'The City\'s yearly list of its employees by name, agency and civil service title.',
            'body'  => [
                'Published each calendar year. Databook reads it by calendar year, and uses it to tell whether anyone holds a civil service title.',
            ],
            'see'   => ['civil-service-title', 'title-in-use', 'pay-class'],
        ],
        'pay-class' => [
            'topic' => 'civil-service',
            'term'  => 'Pay class',
            'short' => 'A one-letter code on the Civil List for how a person is paid: full or part time, the kind of worker, and whether the rate is yearly, daily or hourly.',
            'body'  => [
                'The Civil List gives each person a salary rate with no unit. The pay class says what the rate is: a yearly salary, a prorated yearly salary for part-time work, a daily rate or an hourly rate.',
                'The City publishes no dictionary for these codes. The legend below was contributed on the Civil Service Reform site and carries the Volunteer mark.',
            ],
            'aka'   => ['PC', 'pay status code'],
            'see'   => ['civil-list'],
            // Rendered under the entry from App\Custom\PayClass, the codes' one owner.
            'legend' => 'partials.pay-class-legend',
        ],
        'civil-service-title' => [
            'topic' => 'civil-service',
            'term'  => 'Civil service title and title code',
            'short' => 'A job classification in the City\'s civil service, identified by a five-character title code.',
            'body'  => [
                'Each title has a code of five characters. The position schedule drops leading zeros, so Databook pads codes to five characters before matching. The titles list omits some Department of Education, CUNY and transit codes.',
            ],
            'aka'   => ['title code'],
            'see'   => ['position-schedule', 'civil-list', 'title-in-use'],
        ],
        'position-schedule' => [
            'topic' => 'civil-service',
            'term'  => 'Position schedule',
            'short' => 'The City\'s published list of scheduled positions, by agency and title.',
            'body'  => [
                'The positions the City schedules under each civil service title. A title with positions scheduled under it is in use.',
            ],
            'see'   => ['civil-service-title', 'title-in-use'],
        ],
        'eligible-list' => [
            'topic' => 'civil-service',
            'term'  => 'Eligible list',
            'short' => 'The ranked list of candidates an exam produces for a title.',
            'body'  => [
                'An active eligible list means an exam has produced candidates for the title.',
            ],
            'aka'   => ['active list', 'exam list'],
            'see'   => ['title-in-use'],
        ],
        // The exam words /jobs-exams uses (reports 20 and 21, 2026-12-01: "NOE" and the sets were unexplained).
        'notice-of-examination' => [
            'topic' => 'civil-service',
            'term'  => 'Notice of Examination (NOE)',
            'short' => 'DCAS\'s official notice for one civil service exam: who may apply, the minimum qualifications, the fee, the application dates and how the test is given.',
            'body'  => [
                'The Department of Citywide Administrative Services (DCAS) publishes a Notice of Examination, often shortened to NOE, for every exam it gives. It is the exam\'s rule book: read it before applying. Databook links each exam to its notice, a PDF on nyc.gov.',
            ],
            'aka'   => ['NOE', 'exam notice'],
            'see'   => ['open-competitive-exam', 'promotion-exam', 'eligible-list'],
        ],
        'open-competitive-exam' => [
            'topic' => 'civil-service',
            'term'  => 'Open competitive exam',
            'short' => 'A civil service exam open to the public: anyone who meets its minimum qualifications may apply, whether or not they work for the City.',
            'body'  => [
                'DCAS\'s exam schedule marks each exam open competitive or promotion. An open competitive exam produces an eligible list from which agencies hire for the title.',
            ],
            'see'   => ['promotion-exam', 'notice-of-examination', 'eligible-list'],
        ],
        'promotion-exam' => [
            'topic' => 'civil-service',
            'term'  => 'Promotion exam',
            'short' => 'A civil service exam open only to current City employees who hold a qualifying title, to move up to a higher title. The public cannot take it.',
            'body'  => [
                'Who qualifies (which titles, and for how long) is set by the exam\'s Notice of Examination. A promotion exam produces its own eligible list for the higher title.',
            ],
            'see'   => ['open-competitive-exam', 'notice-of-examination', 'eligible-list'],
        ],
        'title-in-use' => [
            'topic' => 'civil-service',
            'term'  => 'Title in use, dormant title',
            'short' => 'A title is in use if positions are scheduled under it or someone on the Civil List holds it; dormant if neither, and no active list.',
            'body'  => [
                'A title is in use if positions are scheduled under it or someone on the Civil List holds it. A dormant title has no positions, no one on the Civil List and no active eligible list. Calculated by Databook from the City\'s titles, its position schedule and the Civil List.',
            ],
            'see'   => ['position-schedule', 'civil-list', 'eligible-list'],
        ],

        // ---- Districts and places ----
        'community-district' => [
            'topic' => 'places',
            'term'  => 'Community district',
            'short' => 'One of the City\'s 59 community districts, each served by a community board.',
            'body'  => [
                'New York City is divided into 59 community districts, each with its own community board. Databook\'s district pages show what the City publishes for each.',
            ],
            'see'   => ['council-district', 'nta'],
        ],
        'council-district' => [
            'topic' => 'places',
            'term'  => 'Council district',
            'short' => 'One of the 51 districts that each elect a member of the City Council.',
            'body'  => [
                'New York City has 51 council districts, each represented by one City Council member.',
            ],
            'see'   => ['community-district'],
        ],
        'nta' => [
            'topic' => 'places',
            'term'  => 'Neighborhood (NTA)',
            'short' => 'A Neighborhood Tabulation Area: the Department of City Planning\'s neighborhood boundaries, 2020 edition.',
            'body'  => [
                'Neighborhood Tabulation Areas are drawn by the Department of City Planning from census tracts. Databook\'s neighborhood pages use the 2020 edition. Data published on the 2010 boundaries is not mapped onto them, because the boundaries differ.',
            ],
            'aka'   => ['Neighborhood Tabulation Area'],
            'see'   => ['community-district'],
        ],
        'bbl' => [
            'topic' => 'places',
            'term'  => 'BBL and BIN',
            'short' => 'BBL: a tax lot\'s borough, block and lot number. BIN: a building\'s identification number.',
            'body'  => [
                'A BBL names one tax lot by borough, block and lot; a BIN names one building. A lot can hold several buildings, so the building pages key on the BIN and an owner\'s portfolio on the lots.',
            ],
            'aka'   => ['borough-block-lot', 'building identification number'],
            'see'   => ['pluto'],
        ],
        'pluto' => [
            'topic' => 'places',
            'term'  => 'PLUTO',
            'short' => 'The Department of City Planning\'s record of every tax lot: zoning, ownership, building size.',
            'body'  => [
                'The Primary Land Use Tax Lot Output, published by the Department of City Planning. Where a building has no PLUTO entry, its lot, zoning and ownership details are missing on Databook.',
            ],
            'see'   => ['bbl'],
        ],
    ];

    /** The page's sections, in order: every term's 'topic' is one of these keys. */
    const TOPICS = [
        'procurement'   => 'Procurement and spending',
        'budget'        => 'Budget and revenue',
        'capital'       => 'Capital projects',
        'civil-service' => 'Civil service',
        'places'        => 'Districts and places',
        'sources'       => 'Sources, years and marks',
    ];

    /** One term, or null when the slug is unknown. */
    public static function get(string $slug): ?array
    {
        return self::TERMS[$slug] ?? null;
    }

    /** The term's place on the glossary page. */
    public static function href(string $slug): string
    {
        return route('glossary') . '#' . $slug;
    }

    /** [topic key => [slug => term]], in TOPICS order, each alphabetical. */
    public static function byTopic(): array
    {
        $out = array_fill_keys(array_keys(self::TOPICS), []);
        foreach (self::sorted() as $slug => $t) {
            $out[$t['topic'] ?? 'sources'][$slug] = $t;
        }
        return array_filter($out);
    }

    /**
     * The whole glossary as markdown (/glossary.md): the open MCP's resource://databook/glossary
     * reads it, so an AI agent gets this class's wording, never a copy. One `### term` per entry,
     * under its topic's `## ` heading, with its link, other names, definition and see-also.
     * `$page` is the glossary page's URL (the controller passes route('glossary')).
     */
    public static function markdown(string $page): string
    {
        $out = ["# Databook glossary", "",
                "What Databook's terms mean, as {$page} defines them. One wording per term: every page uses it.", ""];
        foreach (self::byTopic() as $topic => $terms) {
            $out[] = '## ' . (self::TOPICS[$topic] ?? $topic);
            $out[] = '';
            foreach ($terms as $slug => $t) {
                $out[] = '### ' . $t['term'];
                $out[] = '';
                $out[] = "Link: {$page}#{$slug}";
                if (!empty($t['aka']))
                    $out[] = 'Also called: ' . implode('; ', $t['aka']);
                $out[] = '';
                $out[] = $t['short'];
                foreach ($t['body'] as $para) {
                    $out[] = '';
                    $out[] = $para;
                }
                if (!empty($t['see'])) {
                    $names = array_map(fn ($s) => self::TERMS[$s]['term'] ?? $s, $t['see']);
                    $out[] = '';
                    $out[] = 'See also: ' . implode('; ', $names);
                }
                $out[] = '';
            }
        }
        return implode("\n", $out);
    }

    /** Every term, alphabetical by display name. */
    public static function sorted(): array
    {
        $t = self::TERMS;
        uasort($t, fn ($a, $b) => strcasecmp($a['term'], $b['term']));
        return $t;
    }
}
