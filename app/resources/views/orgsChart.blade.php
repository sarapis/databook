@extends('layout')

@section('head')
	<meta name="description" content="How New York City government is organized: who reports to whom, from the Mayor to each agency, board and office." />
	<style>
		.db-node.is-current { background: var(--db-navy-100); border-color: var(--db-accent); }
		.db-orgchart { max-width: 920px; }
	</style>
@endsection

@section('menubar')
	@include('sub.menubar', ['active' => 'orgs'])
@endsection

@section('content')
<div class="inner_container">
	<div class="container" style="padding-bottom: var(--db-space-5);">

		<x-db.page-head title="City Org Chart"
			description="Who reports to whom, from the Mayor and the other elected offices down. Click an entity to open its profile; use the arrows to expand or collapse branches." />

		@php
			$cv = $chartView ?? 'databook';
			$cc = $chartCounts ?? ['databook' => 0, 'nyc' => 0];
		@endphp

		{{-- Two views of the same data. Databook is the default: it excludes only
		     what WE mark off-chart. The NYC view additionally honours OTI's
		     in_org_chart flag, which is stricter — see App\Custom\OrgChart. --}}
		<div class="db-filter-pills" style="margin: var(--db-space-2) 0;">
			<a class="db-filter-pill @if ($cv === 'databook') is-active @endif"
			   href="{{ route('orgsChart') }}">
				<i class="bi bi-diagram-3"></i> Databook view
				@if ($cc['databook']) <span class="db-badge db-badge-neutral">{{ $cc['databook'] }}</span> @endif
			</a>
			<a class="db-filter-pill @if ($cv === 'nyc') is-active @endif"
			   href="{{ route('orgsChart') }}?view=nyc">
				<i class="bi bi-bank"></i> NYC official view
				@if ($cc['nyc']) <span class="db-badge db-badge-neutral">{{ $cc['nyc'] }}</span> @endif
			</a>
		</div>

		{{-- ⚠ Keep this copy DERIVED, not a hand-written list. An earlier version
		     named five bodies as the difference and four of them were wrong: it
		     described the change from the old chart, not the gap between these
		     two views. The counts come from the data, so they cannot drift. --}}
		{{-- ⚠ Every conditional phrase is precomputed here, NOT inlined with @if.
		     A Blade directive glued to a word character is not compiled — the
		     documented gotcha in CLAUDE.md — and `chart@if (...)` shipped a 500
		     ("unexpected 'endif'") that `php -l` cannot catch, because the file
		     is valid PHP either way. --}}
		@php
			$fewer = max(0, ($cc['databook'] ?? 0) - ($cc['nyc'] ?? 0));
			$fewerPhrase = $fewer ? "{$fewer} fewer than" : 'the same as';
			$fewerParen = $fewer ? " ({$fewer} fewer)" : '';
		@endphp
		<p class="db-page-lead" style="font-size: var(--db-text-sm); margin-bottom: var(--db-space-2);">
			@if ($cv === 'nyc')
				<i class="bi bi-bank"></i> Showing only organizations that NYC's
				official agency registry marks as being on the org chart —
				{{ $fewerPhrase }} the Databook view. Bodies it leaves out, such as
				the Board of Elections and the Community Boards, still have full
				profiles; they are simply not on the City's own chart.
				<a href="{{ route('orgsChart') }}">Back to the Databook view</a>.
			@else
				<i class="bi bi-diagram-3"></i> Databook's own chart, which also
				includes bodies that sit outside the Mayor's official org chart.
				Switch to the
				<a href="{{ route('orgsChart') }}?view=nyc">NYC official view</a>
				for only what the City itself places on the chart{{ $fewerParen }}.
			@endif
		</p>

		@if (!empty($chart))
			<div class="d-flex" style="gap: var(--db-space-1); margin: var(--db-space-2) 0;">
				<button type="button" class="db-btn db-btn-outline db-btn-sm" id="oc-expand"><i class="bi bi-arrows-expand"></i> Expand all</button>
				<button type="button" class="db-btn db-btn-ghost db-btn-sm" id="oc-collapse"><i class="bi bi-arrows-collapse"></i> Collapse all</button>
			</div>

			<div class="db-orgchart">
				<ul class="db-tree">
					@include('sub.orgnode', ['node' => $chart, 'depth' => 0, 'defId' => $defId ?? null])
				</ul>
			</div>
		@else
			<div class="db-empty">
				<div class="db-empty-icon"><i class="bi bi-diagram-3"></i></div>
				<div class="db-empty-title">Org chart unavailable</div>
				<div class="db-empty-text">The citywide organizational chart could not be loaded.</div>
			</div>
		@endif

		<p class="db-page-lead" style="margin-top: var(--db-space-4); font-size: var(--db-text-sm);">
			<i class="bi bi-info-circle"></i> Generated from the city’s official (but outdated) organizational chart
			<a href="https://www1.nyc.gov/office-of-the-mayor/org-chart.page" rel="nofollow">published here</a>, with edits for legibility and currency.
			Spot an inaccuracy? <a href="{{ \App\Custom\SiteLinks::CONTACT_URL }}" rel="nofollow">Let us know</a>.
		</p>

	</div>
</div>

<script>
(function () {
	var chart = document.querySelector('.db-orgchart');
	if (!chart) return;
	// Toggle a branch
	chart.addEventListener('click', function (e) {
		var btn = e.target.closest('button.db-node-toggle');
		if (!btn) return;
		var li = btn.closest('li');
		if (li) li.classList.toggle('is-collapsed');
	});
	// Expand / collapse all
	var ea = document.getElementById('oc-expand'), ca = document.getElementById('oc-collapse');
	if (ea) ea.addEventListener('click', function () {
		chart.querySelectorAll('li.is-collapsed').forEach(function (li) { li.classList.remove('is-collapsed'); });
	});
	if (ca) ca.addEventListener('click', function () {
		chart.querySelectorAll('.db-tree li').forEach(function (li) {
			if (li.querySelector(':scope > ul')) li.classList.add('is-collapsed');
		});
	});
@if (!empty($defId))
	// Focus the requested org: expand its ancestors, highlight, scroll into view.
	// A jointly overseen org is drawn under EACH of its parents, so every
	// occurrence is opened and marked; the first is scrolled to. The href is
	// matched exactly: a prefix match would also catch a longer id.
	var targets = chart.querySelectorAll('a[href="/organization/{{ (int) $defId }}"]');
	targets.forEach(function (target) {
		var node = target.closest('.db-node');
		if (node) node.classList.add('is-current');
		var li = target.closest('li');
		while (li) { li.classList.remove('is-collapsed'); li = li.parentElement ? li.parentElement.closest('li') : null; }
	});
	if (targets.length) {
		setTimeout(function () { targets[0].scrollIntoView({ block: 'center', behavior: 'smooth' }); }, 250);
	}
@endif
})();
</script>
@endsection
