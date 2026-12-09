@extends('layout')

@section('head')
	<meta name="description" content="{{ $snippet }}" />
	<style>
		.wf-table-wrap { overflow-x: auto; }
		.wf-table td.num, .wf-table th.num { text-align: right; font-variant-numeric: tabular-nums; }
		.wf-note { color: var(--db-text-muted); font-size: var(--db-text-sm); }
		.wf-chart { position: relative; height: 260px; }
		.wf-section { margin-top: var(--db-space-5); }
		.eepc-audit { border-top: 1px solid var(--db-border); padding: var(--db-space-2) 0; }
		.eepc-text summary, .eepc-more summary { cursor: pointer; }
		.eepc-text-body { max-height: 24rem; overflow-y: auto; margin-top: 4px; padding: var(--db-space-1); border: 1px solid var(--db-border); border-radius: var(--db-radius-sm, 4px); }
	</style>
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
	@include('sub.orgheader', ['active' => $section])

{{--
    The Workforce tab (handoff 2026-10-19 §7 A2). Every figure is from
    /get/orgs/workforce/{id} (api: build_org_workforce + Local Law 18), passed by
    Organizations::orgWorkforce; this view formats and computes nothing. Payroll
    figures are CALCULATED by Databook from City data, so they carry the mark; the
    Civil List and LL18 counts are sums of City rows and are labelled as such.
    test_org_workforce.py.
--}}
@php
	$avail = is_array($wf) && ($wf['available'] ?? false);
	$fys = $avail ? ($wf['fiscal_years'] ?? []) : [];
	$latest = $fys ? end($fys) : null;
	// Years whose records the City published without agency names: matched to this
	// organization by Databook, through each record's payroll number (build_org_workforce).
	$byNumber = array_values(array_map(fn ($r) => $r['fiscal_year'], array_filter($fys, fn ($r) => ($r['named_by_number'] ?? 0) > 0)));
	$titles = $avail ? ($wf['titles'] ?? []) : [];
	$cl = $avail ? ($wf['civil_list'] ?? []) : [];
	$clLatest = $cl ? end($cl) : null;
	$demo = $avail ? ($wf['demographics'] ?? null) : null;
	$lens = $avail ? ($wf['civil_service_titles'] ?? null) : null;
	$n = fn ($v) => $v === null ? '—' : number_format((float) $v);
	$money = fn ($v) => \App\Custom\Money::short($v, '—');
	$fyLabel = fn ($fy) => 'FY' . $fy . ' (July ' . ($fy - 1) . ' – June ' . $fy . ')';
	$demoHref = route('orgSection', ['id' => $id, 'orgslug' => $orgslug, 'section' => 'demographics']);
	$payrollHref = route('orgSection', ['id' => $id, 'orgslug' => $orgslug, 'section' => 'payroll']);
	$clHref = route('orgSection', ['id' => $id, 'orgslug' => $orgslug, 'section' => 'civil-list']);
@endphp

