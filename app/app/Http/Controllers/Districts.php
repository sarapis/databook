<?php
namespace App\Http\Controllers;

use Illuminate\Http\Request;
use App\Custom\DistDatasets;
use App\Custom\SchoolDatasets;
use App\Custom\Breadcrumbs;
use App\Custom\DatabookAPI;
use App\Custom\Schema;
use App\Custom\SchoolsBuilder;
use Illuminate\Support\Str;


class Districts extends Controller
{
    /**
     * Show districts main view.
     *
     * @return \Illuminate\View\View
     */
    public function main($type=null, $id=null, $dslug=null, $section=null)
    {
		$ds = new DistDatasets();
		if ($type && $id)
		{
			if ($type == 'cd') {
				$res = DatabookAPI::req('/get/orgs/bycd/' . rawurlencode((string) $id));
				$org = ($res && isset($res[0])) ? $res[0] : [];
			} elseif ($type == 'cc') {
				$res = DatabookAPI::req('/get/orgs/bycc/' . rawurlencode((string) $id));
				$org = ($res && isset($res[0])) ? $res[0] : [];
			}
			else
				$org = null;
			$schema = Schema::districtFromFile($type, $id, $org);
			$schema['name'] = $schema['name'] ?? '';
		}
        return view('districts', [
					'type' => $type ?? 'cd',
					'id' => $id ?? null,
					'section' => $section ?? 'council_discretionary_public',
					'breadcrumbs' => Breadcrumbs::districts(),
					'menu' => $ds->menu,
					'slist' => $ds->list,
					'map' => ['cc' => 'inherit', 'cd' => 'inherit', 'nta' => 'inherit', 'sd' => 'inherit'],
					'prjUrl' => DatabookAPI::url('/get/capital/geojson'),
					'schoolsUrl' => route('schoolsGeoJson'),
					'cdAgencyUrl' => DatabookAPI::url('/get/orgs/bycd/@@@'),
					'ccAgencyUrl' => DatabookAPI::url('/get/orgs/bycc/@@@'),
				] + (($type && $id) 
			   ####### seo ########
					? [
						'schema' => $schema,
						'pagetitle' => (string) $schema['name'],
						'snippet' => "NYC Open Data about neighborhood, city council and community districts - {$schema['name']}.",
						'canonicalUrl' => $schema['url'] ?? '',
						// The district's name in its heading, from the server: the page used to leave the
						// heading empty for the citywide map to fill, and a page shown inside a map's
						// expanded panel (?embed=map) draws no map (owner, 2026-11-19)
						'subview' => self::titled(str_replace('<h1></h1>', "<h1>{$schema['name']}</h1>",
							($section == 'projects')
								? $this->projectSectionXHR($type, $id)
								: $this->sectionXHR($type, $id, $section)
						), $type, $id, $schema['name'] ?? ''),
					  ] 
					: [
						'pagetitle' => 'NYC districts: council, community and school',
						#'snippet' => 'NYC Open Data about neighborhood, city council and community districts',
						#'canonicalUrl' => route('districts'),
						'noindex' => true
					  ]
				));
    }


    /**
     * A section's markup with its empty profile heading named: "Community District 302", "City Council District 16",
     * "School District 13" (DistrictName, the one owner of district names), a neighborhood by its own name.
     */
    public static function titled(string $html, string $type, $id, string $schemaName = ''): string
    {
        $name = $type === 'nta' ? (self::ntaName((string) $id) ?: (string) $id) : \App\Custom\DistrictName::name($type, $id);
        return preg_replace('~(<h1\b[^>]*class="[^"]*db-profile-title[^"]*"[^>]*>)\s*(</h1>)~', '$1' . e($name) . '$2', $html, 1);
    }

    /** A neighborhood's own name ("Downtown Brooklyn-DUMBO-Boerum Hill") from its boundary file, keyed by its code. */
    private static function ntaName(string $code): ?string
    {
        $fn = public_path('data/nta.geojson');
        $g = is_readable($fn) ? json_decode((string) file_get_contents($fn), true) : null;
        foreach (($g['features'] ?? []) as $f)
            if ((string) ($f['properties']['nameAlt'] ?? '') === $code)
                return trim((string) ($f['properties']['nameCol'] ?? '')) ?: null;
        return null;
    }

