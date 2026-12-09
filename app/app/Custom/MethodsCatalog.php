<?php

namespace App\Custom;

/**
 * The words of the Sources and methods page (/about/methods, owner 2026-10-27): for each
 * section of the site, what it is built from, how it is refreshed, how Databook uses it and
 * what the City's data cannot tell you. No figure is typed here (test_no_view_types_a_measured_figure):
 * every date and dataset id is read live by App\Http\Controllers\Methods.
 *
 * A section's 'tables' are dataset_registry table names (NYC Open Data, refreshed by the daily
 * scheduler); its 'files' are sources outside Open Data, keyed by their /provenance/sources
 * name, each with the name, publisher and address a reader needs.
 */
class MethodsCatalog
{
    /** A City date older than this many days is flagged as not updated in over a year. */
    public const OLD_DAYS = 366;

    public const SECTIONS = [
        'notices' => [
            'title'   => 'Notices',
            'href'    => '/notices/all',   // /notices 301s to News' front page (2026-12-07)
            'summary' => 'Notices come from the City Record, the City\'s official daily publication of public hearings, meetings, contract awards, procurement notices, rule changes and property sales.',
            'refresh' => 'Databook checks the City Record dataset every day and reloads it when the City has added notices.',
            'method'  => 'Notices are sorted into events, hearings, meetings and contract awards by the section the City Record files them under, and linked to the agency that published them.',
            'gaps'    => [
                'A notice is what an agency published that day. If a hearing moves or an award changes, that appears only as a later notice, when the agency publishes one.',
            ],
            'tables'  => ['crol'],
        ],
        'organizations' => [
            'title'   => 'Organizations',
            'href'    => '/organizations/agencies',
            'summary' => 'The list of City agencies, boards, commissions and offices is the City\'s own register of agencies and governance organizations. Leadership and addresses come from the Green Book, the City\'s official directory. An organization\'s tabs gather its records from the other sections.',
            'refresh' => 'The register is checked weekly and the Green Book daily. Each tab is as current as the section it comes from.',
            'method'  => 'Every dataset spells agency names its own way. Databook matches each spelling to one organization in its register, so a profile adds up the same records whatever a dataset calls the agency. Spellings it cannot match go to a reviewer; they are never guessed.',
            'gaps'    => [
                'The Green Book lists positions as of its latest edition; a change in leadership appears once the City updates it.',
                'Many boards and smaller offices publish little data of their own, so their profiles are short.',
            ],
            'tables'  => ['nyc-agencies-and-governance-organizations', 'nycgreenbook', 'agencypmi', 'resourcesmmr', 'govpublist', 'govpubrequired', 'locallaw251', 'opendatareleasetracker', 'publishedwebsitedata', 'facilitydb', 'benefitsapi'],
        ],
        'people' => [
            'title'   => 'People',
            'href'    => '/people',
            'summary' => 'People are City employees as the Civil List publishes them: name, agency, title and salary, one edition a year. Officials\' roles come from the Green Book.',
            'refresh' => 'Databook checks these datasets every day and reloads them when the City publishes a new edition.',
            'gaps'    => [
                'The Civil List is a yearly snapshot: it shows who held a title that year, not changes during the year.',
                'The salary shown is the Civil List\'s salary for the title, not total pay. Overtime and other pay are in the payroll data, which the City publishes separately.',
            ],
            'tables'  => ['civillist', 'civillistactive', 'nycgreenbook', 'payrolldata'],
        ],
        'jobs' => [
            'title'   => 'Jobs and titles',
            'href'    => '/jobs-dashboard',
            'summary' => 'Open jobs come from NYC Jobs, the City\'s job postings. Civil service titles, exams and eligible lists come from the Department of Citywide Administrative Services, joined with the Civil List to show who holds each title and where.',
            'refresh' => 'Databook checks each dataset every day and reloads it when it changes. Each load keeps a copy of the open postings, so a title page can show postings that have since closed.',
            'method'  => 'A title page joins the title list, the Civil List, provisional appointments and exam results on the title code, and works out the time from an exam to its eligible list. Those figures carry the Calculated mark.',
            'gaps'    => [
                'The City\'s title list cuts each title name off after thirty characters, so some names are incomplete. Databook shows them as published.',
                'The title list leaves out the titles of the Department of Education, CUNY and New York City Transit, so those titles have no page here.',
            ],
            'tables'  => ['nycjobs', 'nyccivilservicetitles', 'examschedule', 'provisionals', 'positionschedule', 'll18payanddemo'],
            'files'   => [
                'list_certification' => ['name' => 'Civil service list certifications', 'publisher' => 'NYC Open Data (DCAS)', 'url' => 'https://data.cityofnewyork.us/d/a9md-ynri'],
                'list_terminated'    => ['name' => 'Civil service lists, established and terminated', 'publisher' => 'NYC Open Data (DCAS)', 'url' => 'https://data.cityofnewyork.us/d/qu8g-sxqf'],
            ],
        ],
        'projects' => [
            'title'   => 'Capital Projects',
            'href'    => '/projects',
            'summary' => 'Capital projects (buildings, streets, parks, schools and other long-lived works) come from the City\'s Capital Projects Dashboard, the Capital Commitment Plan, the adopted Capital Budget and the Ten-Year Capital Strategy, with locations from the Capital Projects Database and school projects from the School Construction Authority.',
            'refresh' => 'Databook checks these datasets every day and reloads the ones the City has updated. Most are updated a few times a year, with the City\'s budget and plan cycle.',
            'method'  => 'Each project\'s budget, spending and schedule history is joined across the datasets on the City\'s project id. Some City datasets give money in thousands of dollars; Databook converts them to dollars. Projects are placed in districts from their mapped location.',
            'gaps'    => [
                'The Dashboard covers only the larger projects the City reports on, not every capital commitment.',
                'A project the City has not mapped has no location, so it does not appear on district pages.',
            ],
            'tables'  => ['capprojectsbudgetsandschedule', 'capprojectsbudgetandspend', 'capprojectsbudgetspendhistory', 'capprojectsschedulehistory', 'capitalprojectslist', 'capitalprojectscommitments', 'capitalcommitmentplan', 'capitalbudget', 'capitalstrategy', 'councilcapitalbudget', 'climatebudgeting', 'cpdb_geometry_points', 'cpdb_geometry_polygons'],
            'files'   => [
                'parkscapitaltracker' => ['name' => 'Parks Capital Project Tracker', 'publisher' => 'NYC Open Data (Parks)', 'url' => 'https://data.cityofnewyork.us/d/4hcv-tc5r'],
            ],
        ],
        'schools' => [
            'title'   => 'Schools',
            'href'    => '/schools',
            'summary' => 'Public schools are Databook\'s school register: every school in the Department of Education\'s newest School Quality Reports, placed on its building by DOE\'s Building Space Usage file and at the address City Planning\'s Facilities Database gives it. Each school adds enrollment, demographics, attendance and graduation results, and the School Construction Authority\'s capacity and building plans.',
            'refresh' => 'Databook checks these datasets every day, but several are published once and no longer updated by the City; the table marks them.',
            'gaps'    => [
                'No current City dataset names a school\'s principal or lists its grades, so the school pages show neither.',
                'A school is matched to its Facilities Database address by building and name, because that file has no school code. A few schools (about 1 in 200) have no building in the City\'s current files and so no address or map point.',
                'The register is rebuilt monthly; its sources change once a year (Quality Reports in spring, Building Space Usage in January, the Facilities Database in summer).',
                'Demographic, attendance and graduation figures cover the years the City has published, which stop short of the current year.',
            ],
            'tables'  => ['facilitydb', 'demographics', 'attendance', 'graduationoutcomes', 'guidancecounsellors', 'temphousing', 'dohmhinspections', 'scaenrollmentcapacity', 'scacapitalprojectschedules', 'scaactiveprojects', 'scaaddedprojects', 'scacurrentplan', 'scaschoolprograms', 'scademostats'],
        ],
        'districts' => [
            'title'   => 'Districts',
            'href'    => '/districts',
            'summary' => 'District pages gather what the other sections know about a council district, community district, school district or neighborhood, and add data about the place itself: service requests, inspections, permits, violations and census figures.',
            'refresh' => 'Most district tabs ask NYC Open Data and the Census Bureau directly and keep the answer for a few hours. Building permits, job filings, housing violations and rodent inspections are slower to query, so Databook keeps a copy refreshed every day. The building pages use copies of PLUTO and the building footprints, refreshed monthly.',
            'method'  => 'A record is placed in a district by the district the City recorded on it or by its location. Neighborhood pages use the 2020 neighborhood boundaries.',
            'gaps'    => [
                'Data the City publishes for the 2010 neighborhood boundaries is not shown on neighborhood pages: the 2010 and 2020 boundaries differ, and there is no reliable way to convert between them.',
                'A record with no district or location recorded by the City cannot be placed in a district.',
            ],
            'tables'  => ['ccmembers', 'nyccommunityboards', 'budgetrequestsregister', 'councilstatcases', 'nyccouncildiscretionaryfunding', 'facilitydb'],
            'files'   => [
                'copy:dob-permits'        => ['name' => 'DOB permits (Databook\'s daily copy)', 'publisher' => 'NYC Open Data (Buildings)'],
                'copy:dob-job-filings'    => ['name' => 'DOB job filings (Databook\'s daily copy)', 'publisher' => 'NYC Open Data (Buildings)'],
                'copy:hpd-violations'     => ['name' => 'HPD housing violations (Databook\'s daily copy)', 'publisher' => 'NYC Open Data (Housing Preservation and Development)'],
                'copy:rodent-inspections' => ['name' => 'Rodent inspections (Databook\'s daily copy)', 'publisher' => 'NYC Open Data (Health)'],
                'census:acs'              => ['name' => 'American Community Survey', 'publisher' => 'U.S. Census Bureau, asked when a page is opened', 'url' => 'https://www.census.gov/programs-surveys/acs'],
            ],
        ],
        'procurement' => [
            'title'   => 'Procurement',
            'href'    => '/procurement',
            'summary' => 'Contracts, solicitations and vendors come from PASSPort, the City\'s procurement system, run by the Mayor\'s Office of Contract Services. Payments come from Checkbook NYC, published by the Comptroller. Contract award notices come from the City Record, and certified minority- and women-owned businesses from Small Business Services.',
            'refresh' => 'PASSPort is downloaded every night. Checkbook payments for the current and previous fiscal year are re-fetched every week (earlier years do not change). Master agreements\' orders are traced monthly.',
            'method'  => 'A contract is worth its registered amount, payments are what the City actually paid, and the two are never added together. Vendors and agencies are grouped by identity, never by name.',
            'gaps'    => [
                'Most City payments are not tied to a contract in Checkbook, so a vendor\'s payments and its contracts do not reconcile exactly.',
                'A master agreement\'s registered amount is usually an estimate of need, not a limit and not what was spent.',
            ],
            'more'    => ['How the procurement section is built: the full account', '/procurement/data-sources'],
            'tables'  => ['sbscertifiedbiz', 'crol'],
            'notes'   => ['crol' => 'Contract award notices.'],
            'files'   => [
                'contracts'                => ['name' => 'PASSPort contracts', 'publisher' => 'Mayor\'s Office of Contract Services', 'url' => 'https://passport.cityofnewyork.us'],
                'solicitations'            => ['name' => 'PASSPort solicitations', 'publisher' => 'Mayor\'s Office of Contract Services', 'url' => 'https://passport.cityofnewyork.us'],
                'vendors'                  => ['name' => 'PASSPort vendors', 'publisher' => 'Mayor\'s Office of Contract Services', 'url' => 'https://passport.cityofnewyork.us'],
                'lake:spending'            => ['name' => 'Checkbook NYC spending', 'publisher' => 'Office of the Comptroller', 'url' => 'https://www.checkbooknyc.com', 'note' => 'The date is the newest fiscal year\'s fetch.'],
                'checkbook_contract_value' => ['name' => 'Checkbook NYC contract values', 'publisher' => 'Office of the Comptroller', 'url' => 'https://www.checkbooknyc.com', 'note' => 'For contracts PASSPort publishes without their award.'],
            ],
        ],
        'finances' => [
            'title'   => 'Finances',
            'href'    => '/finances',
            'summary' => 'The budget at each stage (Preliminary, Executive, Adopted), the financial plan and headcount come from the Office of Management and Budget\'s datasets on NYC Open Data. How each year went (modified, committed, spent) and revenue come from Checkbook NYC, published by the Comptroller. Payroll comes from NYC Open Data\'s Citywide Payroll, the same source as each agency\'s Workforce tab.',
            'refresh' => 'Checkbook\'s budget and revenue are rebuilt every week. The Open Data budget datasets are checked every day; the City updates them with each financial plan. The City publishes Citywide Payroll once a year, after the fiscal year closes.',
            'method'  => 'OMB publishes each stage as a complete snapshot of the plan, so Databook reads one publication per figure and never adds stages together; its Adopted stage equals Checkbook\'s adopted budget. Checkbook repeats some revenue lines across many rows; Databook counts each line once before adding up. Agency lists merge an organisation\'s spellings into one row.',
            'gaps'    => [
                'Budget figures change through the year as the City modifies its budget; each page says which plan or year it shows.',
                'OMB\'s budget datasets on NYC Open Data start in fiscal year 2017.',
                'The payroll has no employee ID, so a person is counted once within each agency: someone paid by two agencies counts twice.',
                'Checkbook NYC also publishes the payroll, but files police officers\' and firefighters\' overtime under other pay, so Databook does not use it.',
            ],
            'tables'  => ['expensebudgetonnycopendata', 'expenseplan', 'expenseactualsfunding', 'headcountactualsfunding', 'fteheadcount', 'additionalcostsallocation', 'payrolldata'],
            'files'   => [
                'lake:budget'  => ['name' => 'Checkbook NYC budget', 'publisher' => 'Office of the Comptroller', 'url' => 'https://www.checkbooknyc.com', 'note' => 'Databook does not yet record when it fetched this feed.'],
                'lake:revenue' => ['name' => 'Checkbook NYC revenue', 'publisher' => 'Office of the Comptroller', 'url' => 'https://www.checkbooknyc.com', 'note' => 'Databook does not yet record when it fetched this feed.'],
            ],
        ],
    ];

