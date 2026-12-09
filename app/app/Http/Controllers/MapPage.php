<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use Illuminate\Http\Request;

/**
 * /map (owner, 2026-11-12; handoffs/MAP-NAV-OPTIONS-2026-11.md, option B): one city map in
 * Databook's own frame, on MapLibre GL, whose every click lands on a Databook page. Signed in
 * only "at this time" (owner): the route is `workspace:person` and the item is in the left
 * menu, which only the signed-in shell draws. /districts stays exactly as it is (owner).
 *
 * Step 1 of B: boundaries, capital projects, address search. Step 2: building footprints,
 * tax lots and the basemap as Databook's own PMTiles (api/modules/maptiles.py), which the page
 * finds through /map-tiles/current.json; without that file it draws on OpenStreetMap's tiles.
 */
class MapPage extends Controller
{
    /**
     * The boundary layers, [code => label]. Each file is /data/{code}.geojson (the files /districts
     * reads, loaded only when switched on); the colours are script.js's `zones`, so a boundary looks
     * the same on both maps. Whether a click opens a Databook page is DistrictName::PAGES's.
     * Boroughs and census tracts joined 2026-11-12 (the 16 map.databook.nyc draws; tracts are the
     * Census Bureau's 2020 TIGER tracts, 2,327).
     */
    public const BOUNDARIES = [
        'bb' => 'Boroughs',
        'cd' => 'Community Districts',
        'cc' => 'City Council Districts',
        'nta' => 'Neighborhoods (NTA)',
        'sd' => 'School Districts',
        'pp' => 'Police Precincts',
        'fb' => 'Fire Battalions',
        'dsny' => 'Sanitation Districts',
        'hc' => 'Health Center Districts',
        'sa' => 'State Assembly Districts',
        'ss' => 'State Senate Districts',
        'nycongress' => 'Congressional Districts',
        'ed' => 'Election Districts',
        'bid' => 'Business Improvement Districts',
        'zipcode' => 'Zip Codes',
        'ct' => 'Census Tracts',
    ];

    /**
     * Whether this viewer may open /map, the route's own rule (`workspace:person`): signed in;
     * with identity off, nobody (that gate refuses every request then: review 2026-11-14 L30). "View on map" links show only when it is true, so
     * none leads a reader to a sign-in wall while the map is signed-in only (owner, 2026-11-12).
     */
    public static function canOpen(?array $me = null): bool
    {
        return config('identity.enabled') && (bool) $me;
    }

    /**
     * "Open in Maps" from a Databook page (owner, 2026-11-20; docs/MAPS-DESIGN.md §2.8): the Maps section's theme map
     * (`$route`, a map.* route), opened on the same thing (`$select`, kind:id, read by DBMapSearch's arrive()), with
     * the way back ("Back to <$fromLabel>", the page the reader is on; the shell shows it only for a path on this site).
     */
    public static function themeHref(string $route, string $select, string $fromLabel, ?array $at = null): string
    {
        $q = ['select' => $select, 'from' => request()->getRequestUri(), 'fromt' => mb_substr(trim($fromLabel), 0, 120)];
        $hash = $at ? sprintf('#%s/%.6f/%.6f', $at[0], $at[1], $at[2]) : '';
        return route($route) . '?' . http_build_query($q) . $hash;
    }

    /** The theme map a district set opens on; any other set opens What's here, the district outlined (?focus=). */
    public const DISTRICT_THEMES = ['pp' => 'map.safety', 'cc' => 'map.council', 'sd' => 'map.schools'];

    /** A district page's "Open in Maps": its theme map with the district selected, or What's here with it outlined. */
    public static function districtHref(string $type, string $id, string $name): string
    {
        if (isset(self::DISTRICT_THEMES[$type]))
            return self::themeHref(self::DISTRICT_THEMES[$type], 'district:' . $type . ':' . $id, $name);
        return self::href([], $type . ':' . $id) . '&' . http_build_query(['from' => request()->getRequestUri(), 'fromt' => mb_substr(trim($name), 0, 120)]);
    }