    /**
     * Show district section.
     *
     * @return \Illuminate\View\View
     */
    public function sectionXHR($type, $id, $section)
    {
		$ds = new DistDatasets();
		$details = $ds->get($section, $type);
		if ($details && in_array($details['source'] ?? null, ['opendata', 'census']))
			return $this->liveSectionXHR($ds, $details, $type, $id, $section);
		return $details
			? view('distsection', [
					'breadcrumbs' => Breadcrumbs::districtType($type),
					'type' => $type,
					'id' => $id,
					'section' => $section,
					'slist' => $ds->list,
					'menu' => $ds->menu($type),
					'activeDropDown' => $ds->menuActiveDD($type, $section),
					'url' => DatabookAPI::url("/get/districts/{$type}/" . rawurlencode((string) $id) . "/{$details['table']}?sort={$details['sort'][0]},{$details['sort'][1]}&f={$details['map'][$type]}"),
					'sdStatsUrl' => ($type == 'sd')
						? DatabookAPI::url("/get/schools/sdstats/" . rawurlencode((string) $id))
						: null,
					'dataset' => ($d = DatabookAPI::req('/get/datasets/profile/' . rawurlencode($details['fullname']))) && isset($d[0]) ? $d[0] : null,
					'member' => (($type == 'cc') and ($id <> 'undefined')) ? (($m = DatabookAPI::req("/get/districts/ccmember/" . rawurlencode((string) $id))) && isset($m[0]) ? $m[0] : []) : [],
					'details' => $details,
					'linkedAgencyUrl' => 
						$type == 'cd'
							? DatabookAPI::url("/get/orgs/bycd/" . rawurlencode((string) $id))
							: '',
					'altName' => $type == 'cd' ? $ds->cdAltName[$id] ?? null : null,
					'datasets' => $ds->stats_data_sources(
							DatabookAPI::req('/get/datasets/all'),
							$id, $type,
							(($type == 'sd') 
								? ['scademostats', 'school_register', 'scacapitalprojectschedules', 'demographics']
								: ['council_discretionary_public', 'capitalprojectsdollarscomp',
									'capitalprojectslist', 'capprojectsbudgetsandschedule',
									'capitalprojectscommitments',
									'budgetrequestsregister', 'facilitydb'])
							+ (($type == 'cc') ? [5 => 'ccmembers'] : [])
							+ (($type == 'cd') ? [5 => 'nyccommunityboards'] : []),
						\App\Custom\ProjectsDatasets::rowCounts()
					),
					'tblStatsUrl' => DatabookAPI::url("/get/districts/pstats-records_no/{$type}/" . rawurlencode((string) $id) . "/tblname"),
				])
			: abort(404);
    }


    /**
     * A section read live by the api from a source API — an NYC Open Data tab or
     * the census panel — rather than from a Databook table.
     *
     * ⚠ No `dataset` profile lookup and no sources panel of Databook tables: the
     * data is not in Databook's registry, and listing the capital/facilities
     * sources under a 311 tab would misstate where the rows came from. The
     * citation is the source dataset itself.
     */
    private function liveSectionXHR($ds, $details, $type, $id, $section)
    {
		$enc = rawurlencode($id);
		$isCensus = $details['source'] == 'census';
		return view('distsection', [
			'breadcrumbs' => Breadcrumbs::districtType($type),
			'type' => $type,
			'id' => $id,
			'section' => $section,
			'slist' => $ds->list,
			'menu' => $ds->menu($type),
			'activeDropDown' => $ds->menuActiveDD($type, $section),
			'url' => DatabookAPI::url($isCensus
				? "/get/district-data/{$type}/{$enc}/census"
				: "/get/district-data/{$type}/{$enc}/opendata/{$section}"),
			'sdStatsUrl' => null,
			'dataset' => [
				'Citation URL' => $isCensus
					? 'https://popfactfinder.planning.nyc.gov'
					: "https://data.cityofnewyork.us/d/{$details['socrata']}",
				'Name' => $details['fullname'],
				'Last Updated' => '',
			],
			'member' => (($type == 'cc') and ($id <> 'undefined')) ? (($m = DatabookAPI::req("/get/districts/ccmember/" . rawurlencode((string) $id))) && isset($m[0]) ? $m[0] : []) : [],
			'details' => $details,
			'linkedAgencyUrl' => $type == 'cd' ? DatabookAPI::url("/get/orgs/bycd/" . rawurlencode((string) $id)) : '',
			'altName' => $type == 'cd' ? $ds->cdAltName[$id] ?? null : null,
			'datasets' => [],
			'liveSource' => $details['source'],
			'tblStatsUrl' => DatabookAPI::url("/get/districts/pstats-records_no/{$type}/" . rawurlencode((string) $id) . "/tblname"),
		]);
    }


