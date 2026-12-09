<?php
Namespace App\Custom;

class TitlesDatasets
{
	public $dd = [
		'positions' => [
			'fullname' => 'Position Schedule',
			'table' => 'positionschedule',
			'hdrs' => ['Publication Date', 'Agency Code', 'Agency Name', 'UA code', 'UA name', 'Agency Name', 'Scheduled Positions', 'Minimum Salary', 'Mean Salary', 'Maximum Salary', 'Total Spent Annually'],
			'flds' => ['"PUBLICATION DATE"', '"AGENCY CODE"', '"AGENCY NAME"', '"UA CODE"', '"UA NAME"', 
						// The api resolves the Position Schedule's agency name to an org (it has no
						// wegov-org-* columns, so reading them rendered "undefined"); an unresolved
						// name stays plain text, never a broken link.
						'function (r) { return r["org_id"] ? `<a href="/o/${r["org_id"]}-${slug(r["org_name"] || "")}">${escHtml(r["org_name"] || r["AGENCY NAME"])}</a>` : escHtml(r["AGENCY NAME"]) }',
						'"POSITIONS"', 
						'function (r) { return toFin(r["MINMUM SALARY"]) }', 
						'function (r) { return toFin(r["MEAN SALARY"]) }', 
						'function (r) { return toFin(r["MAXMUM SALARY"]) }', 
						'function (r) { return toFin(r["ANNUAL RATE"]) }', 
					  ],
			'visible' => [false, false, false, true, true, true, true, true, true, true, true, true],
			'filters' => [0 => null],
			'details' => [],
			'description' => 'Sum of the full-time active positions in a title description published in alphabetical order. The Position Schedule is updated and included in the Departmental Estimates and the Supporting Schedule (updated twice a year). The minimum salary, maximum salary, mean salary and annual rate are to the dollar. This dataset is updated biannually.',
			'script' => '$("#filter-0 option:last-child").attr("selected", true);$("#filter-0 option:last-child").change();',
			'sort' => ['"wegov-org-id"'],
		],
		'jobs' => [
			'fullname' => 'NYC Jobs',
			'table' => 'nycjobs',
			// Agency, Posted on and Posted until (an agency user, 2026-11-14): which agency is hiring
			// and how long the posting is open. "Post Until" is DD-MON-YYYY at source ("28-NOV-2026")
			// and often empty; "Posting Date" and "Posting Updated" are MM/DD/YYYY.
			// One row per open POSTING (a Job ID), never per listing (the api's modules/jobpostings,
			// 2026-11-18): "Posted as" says whether the City lists it externally, internally or both.
			'hdrs' => ['Job ID', 'Title', 'Agency', 'Job Category', 'Posted as', 'Salary From', 'Salary To', 'Posted on', 'Posted until'],
			'flds' => [
					'function (r) { return `<a href="https://cityjobs.nyc.gov/jobs?q=${escHtml(r["Job ID"])}">${escHtml(r["Job ID"])}</a>` }', 
					'"Business Title"', 
					'function (r) { return r["wegov-org-id"] ? `<a href="/o/${r["wegov-org-id"]}-${slug(r["wegov-org-name"] || r["Agency"])}">${escHtml(r["wegov-org-name"] || r["Agency"])}</a>` : escHtml(r["Agency"]) }',
					'"Job Category"', 
					'function (r) { return escHtml(r["Posted as"]) }',
					'function (r) { return toFin(r["Salary Range From"]) }',
					'function (r) { return toFin(r["Salary Range To"]) }',
					'function (r) { return usToDashDate(r["Posting Date"]) }', 
					'function (r) { const m = /^(\\d{1,2})-([A-Za-z]{3})-(\\d{4})$/.exec((r["Post Until"] || "").trim()); if (!m) return ""; const mo = ["JAN","FEB","MAR","APR","MAY","JUN","JUL","AUG","SEP","OCT","NOV","DEC"].indexOf(m[2].toUpperCase()) + 1; return mo ? `<span class="text-nowrap">${escHtml(m[3])}-${escHtml(String(mo).padStart(2, "0"))}-${escHtml(m[1].padStart(2, "0"))}</span>` : r["Post Until"] }',
				], 
			'visible' => [true, true, true, true, true, true, true, true, true],
			'filters' => [2 => null, 3 => null, 4 => null],
			'details' => [
					'# Of Positions' => '# Of Positions',
					'Civil Service Title' => 'Civil Service Title',
					'Title Classification' => 'Title Classification',
					'Title Code No' => 'Title Code No',
					'Level' => 'Level',
					'Full-Time/Part-Time indicator' => 'Full-Time/Part-Time indicator',
					'Career Level' => 'Career Level',
					'Work Location' => 'Work Location',
					'Division/Work Unit' => 'Division/Work Unit',
					'Job Description' => 'Job Description',
					'Minimum Qual Requirements' => 'Minimum Qual Requirements',
					'Preferred Skills' => 'Preferred Skills',
					'Additional Information' => 'Additional Information',
					'To Apply' => 'To Apply',
					'Residency Requirement' => 'Residency Requirement',
					'Posting Updated' => 'Posting Updated',
				],
			'description' => 'This dataset contains current job postings available on the City of New York’s <a href="http://www.nyc.gov/html/careers/html/search/search.shtml"> official jobs site</a>. Internal postings available to city employees and external postings available to the general public are included.',
			'sort' => ['"wegov-org-id"'],
		],
		'employees' => [
			'fullname' => 'Civil List',
			'table' => 'civillist',
			'hdrs' => ['Calendar Year', 'Agency Code', 'Employee Name', 'Agency Name', 'Title Code', 'Pay Class', 'Salary Rate'],
			'flds' => ['"CALENDAR YEAR"', '"AGENCY CODE"', '"EMPLOYEE NAME"', '"AGENCY NAME"', '"TITLE CODE"', '"PAY CLASS"', '"SALARY RATE"'],
			// Agency Name shown (an agency user, 2026-11-14): a title held at several agencies.
			'visible' => [true, false, true, true, false, true, true],
			'filters' => [0 => null, 3 => null],
			'details' => [],
			// Opens on the newest calendar year: the Civil List is one row per person per
			// CALENDAR YEAR, so an unfiltered table counts a person once per year.
			'script' => '$("#filter-0 option:last-child").attr("selected", true);$("#filter-0 option:last-child").change();',
			'description' => 'The Civil List reports the agency code (DPT), first initial and last name (NAME), agency name (ADDRESS), title code (TTL #), pay class (PC), and salary (SAL-RATE) of individuals who were employed by the City of New York at any given time during the indicated year. What each pay class code means is in the <a href="/glossary#pay-class">glossary</a>.',
			'sort' => ['"wegov-org-id"'],
		],
		'candidates' => [
			'fullname' => 'Civil Service List (Active)',
			'table' => 'civillistactive',
			'hdrs' => ['Exam No', 'List No', 'First Name', 'MI', 'Last Name', 'Score', 'Agency', 'Published Date'],
			'flds' => [
				//'"Exam No"', 
				'function (r) { return r["Published Date"] ? `<a href="https://www1.nyc.gov/assets/dcas/downloads/pdf/noes/${escHtml(r["Published Date"].substring(6))}${escHtml(r["Exam No"])}000.pdf" target="_blank">${escHtml(r["Exam No"])}</a>` : escHtml(r["Exam No"])}', 
				'"List No"', '"First Name"', '"MI"', '"Last Name"', 
				//'"Adj. FA"', 
				'function (r) { return escHtml(r["Adj. FA"]) }', 
				'"List Agency Desc"', '"Published Date"'],
			'visible' => [true, true, true, true, true, true, true, true],
			'filters' => [],
			'details' => [
				'Group No' => 'Group No',
				'List Agency Code' => 'List Agency Code',
				'List Div Code' => 'List Div Code',
				'Established Date' => 'Established Date',
				'Anniversary Date' => 'Anniversary Date',
				'Extension Date' => 'Extension Date',
				'Veteran Credit' => 'Veteran Credit',
				'Parent Lgy Credit' => 'Parent Lgy Credit',
				'Sibling Lgy Credit' => 'Sibling Lgy Credit',
				'Residency Credit' => 'Residency Credit',			],
			'description' => 'A Civil Service List consists of all candidates who passed an exam, ranked in score order. An established list is considered active for no less than one year and no more than four years from the date of establishment. For more information visit DCAS’ “Work for the City” webpage at: https://www1.nyc.gov/site/dcas/employment/take-an-exam.page',
			'script' => 'datatable.order([5, "desc"]).draw();',
			'sort' => ['"wegov-org-id"'],
		],

		// DCAS's quarterly report on provisionals (NYC Open Data uxsm-hzx3), derived by
		// api/build_provisionals.py: undated total rows dropped, codes padded, orgs
		// resolved. Opens on the newest report date (test_provisionals.py).
		'provisionals' => [
			'fullname' => 'Charter Mandated Quarterly Report on Provisionals',
			'table' => 'provisionals_by_title',
			'hdrs' => ['Report Date', 'Agency', 'Pure 0-9 mos', 'Pure 10-24 mos', 'Pure 25+ mos', 'Step 0-9 mos', 'Step 10-24 mos', 'Step 25+ mos', 'Total'],
			'flds' => [
				'function (r) { return escHtml(DBDate.date((r["report_date"] || "").substring(0, 10)) || "") }',
				'function (r) { return r["org_id"] ? `<a href="/o/${r["org_id"]}-${slug(r["agency_name"] || "")}/workforce">${escHtml(r["agency_name"])}</a>` : escHtml(r["agency_name"]) }',
				'"pure_0_9"', '"pure_10_24"', '"pure_25"', '"step_0_9"', '"step_10_24"', '"step_25"', '"total"',
			],
			'visible' => [true, true, true, true, true, true, true, true, true],
			'filters' => [0 => null],
			'details' => [],
			'description' => 'People serving provisionally in this title: appointed without having passed its exam. DCAS reports them every quarter by agency, as PURE provisionals and STEP provisionals (serving provisionally in a promotion title), each by months served. The report starts in 2008; this tab opens on the newest report date.',
			'script' => '$("#filter-0 option:last-child").attr("selected", true);$("#filter-0 option:last-child").change();',
			'sort' => ['report_date'],
		],
	];

	public $list = [
		// The title across the City (build_title_rollups; docs/TITLE-EXPLORER-PLAN.md step 3).
		'overview' => 'Overview',
		// DCAS's title specification (the title viewer); the slug stays, so old links still land.
		'description' => 'Specification',
		'positions' => 'Positions',
		'jobs' => 'Job Opportunities',
		'employees' => 'Employees',
		'candidates' => 'Candidates',
		'exams' => 'Exams',
		'provisionals' => 'Provisionals',
	];
	
	// Specification second: what a reader opens after the Overview (2026-10-26 redesign).
	public $menu = [
		'overview',
		'description',
		'positions',
		'jobs',
		'exams',
		'employees',
		'candidates',
		'provisionals',
	];
	
	
	public function menu($type)
	{
		$rr = [];
		foreach ($this->menu as $h=>$vv)
			if (is_array($vv))
			{
				foreach ($vv as $i=>$v)
					if (isset($this->dd[$v]['map'][$type]))
						$rr[$h][$i] = $v;
			} elseif (isset($this->dd[$vv]['map'][$type]))
				$rr[$h] = $vv;
		return $rr;
	}
	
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
		return $dd;
	}
}