    /**
     * An organisation's capital projects tab's "Open in Maps" (owner, 2026-11-20): Capital Planning showing only that
     * organisation's projects (`?org=`, the SAME scope its tab's map and table read: /get/capital/geojson?org=), with
     * the way back. The org's name labels the filter; Capital Planning's agency menu can still widen it to all.
     */
    public static function orgCapitalHref(int|string $orgId, string $name): string
    {
        return route('map.capital') . '?' . http_build_query(['org' => (string) $orgId,
            'from' => request()->getRequestUri(), 'fromt' => mb_substr(trim($name), 0, 120)]);
    }

    /** Capital Planning's `?org=`: an organisation id (digits only) or null; anything else is ignored. */
    public static function orgParam(Request $request): ?string
    {
        $v = $request->query('org');
        return is_string($v) && preg_match('/^\d{1,12}$/', $v) ? $v : null;
    }

    /** A /map link: `?layers=` and `?focus=type:id` in the query, the position as MapLibre's hash. */
    public static function href(array $layers = [], ?string $focus = null, ?array $at = null): string
    {
        $q = array_filter(['layers' => implode(',', $layers) ?: null, 'focus' => $focus]);
        $hash = $at ? sprintf('#%s/%.6f/%.6f', $at[0], $at[1], $at[2]) : '';
        return route('map') . ($q ? '?' . http_build_query($q) : '') . $hash;
    }

    /**
     * PLUTO's land use codes on the tax lots (api/modules/maptiles.py stages `landuse` from
     * Databook's PLUTO copy): [code => [label, colour]]. The labels are PLUTO's data
     * dictionary's; the colours are City Planning's land use map convention (yellow homes,
     * red commercial, purple industrial, green open space), so the map reads as the City's do.
     */
    public const LAND_USE = [
        '01' => ['One and two family buildings', '#f4f455'],
        '02' => ['Multi-family walk-up buildings', '#f7d496'],
        '03' => ['Multi-family elevator buildings', '#ff9900'],
        '04' => ['Mixed residential and commercial', '#f7cabf'],
        '05' => ['Commercial and office', '#ea6661'],
        '06' => ['Industrial and manufacturing', '#d36ff4'],
        '07' => ['Transportation and utility', '#dac0e8'],
        '08' => ['Public facilities and institutions', '#5ca2d1'],
        '09' => ['Open space and outdoor recreation', '#8ece7c'],
        '10' => ['Parking facilities', '#bab8b6'],
        '11' => ['Vacant land', '#5f5f60'],
    ];

    /**
     * The heat layers' names (api/modules/maptiles.py HEAT; keys pinned equal by test_map_tiles.py).
     * Each counts per tax lot, and the page says what and as of when: never api2's all-time count.
     */
    public const HEAT = [
        'hpd_open_violations' => 'Open HPD violations',
        'hpd_complaints_12m' => 'HPD complaints, last 12 months',
    ];

    /** Shown when the page opens. */
    public const DEFAULT_ON = ['cd'];

    /**
     * /maps/capital-planning (owner, 2026-11-18): Databook's version of the City's Capital Planning Explorer
     * (capitalplanning.nyc.gov, being decommissioned; its SCA layer froze on the FY2015-19 plan), its own
     * map beside the /maps overview. Step 1: the School Construction Authority's projects by building, on
     * SCA's current files (api/modules/scamap.py), with school districts on. Step 2: every agency's capital
     * projects (the capital spine's /get/capital/geojson), City Planning's facilities and the community
     * boards' budget requests (routers/mapdata.py). Signed in only, as /maps.
     */
    /** City Planning's facility domains as the Capital Planning map lists them, keyed as the api's
     *  routers/mapdata.FACILITY_DOMAINS (test_capital_planning_map.py pins the two equal). */
    public const FACILITY_DOMAINS = [
        'education' => 'Education, child welfare and youth',
        'health' => 'Health and human services',
        'infrastructure' => 'Core infrastructure and transportation',
        'parks' => 'Parks, gardens and historical sites',
        'libraries' => 'Libraries and cultural programs',
        'government' => 'Administration of government',
        'safety' => 'Public safety, emergency services and justice',
    ];