    /**
     * Show organization capital projects section.
     *
     * @param  int  	$id
     * @return \Illuminate\View\View
     */
    public function projectSectionXHR($type, $id)
    {
		$section = 'projects';
		$ds = new DistDatasets();
		$details = $ds->get($section, $type);
		return $details
			? view('distprojectsection', [
					'breadcrumbs' => Breadcrumbs::districtType($type),
					'type' => $type,
					'id' => $id,
					'section' => $section,
					'slist' => $ds->list,
					'menu' => $ds->menu($type),
					'activeDropDown' => $ds->menuActiveDD($type, $section),
					// ⚠⚠ NOT `/get/districts/{type}/{id}/capitalprojects`. That endpoint
					// joins the RETIRED series to a `capitalprojects_{type}_idx` on
					// PROJECT_ID; the spine's crosswalk is `capital_project_districts`,
					// keyed on (agency_key, fms_id). Verified against the stats
					// endpoint: cc/38 returns 103 rows and /get/capital/stats/cc/38
					// reports 103 projects.
					'url' => DatabookAPI::url("/get/capital/projects/by-district/{$type}/" . rawurlencode($id)),
					'dataset' => ($d = DatabookAPI::req('/get/datasets/profile/' . rawurlencode($details['fullname']))) && isset($d[0]) ? $d[0] : null,
					'details' => $details,
					// ⚠⚠ THE EIGHT RETIRED-SERIES TILES ARE GONE. They hydrated from
					// `/get/districts/pstats-*/…/pubdate` over
					// `capitalprojectsdollarscomp` and multiplied by 1000 because that
					// series is in THOUSANDS. One of them was `Amount Over Budget` —
					// the label this section documents as carrying TWO definitions
					// (every row's difference globally, but only the negative ones per
					// district), which the rebuild DROPS rather than repointing.
					// ⚠ `finStatUrls` is left as an empty array rather than removed:
					// `loadFinStat()` iterates it, and an absent key is an undefined
					// index in Laravel where an empty one is simply zero passes.
					'finStatUrls' => [],
					// The spine's own district-scoped stats — same endpoint the
					// district page's capital counts already use.
					'capital' => DatabookAPI::reqOCE("/get/capital/stats/{$type}/" . rawurlencode($id)) ?: null,
					// ⚠ 'sd' present so this cannot become an undefined index if a
					// school district ever reaches this handler — it has no linked
					// agency, exactly as nta has none.
					'linkedAgencyUrl' => [
						'nta' => '',
						'sd' => '',
						'cd' => DatabookAPI::url("/get/orgs/bycd/" . rawurlencode((string) $id)),
						'cc' => DatabookAPI::url("/get/orgs/bycc/" . rawurlencode((string) $id)),
					][$type],
					'altName' => $type == 'cd' ? $ds->cdAltName[$id] ?? null : null,
					'datasets' => $ds->stats_data_sources(
							DatabookAPI::req('/get/datasets/all'),
							$id, $type,
							(($type == 'sd') 
								? ['scademostats', 'school_register', 'scacapitalprojectschedules']
								: ['council_discretionary_public', 'capitalprojectsdollarscomp',
									'capitalprojectslist', 'capprojectsbudgetsandschedule',
									'capitalprojectscommitments',
									'budgetrequestsregister', 'facilitydb'])
							+ (($type == 'cc') ? [5 => 'ccmembers'] : [])
							+ (($type == 'cd') ? [5 => 'nyccommunityboards'] : []),
						\App\Custom\ProjectsDatasets::rowCounts()
					),
					'tblStatsUrl' => DatabookAPI::url("/get/districts/pstats-records_no/{$type}/" . rawurlencode((string) $id) . "/tblname"),
				])
			: abort(404);
    }
	
	
    /**
     * Show schools main view.
     *
     * @return \Illuminate\View\View
     */
    public function schools()
    {
		#$ds = new DistDatasets();
		$ds = new SchoolDatasets();
		$details = $ds->get('schools');
		$sampleSchool = DatabookAPI::req('/get/schools/K001')[0] ?? [];
        return view('schools', [
					'breadcrumbs' => Breadcrumbs::schools(),
					'pagetitle' => 'NYC Public Schools',
					'map' => ['cc' => 'inherit', 'cd' => 'inherit', 'nta' => 'inherit', 'sd' => 'inherit'],
					'url' => route('schoolsGeoJson'),
					'sdStatsUrl' => DatabookAPI::url('/get/schools/sdstats/all'),
					'details' => $details,
					'datasets' => $ds->stats_data_sources(
							DatabookAPI::req('/get/datasets/all'),
							$sampleSchool, null,
						\App\Custom\ProjectsDatasets::rowCounts()
					)['tbl'],
					'tblStatsUrls' => $ds->stats_data_sources(
							DatabookAPI::req('/get/datasets/all'),
							$sampleSchool,
							true,
						\App\Custom\ProjectsDatasets::rowCounts()
					)['urls'],
				] 
				/*
				+ 
			   ####### seo ########
					[
						'schema' => $schema,
						'pagetitle' => (string) $schema['name'],
						'snippet' => "NYC Open Data about neighborhood, city council and community districts - {$schema['name']}.",
						'canonicalUrl' => $schema['url'] ?? '',
						'subview' => str_replace('<h1></h1>', "<h1>{$schema['name']}</h1>", $this->section($type, $id, $section)),
					]
				*/
				);
    }