<div class="inner_container">
	<div class="container py-3">
		<h2 class="mb-1">Workforce</h2>
		<p class="wf-note mb-3">Who works here and how that changes, from three City datasets:
			<a href="https://data.cityofnewyork.us/d/k397-673e" rel="nofollow">Citywide Payroll</a> (by fiscal year),
			the <a href="{{ $clHref }}">Civil List</a> (by calendar year) and the
			<a href="{{ $demoHref }}">Local Law 18 pay and demographics report</a>.</p>

		@if (!is_array($wf))
			<div class="db-alert db-alert-warning"><div class="db-alert-body">The workforce figures could not be loaded just now. Try again in a minute.</div></div>
		@elseif (!$avail)
			<div class="db-alert db-alert-info"><div class="db-alert-body">The workforce figures have not been built yet.</div></div>
		@else
			@if ($latest)
				<x-db.stat-grid>
					<x-db.stat label="People paid" :sub="$fyLabel($latest['fiscal_year'])">{{ $n($latest['people']) }} <x-db.provenance-mark tier="derived"><dl><dt>How</dt><dd>People with at least one Citywide Payroll record at this organization in the fiscal year.</dd><dt>A person</dt><dd>The payroll has no employee ID, so a person is a first name, middle initial, last name and agency start date at this organization.</dd>@if (in_array($latest['fiscal_year'], $byNumber))<dt>Agency</dt><dd>The City published this year's payroll without agency names: its records are matched to this organization by their payroll number.</dd>@endif</dl></x-db.provenance-mark></x-db.stat>
					<x-db.stat label="Started at this agency" :sub="'agency start date in FY' . $latest['fiscal_year']">{{ $n($latest['starts']) }} <x-db.provenance-mark tier="derived"><dl><dt>How</dt><dd>People paid in the fiscal year whose agency start date falls inside it (July to June). A transfer from another agency starts here too: this is not a count of City hires.</dd><dt>A person</dt><dd>The payroll has no employee ID, so a person is a first name, middle initial, last name and agency start date at this organization.</dd>@if (in_array($latest['fiscal_year'], $byNumber))<dt>Agency</dt><dd>The City published this year's payroll without agency names: its records are matched to this organization by their payroll number.</dd>@endif</dl></x-db.provenance-mark></x-db.stat>
					<x-db.stat label="Left (Ceased on June 30)" :sub="'FY' . $latest['fiscal_year']">{{ $n($latest['ceased']) }} <x-db.provenance-mark tier="derived"><dl><dt>How</dt><dd>People paid in the fiscal year whose leave status on June 30 is Ceased, the payroll's own word for having left.</dd><dt>A person</dt><dd>The payroll has no employee ID, so a person is a first name, middle initial, last name and agency start date at this organization.</dd>@if (in_array($latest['fiscal_year'], $byNumber))<dt>Agency</dt><dd>The City published this year's payroll without agency names: its records are matched to this organization by their payroll number.</dd>@endif</dl></x-db.provenance-mark></x-db.stat>
					<x-db.stat label="Regular gross paid" :sub="'FY' . $latest['fiscal_year'] . ', before overtime'">{{ $money($latest['gross']) }} <x-db.provenance-mark tier="derived"><dl><dt>How</dt><dd>The sum of Regular Gross Paid over this organization's payroll records in the fiscal year. Overtime and other pay are separate columns in the table below.</dd>@if (in_array($latest['fiscal_year'], $byNumber))<dt>Agency</dt><dd>The City published this year's payroll without agency names: its records are matched to this organization by their payroll number.</dd>@endif</dl></x-db.provenance-mark></x-db.stat>
					@if ($clLatest)
						<x-db.stat label="On the Civil List" :sub="'calendar year ' . $clLatest['calendar_year']">{{ $n($clLatest['people']) }}</x-db.stat>
					@endif
				</x-db.stat-grid>

				<section class="wf-section" id="by-year">
					<h3>By fiscal year</h3>
					<div class="wf-chart"><canvas id="wf-chart" aria-label="People paid, starts and separations by fiscal year" role="img"></canvas></div>
					<div class="wf-table-wrap mt-3">
						<table class="table db-table wf-table">
							<thead><tr><th>Fiscal year</th><th class="num">People paid</th><th class="num">Started</th><th class="num">Left</th><th class="num">Regular gross</th><th class="num">Overtime</th><th class="num">Other pay</th></tr></thead>
							<tbody>
							@foreach (array_reverse($fys) as $r)
								<tr><td>FY{{ $r['fiscal_year'] }}@if (in_array($r['fiscal_year'], $byNumber)) <x-db.provenance-mark tier="derived"><dl><dt>How</dt><dd>The City published this year's payroll without agency names. Databook filed each record under the agency its payroll number, the City's code for the paying agency, named in the newest earlier year that had one.</dd></dl></x-db.provenance-mark>@endif</td><td class="num">{{ $n($r['people']) }}</td><td class="num">{{ $n($r['starts']) }}</td><td class="num">{{ $n($r['ceased']) }}</td>
									<td class="num">{{ $money($r['gross']) }}</td><td class="num">{{ $money($r['ot']) }}</td><td class="num">{{ $money($r['other']) }}</td></tr>
							@endforeach
							</tbody>
						</table>
					</div>
					<p class="wf-note">The payroll has no employee ID, so a person is a name plus agency start date at this organization.
						<strong>Started</strong> counts people whose agency start date falls in the fiscal year: a transfer from another agency starts here too.
						<strong>Left</strong> counts people whose status on June 30 was Ceased. See every record on the <a href="{{ $payrollHref }}">Payroll tab</a>.</p>
					@if ($byNumber)
						<p class="wf-note">The City published the payroll for FY{{ implode(', FY', $byNumber) }} without agency names, so those years' records are matched to this organization by their payroll number. <x-db.provenance-mark tier="derived" /></p>
					@endif
				</section>
			@else
				<x-db.empty title="No payroll records map to this organization." />
			@endif

			@if ($titles)
				<section class="wf-section" id="titles">
					<h3>Most-held titles, FY{{ $titles[0]['fiscal_year'] }}</h3>
					<div class="wf-table-wrap">
						<table class="table db-table wf-table">
							<thead><tr><th class="num">#</th><th>Title</th><th class="num">People paid</th><th class="num">Median annual base salary</th><th class="num">Regular gross paid</th></tr></thead>
							<tbody>
							@foreach ($titles as $t)
								<tr><td class="num">{{ $t['rank'] }}</td><td>{{ $t['title'] }}</td><td class="num">{{ $n($t['people']) }}</td>
									<td class="num">@if ($t['median_annual_base'] !== null){{ $money($t['median_annual_base']) }}@else<span class="wf-note">paid by the day or hour</span>@endif</td>
									<td class="num">{{ $money($t['gross']) }}</td></tr>
							@endforeach
							</tbody>
						</table>
					</div>
					<p class="wf-note">The median is over the title's records paid per annum; day and hour rates are never averaged in. <x-db.provenance-mark tier="derived" /></p>
				</section>
			@endif

			{{-- The agency lens (docs/TITLE-EXPLORER-PLAN.md §8 item 3): the civil service titles
			     this organisation uses, from the title rollups (test_agency_title_lens.py). --}}
			@if ($lens)
				<section class="wf-section" id="civil-service-titles">
					<h3>Civil service titles here</h3>
					<p class="mb-2">{{ $n($lens['titles']) }} civil service {{ $lens['titles'] == 1 ? 'title' : 'titles' }} in use here
						(people on the {{ $lens['cl_year'] }} Civil List, or budgeted positions), {{ $n($lens['only_here']) }} of them used by no other agency.
						<a href="{{ route('titles', ['agency' => $id]) }}#explorer">All of them in the titles explorer</a> ·
						<a href="{{ route('titles', ['agency' => $id, 'single_agency' => 1]) }}#explorer">only here</a> ·
						<a href="{{ route('titles', ['agency' => $id, 'not_at_agency' => 1, 'min_agencies' => 5]) }}#explorer">titles five or more other agencies use that this one does not</a></p>
					<div class="wf-table-wrap">
						<table class="table db-table wf-table">
							<thead><tr><th>Title</th><th class="num">People here</th><th class="num">Share of the title’s people</th><th class="num">Agencies using it</th><th class="num">Budgeted positions here</th><th class="num">Budgeted mean pay here</th></tr></thead>
							<tbody>
							@foreach ($lens['rows'] as $t)
								<tr><td><a href="{{ route('titleSection', ['id' => $t['title_code'], 'section' => 'overview']) }}">{{ $t['title'] ?? $t['title_code'] }}</a>
										@if ($t['agencies'] == 1)<span class="db-badge">only here</span>@endif</td>
									<td class="num">{{ $n($t['people']) }}</td>
									<td class="num">{{ $t['share_of_title_pct'] !== null ? $t['share_of_title_pct'] . '%' : '—' }}</td>
									<td class="num">{{ $n($t['agencies']) }}</td>
									<td class="num">{{ $n($t['positions']) }}</td>
									<td class="num">{{ $t['positions_mean'] !== null ? $money($t['positions_mean']) : '—' }}</td></tr>
							@endforeach
							</tbody>
						</table>
					</div>
					<p class="wf-note">The titles with the most people here. Budgeted mean pay is the Position Schedule’s for full-time positions ({{ $lens['ps_publication'] ? \App\Custom\DateText::date($lens['ps_publication']) : '' }}): budgeted, not pay received.
						Agencies are organisations, however each dataset spells them.</p>
				</section>
			@endif

			@if ($cl)
				<section class="wf-section" id="civil-list">
					<h3>On the Civil List, by calendar year</h3>
					<div class="wf-table-wrap">
						<table class="table db-table wf-table">
							<thead><tr>@foreach (array_reverse($cl) as $r)<th class="num">{{ $r['calendar_year'] }}</th>@endforeach</tr></thead>
							<tbody><tr>@foreach (array_reverse($cl) as $r)<td class="num">{{ $n($r['people']) }}</td>@endforeach</tr></tbody>
						</table>
					</div>
					<p class="wf-note">The Civil List has one row per person per calendar year: people in civil service titles, as the City lists them.</p>
				</section>
			@endif

			{{-- Full-time vacancies (owner, 2026-10-28, D23): OMB's authorized full-time positions against
			     its year-end actual headcount, the Comptroller's measure. Every figure, the rate included,
			     comes from the api (modules/agencyvacancy); test_agency_vacancy.py. --}}
			@php
				$vac = $wf['vacancies'] ?? null;
				$vacYears = $vac ? ($vac['years'] ?? []) : [];
				$vacLatest = $vacYears ? end($vacYears) : null;
				$vacPlan = $vac['current'] ?? null;
				$omb = fn ($d) => $d ? \App\Custom\DateText::date($d) : '';
			@endphp
			@if ($vac && ($vacLatest || $vacPlan))
				<section class="wf-section" id="vacancies">
					<h3>Full-time vacancies</h3>
					<p class="wf-note">Positions the City’s financial plan authorizes this agency to fill, against the full-time employees it actually had at the end of each fiscal year, both from the Mayor’s Office of Management and Budget:
						<a href="https://data.cityofnewyork.us/d/2t2c-qih9" rel="nofollow">staffing levels</a> (full-time positions only) and
						<a href="https://data.cityofnewyork.us/d/dcjb-es8v" rel="nofollow">actual headcount</a>.
						This is the measure the NYC Comptroller’s <a href="https://comptroller.nyc.gov/services/for-the-public/nyc-agency-staffing-dashboard/" rel="nofollow">agency staffing dashboard</a> uses. An authorized position is not always funded.</p>
					@if ($vacLatest)
						<x-db.stat-grid>
							@if ($vacLatest['above'] > 0)
								<x-db.stat label="Above its authorized level" :sub="'end of FY' . $vacLatest['fiscal_year'] . ', full-time'">{{ $n($vacLatest['above']) }} <x-db.provenance-mark tier="derived"><dl><dt>How</dt><dd>Actual full-time employees at the end of the fiscal year minus the full-time positions OMB’s plan authorized for it. OMB’s own figures sometimes count more employees than authorized positions.</dd></dl></x-db.provenance-mark></x-db.stat>
							@else
								<x-db.stat label="Vacancy rate" :sub="'end of FY' . $vacLatest['fiscal_year'] . ', full-time'">{{ $vacLatest['rate'] }}% <x-db.provenance-mark tier="derived"><dl><dt>How</dt><dd>Authorized full-time positions minus actual full-time employees at the end of the fiscal year, divided by the authorized positions, to one decimal place.</dd><dt>Authorized</dt><dd>From OMB’s plan of {{ $omb($vacLatest['plan_date']) }}, the newest published by the year’s end.</dd></dl></x-db.provenance-mark></x-db.stat>
								<x-db.stat label="Vacant positions" :sub="'end of FY' . $vacLatest['fiscal_year']">{{ $n($vacLatest['vacancies']) }}</x-db.stat>
							@endif
							<x-db.stat label="Authorized full-time positions" :sub="'FY' . $vacLatest['fiscal_year']">{{ $n($vacLatest['authorized']) }}</x-db.stat>
							<x-db.stat label="Actual full-time employees" :sub="'end of FY' . $vacLatest['fiscal_year']">{{ $n($vacLatest['actual']) }}</x-db.stat>
						</x-db.stat-grid>
						<div class="wf-table-wrap mt-3">
							<table class="table db-table wf-table">
								<thead><tr><th>Fiscal year</th><th class="num">Authorized</th><th class="num">Actual</th><th class="num">Vacant</th><th class="num">Vacancy rate</th></tr></thead>
								<tbody>
								@foreach (array_reverse($vacYears) as $r)
									<tr><td>FY{{ $r['fiscal_year'] }}</td><td class="num">{{ $n($r['authorized']) }}</td><td class="num">{{ $n($r['actual']) }}</td>
										<td class="num">@if ($r['above'] > 0)<span class="wf-note">{{ $n($r['above']) }} above authorized</span>@else{{ $n($r['vacancies']) }}@endif</td>
										<td class="num">{{ $r['above'] > 0 ? '—' : $r['rate'] . '%' }}</td></tr>
								@endforeach
								</tbody>
							</table>
						</div>
					@else
						<p class="wf-note">OMB publishes year-end actual headcount for the largest agencies only, and this agency is not one of them, so no vacancy rate is shown.</p>
					@endif
					@if ($vacPlan)
						<p class="wf-note">OMB’s newest plan ({{ $omb($vacPlan['plan_date']) }}) authorizes <strong>{{ $n($vacPlan['authorized']) }}</strong> full-time positions here for FY{{ $vacPlan['fiscal_year'] }}.</p>
					@endif
				</section>
			@endif

			@php
				$prov = $wf['provisionals'] ?? null;
				// The share's two counts are from different dates and say so: the Civil List
				// is a calendar year, the provisionals report a quarter-end date.
				$provShare = ($prov && $clLatest && $clLatest['people'] > 0)
					? round(100 * ($prov['quarters'] ? end($prov['quarters'])['total'] : 0) / $clLatest['people'], 1) : null;
				$provNow = $prov ? end($prov['quarters']) : null;
			@endphp
			@if ($prov)
				<section class="wf-section" id="provisionals">
					<h3>Provisional employees, {{ substr($prov['report_date'], 0, 10) }}</h3>
					<p class="wf-note">People appointed to a title without having passed its exam, from DCAS’s
						<a href="https://data.cityofnewyork.us/d/uxsm-hzx3" rel="nofollow">quarterly report on provisionals</a>.
						<strong>Pure</strong> provisionals hold the title outright; <strong>step</strong> provisionals serve provisionally in a promotion title.</p>
					<x-db.stat-grid>
						<x-db.stat label="Provisional employees" :sub="'pure ' . $n($provNow['pure']) . ' · step ' . $n($provNow['step'])">{{ $n($provNow['total']) }}</x-db.stat>
						<x-db.stat label="Serving 25 months or more" sub="pure and step">{{ $n($prov['by_months']['m25']) }}</x-db.stat>
						<x-db.stat label="10 to 24 months" sub="pure and step">{{ $n($prov['by_months']['m10_24']) }}</x-db.stat>
						<x-db.stat label="0 to 9 months" sub="pure and step">{{ $n($prov['by_months']['m0_9']) }}</x-db.stat>
						@if ($provShare !== null)
							<x-db.stat label="Against the Civil List" :sub="'of ' . $n($clLatest['people']) . ' people listed in ' . $clLatest['calendar_year']">{{ $provShare }}% <x-db.provenance-mark tier="derived"><dl><dt>How</dt><dd>Provisional employees on the newest report date, divided by the people on the Civil List in its newest calendar year, to one decimal place.</dd><dt>Note</dt><dd>The two counts are from different dates: the provisionals report is quarterly, the Civil List yearly.</dd></dl></x-db.provenance-mark></x-db.stat>
						@endif
					</x-db.stat-grid>
					<div class="row mt-3">
						<div class="col-md-5">
							<table class="table db-table wf-table">
								<thead><tr><th>Report date</th><th class="num">Provisionals</th><th class="num">Pure</th><th class="num">Step</th></tr></thead>
								<tbody>@foreach (array_reverse($prov['quarters']) as $q)<tr><td>{{ substr($q['report_date'], 0, 10) }}</td><td class="num">{{ $n($q['total']) }}</td><td class="num">{{ $n($q['pure']) }}</td><td class="num">{{ $n($q['step']) }}</td></tr>@endforeach</tbody>
							</table>
						</div>
						<div class="col-md-7">
							<table class="table db-table wf-table">
								<thead><tr><th>Title</th><th class="num">Provisionals</th><th class="num">25+ months</th></tr></thead>
								<tbody>@foreach ($prov['titles'] as $t)<tr><td><a href="{{ route('titleSection', ['id' => $t['title_code'], 'section' => 'provisionals']) }}">{{ $t['title'] }}</a></td><td class="num">{{ $n($t['total']) }}</td><td class="num">{{ $n($t['m25']) }}</td></tr>@endforeach</tbody>
							</table>
						</div>
					</div>
				</section>
			@endif

			@php
				$eepc = $wf['eepc_audits'] ?? null;
				$er = $eepc['reports'] ?? null;
				$audits = $er['audits'] ?? [];
				$eepcDay = fn ($d) => $d ? \App\Custom\DateText::date($d) : null;
			@endphp
			@if ($eepc)
				{{-- The EEPC's audits of this org (owner, 2026-10-29): from the EEPC's own index of its
				     reports (build_eepc_reports), each with the text pdf-ocr read from its PDF; then the
				     filing steps the Government Publications Listing holds, through March 2020. --}}
				<section class="wf-section" id="eepc-audits">
					<h3>Audited by the Equal Employment Practices Commission</h3>
					@if ($audits)
						<div class="wf-note mb-2">The EEPC audits City agencies’ employment practices under the City Charter (§ 831). It has published
							<strong>{{ $n($er['count']) }}</strong> {{ $er['count'] == 1 ? 'audit' : 'audits' }} of this organization{{ $er['first_year'] ? ' since ' . $er['first_year'] : '' }}.
							<x-db.provenance-mark tier="derived" label="Matched by Databook">
								<p class="mb-0">The EEPC’s own index of its reports names each audited agency and its personnel code; Databook matches it to this organization by name, else by that code.</p>
							</x-db.provenance-mark>
						</div>
						@foreach ($audits as $a)
							@if ($loop->index == 6)<details class="eepc-more"><summary class="wf-note">{{ count($audits) - 6 }} earlier {{ count($audits) - 6 == 1 ? 'audit' : 'audits' }}</summary>@endif
							<div class="eepc-audit">
								<h4 class="h6 mb-1">{{ $a['subject_label'] ?? 'Audit' }}{{ $a['report_year'] ? ' · ' . $a['report_year'] : '' }}</h4>
								<p class="mb-1">{{ $a['name'] }}</p>
								<p class="wf-note mb-0">
									@if ($a['period_start'] && $a['period_end'])Period audited: {{ $eepcDay($a['period_start']) }} – {{ $eepcDay($a['period_end']) }} · @endif
									@if ($a['status'] === 'ok')
										@if ($a['pages']){{ $a['pages'] }} {{ (int) $a['pages'] == 1 ? 'page' : 'pages' }}{{ in_array($a['scanned'], ['yes', 'partly']) ? ', scanned' : '' }} · @endif
										<a href="{{ $a['link'] }}" target="_blank" rel="noopener">the EEPC’s PDF</a>
									@elseif ($a['status'] === 'portal')
										Filed with the City’s Government Publications Portal, which Databook can’t read yet: <a href="{{ $a['link'] }}" target="_blank" rel="noopener">the record there</a>
									@else
										The EEPC lists it, but its file did not load when Databook last checked.
									@endif
								</p>
								@if ($a['has_text'] && $a['sha256'])
									<details class="eepc-text" data-sha="{{ $a['sha256'] }}" data-pdf="{{ $a['link'] }}">
										<summary>The audit’s own words</summary>
										<div class="wf-note mt-1">Read by machine from the PDF <x-db.provenance-mark tier="derived"><p class="mb-0">Read with pdf-ocr (Symbiosis Lab, MIT licence), built by Databook from its source{{ in_array($a['scanned'], ['yes', 'partly']) ? ', by optical character recognition: the PDF is a scan' : '' }}. The EEPC’s PDF is the authority.</p></x-db.provenance-mark>, so a word can be misread; a page number opens the PDF at that page.</div>
										<div class="eepc-text-body"><p>Loading…</p></div>
									</details>
								@endif
							</div>
							@if ($loop->last && $loop->count > 6)</details>@endif
						@endforeach
					@endif
					@if ($eepc['count'])
						<details class="mt-3"{{ $audits ? '' : ' open' }}>
							<summary class="wf-note">Filing history, {{ reset($eepc['years']) ?: '' }}{{ count($eepc['years']) > 1 ? '–' . end($eepc['years']) : '' }}: {{ $n($eepc['count']) }} documents</summary>
							<p class="wf-note mt-2">From the City’s Government Publications Listing (NYC Open Data), one document per step of an audit: preliminary determination, the agency’s response, final determination, resolution, compliance. The listing ends in March 2020.
								<x-db.provenance-mark tier="derived" label="Matched by Databook">
									<p class="mb-0">The documents name the audited agency only in a title, an acronym or a description; Databook reads it from those and checks each name against a hand list.</p>
								</x-db.provenance-mark>
								See every document on the <a href="{{ route('orgSection', ['id' => '170010133', 'orgslug' => 'equal-employment-practices-commission', 'section' => 'publications']) }}">EEPC’s Publications tab</a>.</p>
							<table class="table db-table wf-table">
								<thead><tr><th>Date</th><th>Step</th><th>Document</th></tr></thead>
								<tbody>@foreach (array_slice($eepc['documents'], 0, 15) as $d)<tr><td>{{ \App\Custom\DateText::date($d['date'] ?? null) ?? '—' }}</td><td>{{ $d['step'] }}</td><td>{{ $d['title'] }}</td></tr>@endforeach</tbody>
							</table>
							@if ($eepc['count'] > 15)<p class="wf-note">The newest 15 of {{ $n($eepc['count']) }}.</p>@endif
						</details>
					@endif
				</section>
			@endif

			@if ($demo)
				<section class="wf-section" id="demographics">
					<h3>Demographics, {{ $demo['year'] }}</h3>
					<p class="wf-note">From the Local Law 18 report, a snapshot of December 31. The City publishes groups of fewer than five people as “&lt;5”:
						<strong>{{ $n($demo['counted']) }}</strong> people are in groups it counts, and
						<strong>{{ $n($demo['withheld_groups']) }}</strong> of its {{ $n($demo['groups']) }} groups are withheld (one to four people each),
						so the shares below are of the counted people only. See every group on the <a href="{{ $demoHref }}">Demographics tab</a>.</p>
					<div class="row">
						<div class="col-md-5">
							<table class="table db-table wf-table">
								<thead><tr><th>Gender</th><th class="num">Counted</th><th class="num">Withheld groups</th></tr></thead>
								<tbody>@foreach ($demo['gender'] as $g)<tr><td>{{ $g['k'] }}</td><td class="num">{{ $n($g['counted']) }}</td><td class="num">{{ $n($g['withheld_groups']) }}</td></tr>@endforeach</tbody>
							</table>
						</div>
						<div class="col-md-7">
							<table class="table db-table wf-table">
								<thead><tr><th>Race · ethnicity</th><th class="num">Counted</th><th class="num">Withheld groups</th></tr></thead>
								<tbody>@foreach ($demo['race_ethnicity'] as $g)<tr><td>{{ $g['k'] }}</td><td class="num">{{ $n($g['counted']) }}</td><td class="num">{{ $n($g['withheld_groups']) }}</td></tr>@endforeach</tbody>
							</table>
						</div>
					</div>
				</section>
			@endif
		@endif
	</div>