    /** Each domain as the Facilities Database itself spells it (the tiles' `domain`, the counts' rows): the same
     *  pairs as routers/mapdata.py FACILITY_DOMAINS, pinned equal by test_map_shell.py. */
    public const FACILITY_DOMAIN_SOURCE = [
        'education' => 'EDUCATION, CHILD WELFARE, AND YOUTH',
        'health' => 'HEALTH AND HUMAN SERVICES',
        'infrastructure' => 'CORE INFRASTRUCTURE AND TRANSPORTATION',
        'parks' => 'PARKS, GARDENS, AND HISTORICAL SITES',
        'libraries' => 'LIBRARIES AND CULTURAL PROGRAMS',
        'government' => 'ADMINISTRATION OF GOVERNMENT',
        'safety' => 'PUBLIC SAFETY, EMERGENCY SERVICES, AND ADMINISTRATION OF JUSTICE',
    ];

    /**
     * Zoning districts by their kind, as City Planning's maps colour them (ZoLa): residential yellow,
     * commercial red, manufacturing purple, parks green, Battery Park City grey. Keyed by the district's
     * FIRST letter(s) (R6A, C4-2, M1-1, PARK, BPC); the click names the exact district.
     */
    public const ZONING = [
        'R' => ['Residential', '#fff288'],
        'C' => ['Commercial', '#f7887a'],
        'M' => ['Manufacturing', '#e683ff'],
        'PARK' => ['Park', '#78d271'],
        'BPC' => ['Battery Park City', '#bab8b6'],
    ];

    /**
     * FEMA's flood zones in the 2015 Preliminary Flood Insurance Rate Maps, in the City explorer's colours:
     * [zone => [label, colour]]. A and AO are 1%-annual-chance zones like AE, and share its colour.
     */
    public const FLOOD_ZONES = [
        'VE' => ['V zone: 1% annual chance, with waves', '#52abc4'],
        'AE' => ['A zone: 1% annual chance', '#52c4ee'],
        'A' => ['A zone: 1% annual chance', '#52c4ee'],
        'AO' => ['A zone: 1% annual chance', '#52c4ee'],
        '0.2 PCT ANNUAL CHANCE FLOOD HAZARD' => ['Shaded X zone: 0.2% annual chance', '#52ffd7'],
    ];

    /** The housing projects' job types, as the Housing Database names them. */
    public const HOUSING_TYPES = ['New Building' => 'New buildings', 'Alteration' => 'Alterations', 'Demolition' => 'Demolitions'];

    /** The DOB permits' kinds of job, as modules/dobpermits.KINDS names them (its labels, pinned by test_map_shell). */
    public const PERMIT_KINDS = ['nb' => 'New buildings', 'alt' => 'Alterations', 'dm' => 'Demolitions'];
    /** The kinds whose homes are summed and drawn to size, as modules/dobpermits.SUMMED (never an alteration's). */
    public const PERMIT_SUMMED = ['nb', 'dm'];

    /**
     * The transportation group's switches (step 4; the City, the MTA and the Port Authority only, owner
     * 2026-11-18): [switch => [label, its tile layers as group:layer]]. A line and its stations go together.
     */
    public const TRANSIT = [
        'subway' => ['Subway lines and stations (MTA)', 'transit:subway_lines stops:subway_stations'],
        'path' => ['PATH lines and stations (Port Authority)', 'transit:path_lines stops:path_stations'],
        'bus' => ['Bus stops (MTA)', 'stops:bus_stops'],
        'bike' => ['Bike routes (NYC DOT)', 'transit:bike_routes'],
    ];

    /** NYC DOT's bike facility classes, as its bike routes file codes them. */
    public const BIKE_CLASSES = ['I' => 'Protected path', 'II' => 'Bike lane', 'III' => 'Shared street', 'L' => 'Link'];

    /** The "more boundaries" group's layers (api/modules/maptiles.OVERLAYS['admin']), in menu order. */
    public const ADMIN_LAYERS = [
        'puma' => 'Public Use Microdata Areas (PUMAs)',
        'municipal_court' => 'Municipal Court Districts',
        'fire_divisions' => 'Fire Divisions',
        'fire_companies' => 'Fire Companies',
        'school_zones_es' => 'School Zones (elementary)',
        'school_zones_ms' => 'School Zones (middle school)',
        'school_zones_hs' => 'School Zones (high school)',
    ];