    /**
     * Show school profile.
     *
     * @return \Illuminate\View\View
     */
    public function schoolSection($code, $slug, $section)
    {
		$school = DatabookAPI::req('/get/schools/' . rawurlencode((string) $code))[0] ?? [];
		//print_r($school);
		$ds = new SchoolDatasets();
		$details = $ds->get($section);
		// A code no longer in the register keeps a page that says so (owner, 2026-11-30), served 410; only a code
		// Databook never listed is a 404.
		if (!$school && $details) {
			$former = DatabookAPI::req('/get/schools/former/' . rawurlencode((string) $code))[0] ?? null;
			if ($former && !empty($former['name']))
				return response()->view('schoolFormer', ['former' => $former], 410);
		}
		return ($school && $details)
			? view('schoolSection', [
					'code' => $code,
					'slist' => $ds->list,
					'menu' => $ds->menu,
					'activeDropDown' => $ds->menuActiveDD('sd', $section),
					//'url' => DatabookAPI::url("/get/schoolsection/{$details['table']}?sort={$details['sort'][0]},{$details['sort'][1]}"),
					// ⚠ a school with no building (or no tax lot) on record keys on '-', which matches no row: the
					// section says it has none rather than reading a malformed URL
					'url' => DatabookAPI::url('/get/schools/section/' . rawurlencode((string) (($school[$details['DBNkey']] ?? '') ?: '-')) . "/{$details['table']}"),
					'dataset' => DatabookAPI::req('/get/datasets/profile/' . rawurlencode($details['fullname']))[0] ?? null,
					'details' => $details,
					'school' => $school,
					'section' => $section,
					'slug' => $slug,
					'pagetitle' => \App\Custom\TabTitle::parts($school['name'] ?? null, $section === array_key_first($ds->list) ? null : ($ds->list[$section] ?? null), 'School'),
					'breadcrumbs' => Breadcrumbs::schoolSect(
										$school['geo_district'] ?? $school['district'],
										"School District " . ($school['geo_district'] ?? $school['district']),
										$code,
										$school['name'],
										$section,
										$ds->list[$section]
									),								// schoolSect($distId, $distName, $code, $schoolName, $sect, $sectN)
					'datasets' => $ds->stats_data_sources(
							DatabookAPI::req('/get/datasets/all'),
							$school, null,
						\App\Custom\ProjectsDatasets::rowCounts()
					)['tbl'],
					'schoolStatsUrl' => DatabookAPI::url("/get/schools/schoolStats/" . rawurlencode((string) $code)),
					'tblStatsUrls' => $ds->stats_data_sources(
							DatabookAPI::req('/get/datasets/all'),
							$school, null,
						\App\Custom\ProjectsDatasets::rowCounts()
					)['urls'],
					'map' => true,
				])
			: abort(404);
    }


    /**
     * Show school profile.
     *
     * @return \Illuminate\View\View
     */
    public function schoolsGeoJson()
    {
		// /get/schools/all takes ~7s — use reqOCE with 15s timeout instead of
		// the default DatabookAPI::req which times out at 5s and returns false.
		$raw = DatabookAPI::reqOCE('/get/schools/all', 15) ?? [];
		$schools = isset($raw['rows']) && is_array($raw['rows']) ? $raw['rows'] : [];
		return response(json_encode(SchoolsBuilder::schoolsWithGeoJson($schools)), 200)
                  ->header('Content-Type', 'application/json');
    }
	
}