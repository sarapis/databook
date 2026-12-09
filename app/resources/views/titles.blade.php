@extends('layout')


@section('head')
	<meta name="description" content="Every New York City civil service title: how many people hold it, its pay, open jobs, exams and eligible lists." />
    <style>
        /* Titles index — db-* design system. Page-specific glue only;
           stats/cards/table/badges use shared component classes. */
        /* Fixed column counts that divide the cards evenly: 8 titles in rows of 4, 6 tools in rows of 3
           (owner, 2026-11-17: auto-fill left 5 + 3 and 5 + 1 at 1440px). */
        .titles-popular-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--db-space-2); }
        .titles-pop-card-title { font-size: var(--db-text-md); font-weight: var(--db-weight-bold); line-height: var(--db-leading-snug); margin: 0 0 2px; }
        .titles-pop-card-title a { color: var(--db-primary); }
        .titles-pop-code { font-family: var(--db-font-mono); font-size: var(--db-text-xs); color: var(--db-text-muted); }
        .titles-pop-salary { font-weight: var(--db-weight-bold); color: var(--db-primary); font-variant-numeric: tabular-nums; margin-top: var(--db-space-15); }
        .titles-pop-positions { font-size: var(--db-text-sm); color: var(--db-text-muted); }
        /* The tools band (an agency user's structure, 2026-11-14): each card opens a page that exists. */
        .titles-tools { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--db-space-2); margin-bottom: var(--db-space-4); }
        @media (max-width: 991.98px) { .titles-popular-grid, .titles-tools { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
        @media (max-width: 575.98px) { .titles-popular-grid, .titles-tools { grid-template-columns: minmax(0, 1fr); } }
        /* The intro continues the description above it, at its size: it read larger than the line before it. */
        #titles-intro { font-size: var(--db-text-sm); line-height: 1.45; margin-top: var(--db-space-1); margin-bottom: var(--db-space-3); }
        .titles-tool { display: flex; gap: var(--db-space-15); align-items: flex-start; text-decoration: none; color: inherit; height: 100%; }
        .titles-tool .bi { font-size: 1.35rem; color: var(--db-primary); line-height: 1; margin-top: 2px; }
        .titles-tool strong { display: block; color: var(--db-primary); font-size: var(--db-text-md); line-height: var(--db-leading-snug); }
        .titles-tool span { display: block; font-size: var(--db-text-sm); color: var(--db-text-muted); margin-top: 2px; }
        .titles-tool:hover strong, .titles-tool:focus-visible strong { text-decoration: underline; }
    </style>
@endsection


@section('menubar')
	@include('sub.menubar', ['active' => 'titles'])
@endsection

@section('content')

<div class="inner_container">
	<div class="container" style="padding-bottom: var(--db-space-5);">

		{{-- The introduction in an agency user's words (2026-11-14). Their "80% / 20%" split is a
		     measured figure and no source for it is on file (the nearest stand-in, titles ever
		     examined, is not jurisdictional class), so the text says "most" until one is. --}}
		<x-db.page-head title="Titles" tab="Civil service titles"
			description="Every City job has a civil service title. The title determines the starting salary, the salary range, the promotional pathways, and how an applicant gets into the role." />
		<p class="db-page-lead" id="titles-intro">
			Most City jobs are in titles where an applicant must first qualify for the title’s list: through a multiple-choice exam, an examination of their education and experience, or a physical test. The City usually does not offer these exams often.
			The remaining jobs do not require an exam or a list, but applicants must still compete for the position.
		</p>

    {{-- The job finder (docs/AI-HELPERS-PLAN.md §6.4, owner decision 6): describe the work, get title cards. --}}
    <div class="db-card" style="margin-bottom: var(--db-space-3);"><div class="db-card-body">
        <x-db.ai-helper key="job-finder" heading="Find titles by the work: describe what you’d like to do" />
    </div></div>

    {{-- Tools (an agency user's suggested structure for this page, 2026-11-14): one card per
         question a reader brings, each opening the page that answers it. Explorer first. --}}
    @php
        $tools = [
            ['bi-search', 'Explore data on every civil service title', 'Filter titles by agency, pay, exams, lists and openings.', route('titles') . '#explorer'],
            ['bi-calendar-check', 'Check how often the City offers exams', 'Exam windows in five years, title by title.', route('civil-service.exams')],
            ['bi-hourglass-split', 'Check time from exam to list', 'How long from an application closing to an eligible list.', url('/sites/civil-service-reform/time-to-hire')],
            ['bi-diagram-3', 'Explore the volume of City titles', 'How many titles are used, dormant, or hold most of the workforce.', route('civil-service.titles')],
            ['bi-cash-coin', 'Learn about low-paying titles', 'Titles whose staff are paid least, and where they work.', route('civil-service.low-pay')],
            ['bi-layout-three-columns', 'Compare civil service titles', 'Two to four titles side by side.', route('titlesCompare')],
        ];
    @endphp
    <nav class="titles-tools" aria-label="Title tools" id="title-tools">
        @foreach ($tools as [$icon, $name, $what, $href])
            <div class="db-card is-hoverable"><div class="db-card-body">
                <a class="titles-tool" href="{{ $href }}"><i class="bi {{ $icon }}" aria-hidden="true"></i>
                    <div><strong>{{ $name }}</strong><span>{{ $what }}</span></div></a>
            </div></div>
        @endforeach
    </nav>

    @if($data)
    {{-- Summary stats: the explorer's default scope, titles in the City's list (Titles::main). --}}
    @php $st = $scopeTotals ?? null; @endphp
    <div class="db-stat-grid" style="margin-bottom: var(--db-space-4);">
        <div class="db-stat is-accent">
            <div class="db-stat-label">Titles the City lists</div>
            <div class="db-stat-value">{!! number_format($data['metrics']['total_rows']) !!}</div>
            <div class="db-stat-sub">in NYC Civil Service Titles</div>
        </div>
        @if ($st)
        <div class="db-stat">
            <div class="db-stat-label">Titles in use</div>
            <div class="db-stat-value">{{ number_format($st['titles']) }}</div>
            <div class="db-stat-sub">with budgeted positions or people on the Civil List</div>
        </div>
        <div class="db-stat">
            <div class="db-stat-label">Budgeted positions</div>
            <div class="db-stat-value">{{ number_format($st['positions']) }}</div>
            <div class="db-stat-sub">in listed titles, {{ \App\Custom\DateText::date($st['ps_publication']) }} Position Schedule</div>
        </div>
        @endif
    </div>

    {{-- Popular titles --}}
    <div style="margin-bottom: var(--db-space-5);">
        <div class="db-eyebrow">Most positions</div>
        <h2 style="margin: 0 0 var(--db-space-2);">Popular titles</h2>
        <div class="titles-popular-grid">
            @foreach($data['top_lists']['agencies'] as $row)
            <div class="db-card is-hoverable" data-db-item="title:{{ $row['Title Code'] }}">
                <div class="db-card-body">
                    <h3 class="titles-pop-card-title" title="{{ $row['Title Description'] }}">
                        <a href="{{ route('title', ['id' => $row['Title Code']]) }}">{{ $row['Title Description'] }}</a>
                    </h3>
                    <div class="titles-pop-code">{{ $row['Title Code'] }}</div>
                    <div class="titles-pop-salary">${{ number_format($row['Minimum Salary']) }}–${{ number_format($row['Maximum Salary']) }}</div>
                    <div class="titles-pop-positions">{{ number_format($row['Total Positions using this Title']) }} positions</div>
                </div>
            </div>
            @endforeach
        </div>
    </div>
    @endif

	{{-- The explorer: titles filtered by how the City uses them (docs/TITLE-EXPLORER-PLAN.md
	     §8; /get/titles/analysis, modules/titleanalysis). Filters live in the URL, so a
	     filtered list can be shared. --}}
	@php $fv = fn ($k) => $filters[$k] ?? ''; @endphp
	<section id="explorer">
		<div class="db-eyebrow">Explorer</div>
		<h2 style="margin: 0 0 var(--db-space-2);">Data on every City civil service title</h2>
		<form method="get" action="{{ route('titles') }}#explorer" class="row g-2 align-items-end mb-3" id="te-form">
			@include('partials.title-staff-select', ['fv' => $fv, 'id' => 'te-staff'])
			<div class="col-12 col-md-4"><label class="form-label small mb-1" for="te-q">Title or code</label>
				<input class="form-control form-control-sm" id="te-q" name="q" value="{{ $fv('q') }}" maxlength="80" placeholder="e.g. analyst, 10251"></div>
			<div class="col-12 col-md-4"><label class="form-label small mb-1" for="te-agency">Used by agency</label>
				<select class="form-select form-select-sm" id="te-agency" name="agency">
					<option value="">Any agency</option>
					@foreach ($agencyOptions as $o)
						<option value="{{ $o['org_id'] }}" @if ((string) $fv('agency') === (string) $o['org_id']) selected @endif>{{ $o['agency'] }}</option>
					@endforeach
				</select></div>
			<div class="col-12 col-md-4"><label class="form-label small mb-1" for="te-duties">Duties or qualifications mention</label>
				<input class="form-control form-control-sm" id="te-duties" name="duties" value="{{ $fv('duties') }}" maxlength="80" placeholder="e.g. budget, inspections, data"></div>
			<div class="col-12 col-md-4"><label class="form-label small mb-1" for="te-union">Union</label>
				<input class="form-control form-control-sm" id="te-union" name="union" value="{{ $fv('union') }}" maxlength="80" placeholder="e.g. DC37"></div>
			{{-- Four even rows (owner, 2026-11-17: the filters wrapped raggedly): what and where, then
			     the size thresholds, then the four pay bounds, then the ticks on a row of their own. --}}
			<div class="col-6 col-md-2"><label class="form-label small mb-1" for="te-mina">At least N agencies</label>
				<input class="form-control form-control-sm" id="te-mina" name="min_agencies" type="number" min="0" value="{{ $fv('min_agencies') }}"></div>
			<div class="col-6 col-md-2"><label class="form-label small mb-1" for="te-minp">At least N counted</label>
				<input class="form-control form-control-sm" id="te-minp" name="min_people" type="number" min="0" value="{{ $fv('min_people') }}"></div>
			<div class="col-6 col-md-3"><label class="form-label small mb-1" for="te-minpay">Budgeted pay from $</label>
				<input class="form-control form-control-sm" id="te-minpay" name="min_pay" type="number" min="0" step="1000" value="{{ $fv('min_pay') }}"></div>
			<div class="col-6 col-md-3"><label class="form-label small mb-1" for="te-maxpay">Budgeted pay under $</label>
				<input class="form-control form-control-sm" id="te-maxpay" name="max_pay" type="number" min="0" step="1000" value="{{ $fv('max_pay') }}"></div>
			<div class="col-6 col-md-3"><label class="form-label small mb-1" for="te-minsal">Mean salary from $</label>
				<input class="form-control form-control-sm" id="te-minsal" name="min_salary" type="number" min="0" step="1000" value="{{ $fv('min_salary') }}"
					title="The mean annual rate of the title's salaried staff on the Civil List (part-time annual staff included), not budgeted"></div>
			<div class="col-6 col-md-3"><label class="form-label small mb-1" for="te-maxsal">Mean salary under $</label>
				<input class="form-control form-control-sm" id="te-maxsal" name="max_salary" type="number" min="0" step="1000" value="{{ $fv('max_salary') }}"></div>
			<div class="col-12 d-flex flex-wrap gap-3 small te-ticks">
				<label><input type="checkbox" name="not_at_agency" value="1" @if ($fv('not_at_agency')) checked @endif> not used by that agency</label>
				<label><input type="checkbox" name="single_agency" value="1" @if ($fv('single_agency')) checked @endif> used by one agency only</label>
				<label><input type="checkbox" name="has_postings" value="1" @if ($fv('has_postings')) checked @endif> open postings</label>
				<label><input type="checkbox" name="has_list" value="1" @if ($fv('has_list')) checked @endif> active list</label>
				<label><input type="checkbox" name="no_exam_5y" value="1" @if ($fv('no_exam_5y')) checked @endif> no exam in 5 years</label>
				<label title="Any list, exam window, ended list or certification on record"><input type="checkbox" name="examined" value="1" @if ($fv('examined')) checked @endif> ever examined</label>
				{{-- On by default (the agency users, 2026-10-27): an unticked box sends nothing, so send listed=0 first. --}}
				<input type="hidden" name="listed" value="0">
				<label><input type="checkbox" name="listed" value="1" @if ($fv('listed') !== '0') checked @endif> only titles in the City’s titles list</label>
			</div>
			<input type="hidden" name="sort" value="{{ $fv('sort') ?: 'people' }}">
			@foreach (\App\Custom\ProjectReturn::query() as $k => $v)<input type="hidden" name="{{ $k }}" value="{{ $v }}">@endforeach
			<div class="col-12 d-flex gap-2">
				<button type="submit" class="db-btn db-btn-primary db-btn-sm">Show titles</button>
				<a class="db-btn db-btn-ghost db-btn-sm" href="{{ route('titles', \App\Custom\ProjectReturn::query()) }}#explorer">Clear</a>
			</div>
		</form>
		@include('partials.title-explorer-results', ['result' => $result, 'filters' => $filters,
			'routeName' => 'titles', 'csvUrl' => $csvUrl, 'limit' => 50])
	</section>

    {{-- The analysis that sat here (title age, positions per title, which titles have a
         specification) moved to the Civil Service Reform project site (owner, 2026-10-13):
         this page shows the City's titles; what Databook concluded from them is the project's. --}}
    <div class="db-alert db-alert-info mt-4">
        <i class="bi bi-bar-chart"></i>
        <div class="db-alert-body">
            How the City uses these titles, which have a published specification, and which titles pay least, is analysed by the
            <a href="{{ route('civil-service.titles') }}">Civil Service Reform project</a>
            (<a href="{{ route('civil-service.low-pay') }}">Low-paying titles</a>).
            This list comes from <a href="https://data.cityofnewyork.us/City-Government/NYC-Civil-Service-Titles/nzjr-3966" target="_blank" rel="nofollow">NYC Civil Service Titles</a>;
            scheduled positions from the City's <a href="https://data.cityofnewyork.us/d/f4wx-5ve6" target="_blank" rel="nofollow">position schedule</a>.
        </div>
    </div>
	</div><!-- container -->
</div><!-- inner_container -->
@endsection