    /**
     * City-owned and leased property (DCAS COLP, maptiles.OVERLAYS["property"]): who owns a lot the City uses. The
     * codes are the dataset's `non_city_ownership`; measured 2026-11-19: C 14,894, O 1,525, P 774, M 104, and the
     * 781 lots marked leased (`leased_properties` L) are near-all of P, the privately owned ones.
     */
    // COLP's owner type, as City Planning's COLP ReadMe (June 2022) defines it: C City owned, M Mixed ownership,
    // P Private, O Other/public authority (federal and state owners among them). Confirmed 2026-11-19; a lot's lease
    // is its own field (80 of the 774 private lots carry none), so "private" claims no lease. One lot is coded 'S',
    // which the dictionary does not list: it is drawn, not offered as a filter.
    public const PROPERTY_OWNERS = [
        'C' => 'Owned by the City',
        'P' => 'Privately owned',
        'M' => 'Mixed ownership (the City and others)',
        'O' => 'A public authority, the state or federal government',
    ];

    /** COLP's expanded use categories, largest first (measured 2026-11-19), for the use filter. */
    public const PROPERTY_USES = [
        'CULTURAL & RECREATIONAL USE' => 'Cultural and recreational',
        'PROPERTY WITH NO USE' => 'No current use',
        'MAINTENANCE, STORAGE, & INFRASTRUCTURE USE' => 'Maintenance, storage and infrastructure',
        'EDUCATIONAL USE' => 'Education',
        'PROPERTY WITH RESIDENTIAL USE' => 'Residential',
        'LEASED OUT TO PRIVATE TENANT' => 'Leased out to a private tenant',
        'OFFICE USE' => 'Offices',
        'PUBLIC SAFETY & CRIMINAL JUSTICE USE' => 'Public safety and criminal justice',
        'HEALTH & SOCIAL SERVICES USE' => 'Health and social services',
    ];

    /**
     * /maps/city-facilities (owner, 2026-11-19; docs/MAPS-DESIGN.md §6 row 3): City Planning's Facilities Database
     * as its lead layer (monthly tiles; the filters' counts from /get/map/facilities-counts), with the City's owned
     * and leased property (DCAS COLP) as its own layer and filters.
     */
    public function cityFacilities(Request $request)
    {
        return response()->view('maps.city-facilities', [
            'pagetitle' => 'City Facilities · Maps',
            'map' => true,
            'boundaries' => self::BOUNDARIES,
            'defaultBoundary' => 'cd',
            'boundaryPages' => \App\Custom\DistrictName::PAGES,
            'facilityDomains' => self::FACILITY_DOMAINS,
            'facilitySource' => self::FACILITY_DOMAIN_SOURCE,
            'propertyOwners' => self::PROPERTY_OWNERS,
            'propertyUses' => self::PROPERTY_USES,
            'overlays' => \App\Custom\MapTiles::overlays(),
            'countsUrl' => DatabookAPI::url('/get/map/facilities-counts'),
            'findUrl' => DatabookAPI::url('/get/map/facilities-find'),
            'facilityUrl' => DatabookAPI::url('/get/map/facility/'),
            'namesUrl' => DatabookAPI::url('/get/map/districts/find'),
        ])->header('Cache-Control', 'no-store, private');
    }

    /**
     * /maps/city-council (owner, 2026-11-19; docs/MAPS-DESIGN.md §6 row 4): the 51 council districts coloured by a
     * measure (this year's discretionary funding, the capital programme), each with its member, its money, the
     * community boards inside it and their budget requests, and what residents ask 311. The home for council members
     * and their staff.
     */
    public function cityCouncil(Request $request)
    {
        return response()->view('maps.city-council', [
            'pagetitle' => 'City Council · Maps',
            'map' => true,
            'boundaries' => collect(self::BOUNDARIES)->except('cc')->all(),
            'boundaryPages' => \App\Custom\DistrictName::PAGES,
            // each district's name and page from the one owner of district names (App\\Custom\\DistrictName)
            'ccNames' => collect(range(1, 51))->mapWithKeys(fn ($i) => [(string) $i => \App\Custom\DistrictName::name('cc', $i)])->all(),
            'ccHrefs' => collect(range(1, 51))->mapWithKeys(fn ($i) => [(string) $i => \App\Custom\DistrictName::href('cc', $i)])->all(),
            'councilUrl' => DatabookAPI::url('/get/map/council'),
            'overlapsUrl' => DatabookAPI::url('/get/map/overlaps/cc/'),
            'requestsUrl' => DatabookAPI::url('/get/map/budget-requests/cd/'),
            'requests311Url' => DatabookAPI::url('/get/district-data/cc/'),
            'capitalUrl' => DatabookAPI::url('/get/capital/geojson'),
            'namesUrl' => DatabookAPI::url('/get/map/districts/find'),
        ])->header('Cache-Control', 'no-store, private');
    }