    /** The Parquet lake domains the sections name ("lake:spending"): /provenance/sources'
     *  "*" leaves them out, so they are asked for by name. */
    public static function lakeDomains(): array
    {
        $out = [];
        foreach (self::SECTIONS as $s)
            foreach (array_keys($s['files'] ?? []) as $k)
                if (str_starts_with($k, 'lake:'))
                    $out[] = $k;
        return array_values(array_unique($out));
    }

    /**
     * One section's rows: its registry tables (skipping any the registry does not list, so a
     * retired table never renders a blank row), then its other sources.
     * @return list<array{name: string, publisher: string, id: ?string, url: ?string, note: ?string, source_updated: ?string, loaded: ?string, old: bool}>
     */
    public static function datasets(array $section, array $registry, array $files): array
    {
        $rows = [];
        foreach ($section['tables'] ?? [] as $t) {
            $r = $registry[$t] ?? null;
            if (!$r || ($r['Status'] ?? '') !== 'Active')
                continue;
            $src = $r['Source Updated'] ?? null;
            $rows[] = [
                'name'           => (string) $r['Name'],
                'publisher'      => 'NYC Open Data',
                'id'             => $r['Dataset ID'] ?? null,
                'url'            => $r['Citation URL'] ?: ($r['Data URL'] ?? null),
                'note'           => $section['notes'][$t] ?? null,
                'source_updated' => $src,
                'loaded'         => self::usDate($r['Last Updated'] ?? null),
                'old'            => self::isOld($src),
            ];
        }
        foreach ($section['files'] ?? [] as $key => $f) {
            $fetched = $files[$key]['fetched_at'] ?? null;
            $rows[] = [
                'name'           => $f['name'],
                'publisher'      => $f['publisher'],
                'id'             => null,
                'url'            => $f['url'] ?? null,
                'note'           => $f['note'] ?? null,
                // These publishers give no "last changed" date of their own; the fetch is the date.
                'source_updated' => null,
                'loaded'         => $fetched ? substr((string) $fetched, 0, 10) : null,
                'old'            => false,
            ];
        }
        return $rows;
    }

    /** The registry's "Last Updated" is MM/DD/YYYY HH24:MI; ISO date or null. */
    private static function usDate(?string $d): ?string
    {
        if (!$d || !preg_match('#^(\d{2})/(\d{2})/(\d{4})#', $d, $m))
            return null;
        return "{$m[3]}-{$m[1]}-{$m[2]}";
    }

    private static function isOld(?string $iso): bool
    {
        if (!$iso || ($t = strtotime($iso)) === false)
            return false;
        return (time() - $t) > self::OLD_DAYS * 86400;
    }
}
