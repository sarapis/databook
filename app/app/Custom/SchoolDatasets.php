<?php
Namespace App\Custom;
use Illuminate\Support\Str;
use App\Custom\DatabookAPI;

class SchoolDatasets
{
	public $dd = [
		'schools' => [										# core dataset: the school register (api modules/schoolregister)
			'fullname' => 'Schools',
			'table' => 'school_register',
			'hdrs' => ['School', 'Code', 'DBN', 'School District', 'Managed By', 'Level', 'Address'],
			'visible' => [true, true, true, true, true, true, true],
			'flds' => [
					'function (r) { return `<a href="/s/${escHtml(r.location_code)}-${slug(r.name)}">${escHtml(r.name)}</a>` }',
					'"location_code"', '"dbn"',
					'function (r) { return r.geo_district ? `<a href="/d/sd-${escHtml(r.geo_district)}-school-district-${escHtml(r.geo_district)}/schools">${escHtml(r.geo_district)}</a>` : \'\' }',
					'"managed"', '"level"', '"address"'
				],
			'hide_on_map_open' => '',
			'sort' => ['"name"', '"location_code"'],
			'filters' => [3 => null, 4 => null, 5 => null],
			'description' => 'Every school with a DOE School Quality Report in the newest school year, placed on its building (DOE Building Space Usage) at the Facilities Database\'s address. Rebuilt monthly.',
			'details' => [],
			'map' => ['sd' => 'geo_district'],
			'DBNkey' => 'dbn',
		],

		'attendance' => [								// 255
			'fullname' => '2016-17 - 2020-21 School End-of-Year Attendance and Chronic Absenteeism Data',
			'table' => 'attendance',					// Carto table
			'hdrs' => ['DBN', 'Year', 'Grade', '# Total Days', '# Days Absent', '% Attendance', '# Chronically Absent', '% Chronically Absent'],										// datatables header
			'visible' => [true, true, true, true, true, true, true, true],	// column visibility
			'flds' => ['"DBN"', '"Year"', '"Grade"', '"# Total Days"', '"# Days Absent"', '"% Attendance"', '"# Chronically Absent"', '"% Chronically Absent"'],
																		
			'filters' => [],				// filters - fld no => def value or null if empty
			'details' => [],
			'sort' => ['DBN', 'Year'],
			'DBNkey' => 'dbn',		// dbn: datasets keyed by DBN (26Q495); bldg: by the school's SCA building (K430's may be K805); bbl: by tax lot
		],

		'graduation' => [					// mjm3-8dw8 — docs/GRADUATION-INGEST-PLAN.md
			'fullname' => 'Graduation Results, Cohorts 2012-2019',
			'table' => 'graduationoutcomes',
			'description' => 'Graduation, Regents and dropout outcomes by cohort. Cohorts 2012-2019 are the graduating classes of 2016-2023; a cohort is labelled by the year students entered 9th grade.',
			'hdrs' => ['Cohort Year', 'Cohort', 'Category', '# Total Cohort', '# Grads', '% Grads', '# Advanced Regents', '% Advanced Regents of Cohort', '# Dropout', '% Dropout'],
			'visible' => [true, true, true, true, true, true, true, true, true, true],
			'flds' => ['"Cohort Year"', '"Cohort"', '"Category"',
				'function (r) { return commaThousands( r["# Total Cohort"] ); }',
				'function (r) { return commaThousands( r["# Grads"] ); }',
				'"% Grads"',
				'function (r) { return commaThousands( r["# Advanced Regents"] ); }',
				'"% Advanced Regents of Cohort"',
				'function (r) { return commaThousands( r["# Dropout"] ); }',
				'"% Dropout"'],
			// ⚠ Defaulted, NOT filtered at source: the endpoint returns every
			// cohort definition and every demographic breakdown (avg 587 rows
			// per school, max 686), and the reader can clear these to reach
			// them. '4 year June' is NYC's headline on-time measure.
			'filters' => [1 => null, 2 => null],
			'fltPreselect' => [1 => '4 year June', 2 => 'All Students'],
			// ⚠ Only ~497 of 2,131 schools have a graduating cohort. For the rest
			// this is not missing data — it is a school with no 12th grade.
			'emptyText' => '<div class="db-empty"><div class="db-empty-icon"><i class="bi bi-mortarboard"></i></div><div class="db-empty-title">No graduating cohort</div><div class="db-empty-text">The City publishes graduation outcomes for high schools. This school has no cohort in that data.</div></div>',
			'details' => [],
			'sort' => ['Cohort Year', 'Category'],
			// DBN, because "Geographic Subdivision" holds a DBN at School grain.
			'DBNkey' => 'dbn',
		],

		'enrollment' => [					// 253
			'fullname' => '2017-18 - 2021-22 Demographic Snapshot',
			'table' => 'demographics',
			'hdrs' => ['Year', 'Total', '3K', 'PK', '1', '2', '3', '4', '5', '6', '7', '8', '9', '10', '11', '12'],
			'visible' => [true, true, true, true, true, true, true, true, true, true, true, true, true, true, true, true],
			'flds' => ['"Year"', 
				'function (r) { return commaThousands( r["Total Enrollment"] ); }',
				'"Grade 3K"', '"Grade PK (Half Day & Full Day)"', '"Grade 1"', '"Grade 2"', '"Grade 3"', '"Grade 4"', '"Grade 5"', '"Grade 6"', '"Grade 7"', '"Grade 8"', '"Grade 9"', '"Grade 10"', '"Grade 11"', '"Grade 12"'],
			'filters' => [],
			'details' => [],
			'sort' => ['Year', 'Total Enrollment'],
			'DBNkey' => 'dbn',
		],
		
		'building-enrollment-capacity' => [				// 275
			'fullname' => 'Enrollment Capacity And Utilization Reports - Target by Building',
			'table' => 'scaenrollmentcapacity',
			'description' => 'Enrollment, target capacity and utilization data for every building and schools in those buildings, by building',
			'hdrs' => ['Data As Of', 'Bldg ID', 'Bldg Name', 'Bldg Enroll', 'Target Bldg Cap', 'Target Bldg Util', 'No. of Cluster / Spec Rms Reported +', 'No. of Cluster Rms Needed +'],
			'visible' => [true, true, true, true, true, true, true, true],
			'flds' => ['"Data As Of"', '"Bldg ID"', '"Bldg Name"', '"Bldg Enroll"', '"Target Bldg Cap"', '"Target Bldg Util"', 
						'function (r) { return escHtml(r["No. of Cluster / Spec Rms Reported +"]) }',
						'function (r) { return escHtml(r["No. of Cluster Rms Needed +"]) }',
					   ],
			'filters' => [],
			'details' => [],
			'sort' => ['Bldg ID', 'Data As Of'],
			'DBNkey' => 'bldg',
		],
		
		'organization-enrollment-capacity' => [			// 275 same as previous!!
			'fullname' => 'Enrollment Capacity And Utilization Reports - Target by Building',
			'table' => 'scaenrollmentcapacity',
			'description' => 'Enrollment, target capacity and utilization data for every building and schools in those buildings, by building',
			'hdrs' => ['Data As Of', 'Bldg ID', 'Bldg Name', 'Organization Name', 'Org Enroll', 'Org Target Cap', 'Org Target Util', 'PreK Cap +'],
			'visible' => [true, true, true, true, true, true, true, true],
			'flds' => ['"Data As Of"', '"Bldg ID"', '"Bldg Name"', '"Organization Name"', '"Org Enroll"', '"Org Target Cap"', '"Org Target Util"', '"PreK Cap +"'],
			'filters' => [],
			'details' => [],
			'sort' => ['Bldg ID', 'Data As Of'],
			'DBNkey' => 'bldg',
		],

		'race-ethnicity-gender' => [					// 253
			'fullname' => '2017-18 - 2021-22 Demographic Snapshot',
			'table' => 'demographics',
			'hdrs' => ['DBN', 'Year', '# Female', '% Female', '# Male', '% Male', '# Asian', '% Asian', '# Black', '% Black', '# Hispanic', '% Hispanic', '# Multi-Racial', '% Multi-Racial', '# Native American', '# White', '% White', '# Missing Race/Ethnicity Data', '% Missing Race/Ethnicity Data'],
			'visible' => [true, true, true, true, true, true, true, true, true, true, true, true, true, true, true, true, true, true, true],
			'flds' => ['"DBN"', '"Year"', '"# Female"', '"% Female"', '"# Male"', '"% Male"', '"# Asian"', '"% Asian"', '"# Black"', '"% Black"', '"# Hispanic"', '"% Hispanic"', '"# Multi-Racial"', '"% Multi-Racial"', '"# Native American"', '"# White"', '"% White"', '"# Missing Race/Ethnicity Data"', '"% Missing Race/Ethnicity Data"'],
			'filters' => [],
			'details' => [],
			'sort' => ['DBN', 'Year'],
			'DBNkey' => 'dbn',
		],

		'other-demographics' => [					// 253
			'fullname' => '2017-18 - 2021-22 Demographic Snapshot',
			'table' => 'demographics',
			'hdrs' => ['DBN', 'Year', '# Students with Disabilities', '% Students with Disabilities', '# English Language Learners', '% English Language Learners', '# Poverty', '% Poverty', 'Economic Need Index'],
			'visible' => [true, true, true, true, true, true, true, true, true],
			'flds' => ['"DBN"', '"Year"', '"# Students with Disabilities"', '"% Students with Disabilities"', '"# English Language Learners"', '"% English Language Learners"', '"# Poverty"', '"% Poverty"', '"Economic Need Index"'],
			'filters' => [],
			'details' => [],
			'sort' => ['DBN', 'Year'],
			'DBNkey' => 'dbn',
		],

		'student-housing' => [					// 254
			'fullname' => '2021 Students In Temporary Housing',
			'table' => 'temphousing',
			'hdrs' => ['DBN', '# Total Students', '# Students in Temporary Housing', '% Students in Temporary Housing', '# Students Residing in Shelter', '# Residing in DHS Shelter', '# Residing in Non-DHS Shelter', '# Doubled Up'],
			'visible' => [true, true, true, true, true, true, true, true],
			'flds' => ['"DBN"', '"# Total Students"', '"# Students in Temporary Housing"', '"% Students in Temporary Housing"', '"# Students Residing in Shelter"', '"# Residing in DHS Shelter"', '"# Residing in Non-DHS Shelter"', '"# Doubled Up"'],
			'filters' => [],
			'details' => [],
			'sort' => ['DBN', 'DBN'],
			'DBNkey' => 'dbn',
		],

		'guidance-counsellors' => [					// 252
			'fullname' => 'Guidance Counselors and Social Workers',
			'table' => 'guidancecounsellors',
			'hdrs' => ['Full-time GC', 'Full-Time SW', 'Part-time GC', 'Part-Time SW', 'Bilingual GC', 'Bilingual SW', 'School Psychologist Providing Mandated Counseling'],
			'visible' => [true, true, true, true, true, true, true, true],
			'flds' => ['"Full-time GC"', '"Full-Time SW"', '"Part-time GC"', '"Part-Time SW"', '"Bilingual GC"', '"Bilingual SW"', '"School Psychologist Providing Mandated Counseling"'],
			'filters' => [],
			'details' => [],
			'sort' => ['DBN', 'DBN'],
			'DBNkey' => 'dbn',
		],

		'health-code-violations' => [					// 251
			'fullname' => 'DOHMH School Cafeteria inspections (2020 - Present)',
			'table' => 'dohmhinspections',
			'hdrs' => ['Record ID', 'School Name', 'LastInspection', 'InspectionDate', 'PTET', 'Level', 'Code', 'ViolationDescription'],
			'visible' => [true, true, true, true, true, true, true, true],
			'flds' => ['"Record ID"', '"SchoolName"', '"LastInspection"', '"InspectionDate"', '"PTET"', '"Level"', '"Code"', '"ViolationDescription"'],
			'filters' => [],
			'details' => [],
			'sort' => [],
			'DBNkey' => 'bbl',
		],
		
		'active-projects' => [					// 190
			'fullname' => 'Active Projects Under Construction',
			'table' => 'scaactiveprojects',
			'hdrs' => ['Building ID', 'Data As Of', 'Project Description', 'Construction Award', 'Project type'],
			'visible' => [true, true, true, true, true],
			'flds' => ['"Building ID"', '"Data As Of"', '"Project Description"', 
				'function (r) { return `<span data-content="${toFin(r["Construction Award"])}">${toFin(r["Construction Award"])}</span>` }',
				'"Project type"'],
			'filters' => [],
			'details' => [],
			'sort' => ['Building ID', 'Building ID'],
			'DBNkey' => 'bldg',
		],
		
		'project-schedules' => [					// 258
			'fullname' => 'Capital Project Schedules and Budgets',
			'table' => 'scacapitalprojectschedules',
			'hdrs' => ['Project Building Identifier', 'Project Type', 'Project Description', 'Project Phase Name', 'Project Status Name', 'Project Phase Actual Start Date', 'Project Phase Planned End Date', 'Project Phase Actual End Date', 'Project Budget Amount', 'Final Estimate of Actual Costs Through End of Phase Amount', 'Total Phase Actual Spending Amount'],
			'visible' => [true, true, true, true, true, true, true, true, true, true, true],
			'flds' => ['"Project Building Identifier"', '"Project Type "', '"Project Description"', '"Project Phase Name"', '"Project Status Name"', '"Project Phase Actual Start Date"', '"Project Phase Planned End Date"', '"Project Phase Actual End Date"', 
				'function (r) { return `<span data-content="${toFin(r["Project Budget Amount"])}">${toFin(r["Project Budget Amount"])}</span>` }',
				'function (r) { return `<span data-content="${toFin(r["Final Estimate of Actual Costs Through End of Phase Amount"])}">${toFin(r["Final Estimate of Actual Costs Through End of Phase Amount"])}</span>` }',
				'function (r) { return `<span data-content="${toFin(r["Total Phase Actual Spending Amount"])}">${toFin(r["Total Phase Actual Spending Amount"])}</span>` }',
			],
			'filters' => [],
			'details' => [],
			'sort' => [],
			'DBNkey' => 'bldg',
		],
		
		'programs' => [					// 259
			'fullname' => 'School Based Programs by Borough',
			'table' => 'scaschoolprograms',
			'hdrs' => ['Building ID', 'Project #', 'Description', 'FY', 'Total'],
			'visible' => [true, true, true, true, true],
			'flds' => ['"Building ID"', '"Project #"', '"Description"', '"FY"', 
				'function (r) { return `<span data-content="${toFin(r["Total"].replace(",", ""))}">${toFin(r["Total"].replace(",", ""))}</span>` }',
			],
			'filters' => [],
			'details' => [],
			'sort' => [],
			'DBNkey' => 'bldg',
		],
		
		'current-plan' => [					// 271
			'fullname' => 'Current Plan Programs',
			'table' => 'scacurrentplan',
			'hdrs' => ['Program Name', 'Building ID', 'Constr.Start FY', 'Description'],
			'visible' => [true, true, true, true],
			'flds' => ['"Program Name"', '"Building ID"', 
							'function (r) { return escHtml(r["Constr.Start FY"]) }',
							'"Description"'],
			'filters' => [],
			'details' => [],
			'sort' => ['Building ID', 'Building ID'],
			'DBNkey' => 'bldg',
		],
		
		'added-projects' => [					// 277
			'fullname' => 'Added Projects',
			'table' => 'scaaddedprojects',
			'hdrs' => ['District', 'Bldg ID', 'School', 'Boro', 'Program Category'],
			'visible' => [true, true, true, true, true],
			'flds' => ['"District"', '"Bldg ID"', '"School"', '"Boro"', '"Program Category"'],
			'filters' => [],
			'details' => [],
			'sort' => [],
			'DBNkey' => 'bldg',
		],
		
	];