    /** The Housing Database's job statuses, as it spells them (the tiles' `status`), in its own order. */
    public const HOUSING_STATUSES = [
        '1. Filed Application' => 'Filed',
        '2. Approved Application' => 'Approved',
        '3. Permitted for Construction' => 'Permitted',
        '4. Partially Completed Construction' => 'Partly completed',
        '5. Completed Construction' => 'Completed',
        '9. Withdrawn' => 'Withdrawn',
    ];

    /** HPD's homes by income band (the affordable tiles' fields), lowest income first. */
    public const AFFORDABLE_BANDS = [
        'eli' => 'Extremely low income', 'vli' => 'Very low income', 'li' => 'Low income',
        'mod' => 'Moderate income', 'mid' => 'Middle income', 'other' => 'Other (often a superintendent)',
    ];

    /**
     * /maps/housing-development (owner, 2026-11-19; docs/MAPS-DESIGN.md §6 row 6): City Planning's Housing Database
     * (new buildings, alterations and demolitions, with the homes each adds or removes) as its lead layer, and HPD's
     * affordable housing, a building at a time, with its homes by income band; inclusionary housing areas and zoning
     * as context. Every layer is monthly tiles, offered only when the build has it.
     */
    public function housingDevelopment(Request $request)
    {
        return response()->view('maps.housing-development', [
            'pagetitle' => 'Housing & Development · Maps',
            'map' => true,
            'boundaries' => self::BOUNDARIES,
            'defaultBoundary' => 'cd',
            'boundaryPages' => \App\Custom\DistrictName::PAGES,
            'overlays' => \App\Custom\MapTiles::overlays(),
            'housingTypes' => self::HOUSING_TYPES,
            'housingStatuses' => self::HOUSING_STATUSES,
            'housingStatsUrl' => DatabookAPI::url('/get/map/housing/stats'),
            'permitKinds' => self::PERMIT_KINDS,
            'permitSummed' => self::PERMIT_SUMMED,
            'permitStatsUrl' => DatabookAPI::url('/get/map/permits/stats'),
            'affordableBands' => self::AFFORDABLE_BANDS,
            'zoning' => self::ZONING,
            'namesUrl' => DatabookAPI::url('/get/map/districts/find'),
        ])->header('Cache-Control', 'no-store, private');
    }

    /** PLUTO's owner types (its `ownertype`; U: not recorded, which PLUTO says is usually private). */
    public const LOT_OWNERS = [
        'C' => 'The City', 'M' => 'Mixed: City and private', 'O' => 'Another public body', 'P' => 'Private (recorded as such)',
        'X' => 'Fully tax-exempt', 'U' => 'Not recorded (usually private)',
    ];

    /**
     * /maps/buildings-lots (owner, 2026-11-19; docs/MAPS-DESIGN.md §6 row 5): every tax lot, coloured and filtered by
     * what PLUTO says of it (land use, year built, floors, homes, value, owner type, zoning). The lots are monthly
     * tiles from Databook's PLUTO copy (maptiles.OVERLAYS["lotfacts"]); the counts come from the same copy
     * (/get/map/lots/stats), exact for any filter, city-wide or in view.
     */
    public function buildingsLots(Request $request)
    {
        return response()->view('maps.buildings-lots', [
            'pagetitle' => 'Buildings & Lots · Maps',
            'map' => true,
            'boundaries' => self::BOUNDARIES,
            'defaultBoundary' => 'cd',
            'boundaryPages' => \App\Custom\DistrictName::PAGES,
            'overlays' => \App\Custom\MapTiles::overlays(),
            'landUse' => self::LAND_USE,
            'lotOwners' => self::LOT_OWNERS,
            'statsUrl' => DatabookAPI::url('/get/map/lots/stats'),
            // Landlord portfolios (owner, 2026-11-19): a view of this map. Owner names from the PLUTO copy; the
            // portfolio itself is NYCDB's (HPD registrations), the owner page's own payload
            'ownersFindUrl' => DatabookAPI::url('/get/map/owners/find'),
            'ownerLotsUrl' => DatabookAPI::url('/get/map/owners/lots'),
            'ownerUrl' => DatabookAPI::url('/get/owner/'),
            'namesUrl' => DatabookAPI::url('/get/map/districts/find'),
        ])->header('Cache-Control', 'no-store, private');
    }