</div>
@endsection

@section('scripts')
<script>
// An EEPC report's own words (GET /get/eepc/report-text/{sha256}), fetched when a reader opens
// it. Every string is escaped; "[p. 3](file.pdf#page=3)" becomes a link to that page of the PDF.
(function () {
	var TEXT_API = @json($eepcTextUrl ?? '');
	function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
	function html(text, pdf) {
		return String(text || '').split(/\n{2,}/).map(function (para) {
			if (/^>/.test(para)) return '';                       // the reader's own note: the page says it
			var s = esc(para.replace(/\\([\\`*_{}\[\]()#+\-.!>|$])/g, '$1'));
			s = s.replace(/\[p\. (\d+)\]\([^)]*\)/g, function (m, p) {
				return '<a href="' + esc(pdf) + '#page=' + p + '" target="_blank" rel="noopener">p.&nbsp;' + p + '</a>';
			});
			return s.trim() ? '<p>' + s + '</p>' : '';
		}).join('');
	}
	document.addEventListener('toggle', function (e) {
		var d = e.target;
		if (!TEXT_API || !d.classList || !d.classList.contains('eepc-text') || !d.open || d.dataset.loaded) return;
		d.dataset.loaded = '1';
		var body = d.querySelector('.eepc-text-body');
		fetch(TEXT_API + d.dataset.sha).then(function (res) { return res.ok ? res.json() : null; }).then(function (j) {
			body.innerHTML = j && j.text ? html(j.text, d.dataset.pdf) : '<p>The text is not available here. Open the EEPC’s PDF.</p>';
		}).catch(function () { body.innerHTML = '<p>The text could not be loaded. Open the EEPC’s PDF.</p>'; });
	}, true);
})();
</script>
<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/3.8.0/chart.min.js" integrity="sha512-sW/w8s4RWTdFFSduOTGtk4isV1+190E/GghVffMA9XczdJ2MDzSzLEubKAs5h0wzgSJOQTRYyaz73L3d6RtJSg==" crossorigin="anonymous" referrerpolicy="no-referrer"></script>
<script>
document.addEventListener('DOMContentLoaded', function () {
	var rows = @json($fys);
	var el = document.getElementById('wf-chart');
	if (!el || !rows.length || !window.Chart) return;
	if (window.DBChart) DBChart.apply(Chart);
	var pal = (window.DBChart && DBChart.palette) || ['#162e51', '#e07b39', '#2a9d8f'];
	new Chart(el, {
		data: {
			labels: rows.map(function (r) { return 'FY' + r.fiscal_year; }),
			datasets: [
				// Left was pal[2], a second navy beside the bars' navy, and both lines sat behind the bars
				// (owner, 2026-11-17): the lines take the accent and amber and draw on top (lower `order`).
				{ type: 'bar', label: 'People paid', data: rows.map(function (r) { return r.people; }), backgroundColor: pal[0], yAxisID: 'y', order: 2 },
				{ type: 'line', label: 'Started', data: rows.map(function (r) { return r.starts; }), borderColor: pal[1], backgroundColor: pal[1], yAxisID: 'y2', order: 1 },
				{ type: 'line', label: 'Left', data: rows.map(function (r) { return r.ceased; }), borderColor: pal[5] || pal[2], backgroundColor: pal[5] || pal[2], yAxisID: 'y2', order: 1 }
			]
		},
		options: {
			responsive: true, maintainAspectRatio: false,
			scales: {
				y: { beginAtZero: true, position: 'left', title: { display: true, text: 'People paid' } },
				y2: { beginAtZero: true, position: 'right', grid: { drawOnChartArea: false }, title: { display: true, text: 'Started · left' } }
			}
		}
	});
});
</script>
@endsection