	public $list = [
		'schools' => 'Schools',
		'attendance' => 'Attendance',
		'graduation' => 'Graduation',
		'enrollment' => 'Enrollment',
		'building-enrollment-capacity' => 'Building',
		'organization-enrollment-capacity' => 'Organization',
		'race-ethnicity-gender' => 'Race/Ethnicity & Gender',
		'other-demographics' => 'Other Demographics',
		'student-housing' => 'Student Housing',
		
		'guidance-counsellors' => 'Guidance Counsellors',
		'health-code-violations' => 'Health Code Violations',
		
		'active-projects' => 'Active Projects Under Construction',
		'project-schedules' => 'Project Schedules',
		'programs' => 'Programs',
		'current-plan' => 'Current Plan',
		'added-projects' => 'Added Projects',
	];
	
	public $menu = [
		'enrollment',
		'attendance',
		'graduation',
		'Capacity' =>
			[
				'building-enrollment-capacity',
				'organization-enrollment-capacity',
			],
		'Demographics' => 
			[
				'race-ethnicity-gender',
				'other-demographics',
				'student-housing',
			],
		'Health' => 
			[
				'guidance-counsellors',
				'health-code-violations',
			],
		'Projects' => 
			[
				'active-projects',
				'project-schedules',
				'programs',
				'current-plan',
				'added-projects',
			],
	];
	