    /** The school levels the school register names (api modules/schoolregister.LEVELS), as the Schools map's
     *  filter offers them. */
    public const SCHOOL_LEVELS = [
        'Elementary' => 'Elementary',
        'K-8' => 'K-8',
        'Middle' => 'Middle',
        'Secondary (6-12)' => 'Secondary (6-12)',
        'High school' => 'High school',
        'Transfer high school' => 'Transfer high school',
        'K-12' => 'K-12',
        'Special education (District 75)' => 'Special education (District 75)',
        'Early childhood' => 'Early childhood',
    ];

    public function schools(Request $request)
    {
        return response()->view('maps.schools', [
            'pagetitle' => 'Schools · Maps',
            'map' => true,
            'boundaries' => self::BOUNDARIES,
            'defaultBoundary' => 'sd',
            'boundaryPages' => \App\Custom\DistrictName::PAGES,
            'overlays' => \App\Custom\MapTiles::overlays(),
            'schoolLevels' => self::SCHOOL_LEVELS,
            'schoolsUrl' => DatabookAPI::url('/get/map/schools'),
            'activeUrl' => DatabookAPI::url('/get/map/sca/active'),
            'namesUrl' => DatabookAPI::url('/get/map/districts/find'),
        ])->header('Cache-Control', 'no-store, private');
    }

    /** The Public safety map's precinct measures (the payload's keys) and the heat layers' (the tiles' keys). */
    public const SAFETY_MEASURES = ['n' => 'All complaints', 'fel' => 'Felonies', 'mis' => 'Misdemeanors', 'vio' => 'Violations', 'hate' => 'Hate crimes'];
    public const SAFETY_HEAT = [
        'complaints' => ['Complaints', 'exclamation-triangle', ['n' => 'All complaints', 'fel' => 'Felonies', 'mis' => 'Misdemeanors', 'vio' => 'Violations']],
        'arrests' => ['Arrests', 'person-badge', ['n' => 'All arrests', 'fel' => 'Felony arrests', 'mis' => 'Misdemeanor arrests', 'vio' => 'Violation arrests']],
        'shootings' => ['Shootings', 'bullseye', ['n' => 'Shootings']],
        'crashes' => ['Traffic crashes', 'car-front', ['n' => 'Crashes', 'injured' => 'People injured', 'killed' => 'People killed']],
    ];

    public function publicSafety(Request $request)
    {
        $pp = range(1, 123);
        return response()->view('maps.public-safety', [
            'pagetitle' => 'Public Safety · Maps',
            'map' => true,
            'boundaryPages' => \App\Custom\DistrictName::PAGES,
            'overlays' => \App\Custom\MapTiles::overlays(),
            'measures' => self::SAFETY_MEASURES,
            'heat' => self::SAFETY_HEAT,
            // each precinct's name and page from the one owner of district names (as the City Council map's)
            // ("Police Precinct 79": the type's own word, as its page's address says it; name() has no prefix for pp)
            'ppNames' => collect($pp)->mapWithKeys(fn ($i) => [(string) $i => (\App\Custom\DistrictName::defs()['pp']['one'] ?? 'Police Precinct') . ' ' . $i])->all(),
            'ppHrefs' => collect($pp)->mapWithKeys(fn ($i) => [(string) $i => \App\Custom\DistrictName::href('pp', $i)])->all(),
            'precinctsUrl' => DatabookAPI::url('/get/map/safety/precincts'),
            'namesUrl' => DatabookAPI::url('/get/map/districts/find'),
        ])->header('Cache-Control', 'no-store, private');
    }

    /**
     * The Flood & resilience map's scenarios (owner, 2026-11-20; docs/FLOOD-MAP-PLAN.md), named as their publishers
     * name them; the tile layers are api/modules/maptiles.py's (test_flood_map.py pins the two equal).
     */
    public const FLOOD_DECADES = [2030 => '2030s', 2050 => '2050s', 2080 => '2080s', 2100 => '2100s', 2150 => '2150s'];
    public const FLOOD_STORMS = [100 => '100-year storm (1% chance a year)', 500 => '500-year storm (0.2% chance a year)'];
    public const STORMWATER = [
        'moderate' => 'Moderate rain (2.13 in/hr), today’s sea level',
        'moderate2050' => 'Moderate rain (2.13 in/hr), 2050 sea level',
        'extreme2080' => 'Extreme rain (3.66 in/hr), 2080 sea level',
    ];
    /** DEP's fourth scenario: published, but stored in a format open tools cannot read (maptiles.STORMWATER_UNREADABLE). */
    public const STORMWATER_UNREADABLE = 'Limited rain (1.77 in/hr), today’s sea level';
    /** DEP's depth categories (Flooding_Category), in DEP's terms. */
    public const STORMWATER_CATEGORIES = [
        1 => ['Nuisance flooding, 4 inches to 1 foot', '#9ecae1'],
        2 => ['Deep and contiguous flooding, 1 foot or more', '#2171b5'],
        3 => ['Future high tides', '#08306b'],
    ];
    /** Each flood layer's colour, once (no view types one): the floodplains in FEMA's own two blues (FLOOD_ZONES). */
    public const FLOOD_COLOURS = ['fp100' => '#52c4ee', 'fp500' => '#52ffd7', 'tide' => '#1d4e89'];
    /** NYCEM's evacuation zones as its file holds them (1-7 and X; owner, 2026-11-20: shown as published), most at risk first. */
    public const EVAC_ZONES = [
        '1' => '#b30000', '2' => '#e34a33', '3' => '#fc8d59', '4' => '#fdbb84', '5' => '#fdd49e', '6' => '#fef0d9', '7' => '#f7f7f7',
    ];
    /** The Flood Vulnerability Index's six scenarios (MOCEJ's columns). */
    public const FVI_SCENARIOS = [
        'ss_cur' => 'Storm surge, today', 'ss_50s' => 'Storm surge, 2050s', 'ss_80s' => 'Storm surge, 2080s',
        'tid_20s' => 'Tidal flooding, 2020s', 'tid_50s' => 'Tidal flooding, 2050s', 'tid_80s' => 'Tidal flooding, 2080s',
    ];

    /** OMB's flood-resilience ratings the map shows (modules/floodspend.RATINGS), each with what it means. */
    public const FLOOD_RATINGS = [
        'Aligned' => 'OMB rates the whole project as serving flood resilience',
        'Aligned Component' => 'Part of the project serves flood resilience; the amount shown is the whole project’s',
        'Special Projects' => 'OMB’s own grouping of large programmes, rated apart',
    ];

    public function flood(Request $request)
    {
        return response()->view('maps.flood', [
            'pagetitle' => 'Flood & Resilience · Maps',
            'map' => true,
            'boundaryPages' => \App\Custom\DistrictName::PAGES,
            'overlays' => \App\Custom\MapTiles::overlays(),
            'decades' => self::FLOOD_DECADES,
            'storms' => self::FLOOD_STORMS,
            'stormwater' => self::STORMWATER,
            'stormwaterUnreadable' => self::STORMWATER_UNREADABLE,
            'stormwaterCategories' => self::STORMWATER_CATEGORIES,
            'floodColours' => self::FLOOD_COLOURS,
            'floodZones' => self::FLOOD_ZONES,
            'evacZones' => self::EVAC_ZONES,
            'fviScenarios' => self::FVI_SCENARIOS,
            'centresUrl' => DatabookAPI::url('/get/map/flood/centres'),
            'ratings' => self::FLOOD_RATINGS,
            'projectsUrl' => DatabookAPI::url('/get/map/flood/projects'),
            'projectsCsv' => DatabookAPI::url('/get/map/flood/projects?format=csv'),
            'namesUrl' => DatabookAPI::url('/get/map/districts/find'),
        ])->header('Cache-Control', 'no-store, private');
    }