	public function menuActiveDD($sect)
	{
		foreach ($this->menu as $h=>$items)
			if (is_array($items) && (array_search($sect, $items) !== false))
				return $h;
		return '';
	}
	
	public function get($section)
	{
		$dd = $this->dd[strtolower($section)] ?? null;
		if (!$dd)
			return $dd;
		$dd['detFlag'] = $inc = $dd['details'] ?? null ? 1 : 0;
		$flts = [];
		foreach ((array)$dd['filters'] as $i=>$v)
			$flts[$i + $inc] = $v;
		$dd['filters'] = $flts;
		
		$fltDel = [];
		foreach ((array)($dd['fltDelim'] ?? []) as $i=>$v)
			$fltDel[$i + $inc] = $v;
		$dd['fltDelim'] = $fltDel;

		$dd['fltsCols'] = implode(',', array_keys($dd['filters']));
		// ⚠⚠ PRESELECTS COME FROM AN EXPLICIT `fltPreselect`, NEVER FROM A NON-NULL
		// VALUE IN `filters`. This derived them from `filters` when it shipped, which
		// was inert HERE (all 15 other school sections declare null) and would NOT
		// have been in DistDatasets, where `requests` carries a dormant
		// `0 => '2020-07-01'` — deriving there would have pinned the live Requests
		// page to one Publication Date. One mechanism, opted into visibly, in both.
		$pre = [];
		foreach ((array)($dd['fltPreselect'] ?? []) as $i=>$v)
			$pre[$i + $inc] = $v;
		$dd['fltDefaults'] = (object)$pre;
		return $dd;
	}
	