    public function capitalPlanning(Request $request)
    {
        return response()->view('maps.capital-planning', [
            'pagetitle' => 'Capital Planning · Maps',
            'map' => true,   // sub/head loads MapLibre, the basemap and the boundary sets (sub/maplibre)
            'boundaries' => self::BOUNDARIES,
            'defaultBoundary' => 'sd',
            'buildingsUrl' => DatabookAPI::url('/get/map/sca/buildings'),
            'activeUrl' => DatabookAPI::url('/get/map/sca/active'),
            'buildingUrl' => DatabookAPI::url('/get/map/sca/building/'),
            // step 2 (owner, 2026-11-18): every agency's capital projects, facilities, budget requests
            'capitalUrl' => DatabookAPI::url('/get/capital/geojson'),
            'capitalFiltersUrl' => DatabookAPI::url('/get/capital/projects/filters'),
            // arriving from an organisation's capital projects tab: its projects only, its name on the filter
            'capOrg' => self::orgParam($request),
            'capitalGeometryUrl' => DatabookAPI::url('/get/capital/project/'),
            'facilitiesUrl' => DatabookAPI::url('/get/map/facilities/'),
            'facilityUrl' => DatabookAPI::url('/get/map/facility/'),
            // A community board IS its community district (owner, 2026-11-18): its budget requests are part of
            // the Community Districts layer, every request, not the few the register locates
            'districtRequestsUrl' => DatabookAPI::url('/get/map/budget-requests/cd/'),
            // what a click on a boundary calls one shape, and which types have a Databook page
            'boundaryOne' => collect(self::BOUNDARIES)->map(fn ($l, $c) => \App\Custom\DistrictName::defs()[$c]['one'] ?? $l)->all(),
            'boundaryPages' => \App\Custom\DistrictName::PAGES,
            'facilityDomains' => self::FACILITY_DOMAINS,
            // step 3: housing, zoning, planning areas, flood hazards, more boundaries (monthly tiles)
            'overlays' => \App\Custom\MapTiles::overlays(),
            'zoning' => self::ZONING,
            'floodZones' => self::FLOOD_ZONES,
            'housingTypes' => self::HOUSING_TYPES,
            'adminLayers' => self::ADMIN_LAYERS,
            'transit' => self::TRANSIT,
            'bikeClasses' => self::BIKE_CLASSES,
        ])->header('Cache-Control', 'no-store, private');
    }

    public function show(Request $request)
    {
        return response()->view('map', [
            'pagetitle' => "What's here · Maps",   // the default map (owner, 2026-11-19)
            // Each set's id property and name template are district_types.json's (DistrictName::defs).
            'boundaries' => collect(self::BOUNDARIES)->map(fn ($label, $code) => ['label' => $label,
                'page' => in_array($code, \App\Custom\DistrictName::PAGES, true),
                'id' => \App\Custom\DistrictName::defs()[$code]['id'] ?? 'nameCol',
                'name' => \App\Custom\DistrictName::defs()[$code]['name'] ?? '{nameCol}',
                // From when /map names its districts (district_types.json `labelzoom`, the tiles' label minzoom).
                'labelZoom' => \App\Custom\DistrictName::defs()[$code]['labelzoom'] ?? 13])->all(),
            'defaultOn' => self::DEFAULT_ON,
            'landUse' => self::LAND_USE,
            'heat' => self::HEAT,
            'capitalUrl' => DatabookAPI::url('/get/capital/geojson'),
            'stationsUrl' => DatabookAPI::url('/get/map/stations'),
            // What's here (owner, 2026-11-19): the point lookup, districts by name, a building by BIN, a project by ID
            'atUrl' => DatabookAPI::url('/get/map/at'),
            'namesUrl' => DatabookAPI::url('/get/map/districts/find'),
            'buildingUrl' => DatabookAPI::url('/get/building/'),
            'projectUrl' => DatabookAPI::url('/get/capital/project/'),
        ])->header('Cache-Control', 'no-store, private');
    }
}