	// ⚠ `$counts` LAST and optional — this signature differs again.
	public function stats_data_sources($dd, $school, $all=false, $counts=null)
	{
		$rr = $uu = $ii = [];
		
		if ($dd)
			foreach ($dd as $d)
				$ii[strtolower(str_replace('.csv', '', $d['Output Path']))] = $d;
		foreach ($dslist ?? array_merge(['schools'], $this->menu) as $k=>$mm)
		{
			if (is_string($mm))
			{
				$k = $this->list[$mm];
				$mm = [$mm];
			}
			foreach ($mm as $m)
			{
				$tbl = $this->dd[$m]['table'];
				// Check if dataset info exists before accessing it
				if (isset($ii[$tbl])) {
					// Check if school array has required keys
					if (!empty($school) && isset($school['location_code']) && isset($school['name'])) {
						$rr[$tbl] = [
							"<a href=\"{$ii[$tbl]['Citation URL']}\" target=\"_blank\" rel=\"nofollow\">{$ii[$tbl]['Name']}</a>",
							'<a href="' . route('schoolSection', ['code' => $school['location_code'], 'slug' => Str::slug($school['name'], '-'), 'section' => $m]) . "\">{$this->list[$m]}</a>",
							$this->dd[$m]['description'] ?? $ii[$tbl]['Descripton'],
							\App\Custom\DateText::date($ii[$tbl]['Last Updated'] ?? null) ?? '',
							\App\Custom\ProjectsDatasets::countCell(str_replace('/', '_', $tbl), $counts),
						];
					} else {
						// Fallback when school data is missing
						$rr[$tbl] = [
							"<a href=\"{$ii[$tbl]['Citation URL']}\" target=\"_blank\" rel=\"nofollow\">{$ii[$tbl]['Name']}</a>",
							$this->list[$m] ?? ucwords(str_replace('-', ' ', $m)),
							$this->dd[$m]['description'] ?? $ii[$tbl]['Descripton'],
							\App\Custom\DateText::date($ii[$tbl]['Last Updated'] ?? null) ?? '',
							\App\Custom\ProjectsDatasets::countCell(str_replace('/', '_', $tbl), $counts),
						];
					}
				} else {
					// Provide fallback data when dataset info is missing
					if (!empty($school) && isset($school['location_code']) && isset($school['name'])) {
						$rr[$tbl] = [
							"Dataset: " . ucwords(str_replace('_', ' ', $tbl)),
							'<a href="' . route('schoolSection', ['code' => $school['location_code'], 'slug' => Str::slug($school['name'], '-'), 'section' => $m]) . "\">{$this->list[$m]}</a>",
							$this->dd[$m]['description'] ?? "No description available",
							"N/A",
							\App\Custom\ProjectsDatasets::countCell(str_replace('/', '_', $tbl), $counts),
						];
					} else {
						$rr[$tbl] = [
							"Dataset: " . ucwords(str_replace('_', ' ', $tbl)),
							$this->list[$m] ?? ucwords(str_replace('-', ' ', $m)),
							$this->dd[$m]['description'] ?? "No description available",
							"N/A",
							\App\Custom\ProjectsDatasets::countCell(str_replace('/', '_', $tbl), $counts),
						];
					}
				}
				// Only set URL if school data is available
				if (!empty($school) && !empty($school[$this->dd[$m]['DBNkey']])) {
					$uu[$tbl] = $all 
							? DatabookAPI::url("/get/schools/pstats-records_no/all/{$tbl}")
							: DatabookAPI::url("/get/schools/pstats-records_no/{$school[$this->dd[$m]['DBNkey']]}/{$tbl}");
				}
			}
		}
		return ['tbl' => $rr, 'urls' => $uu];
	}
}