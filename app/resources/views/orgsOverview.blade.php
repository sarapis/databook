@extends('layout')

@section('menubar')
	@include('sub.menubar')
@endsection

{{-- ============================================================
     /organizations, the section's home (owner, 2026-10-29). COMPUTES NOTHING: every
     count is /get/orgs/overview's, which counts over the lists' own predicates
     (api/modules/orgfilter.overview), so a count here is the length of the list it
     links to (site_consistency: the_organizations_overview_counts_its_lists). With the
     api down the page still leads to every list, without counts.
     ============================================================ --}}
@section('content')
@php
	$ov = $overview;
	$n = fn ($k) => isset($ov[$k]) ? number_format((int) $ov[$k]) : null;
	$nycha = route('orgProfile', ['id' => \App\Http\Controllers\NychaController::ORG_ID, 'orgslug' => \App\Http\Controllers\NychaController::ORG_SLUG]);
@endphp
<style>
	.org-ov-band { padding: var(--db-space-5) 0 var(--db-space-4); border-top: 1px solid var(--db-border); }
	.org-ov-band:first-of-type { border-top: 0; padding-top: var(--db-space-2); }
	.org-ov-lead { margin: 0 0 var(--db-space-3); color: var(--db-text-muted); max-width: 62ch; }
	.org-ov-lists { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: var(--db-space-3); }
	.org-ov-lists a { text-decoration: none; }
	.org-ov-count { font-size: var(--db-text-xl, 1.5rem); font-weight: var(--db-weight-semibold, 600); font-variant-numeric: tabular-nums; }
	.org-ov-note { font-size: var(--db-text-sm); color: var(--db-text-muted); margin: var(--db-space-1) 0 0; }
	.org-ov-groups { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: var(--db-space-4); }
	.org-ov-groups h3 { font-size: var(--db-text-md); margin: 0 0 var(--db-space-2); display: flex; justify-content: space-between; gap: var(--db-space-2); }
	.org-ov-groups table { width: 100%; }
	.org-ov-groups td { padding: var(--db-space-1) 0; border-top: 1px solid var(--db-border); }
	.org-ov-num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
</style>


<div class="inner_container">
	<div class="container" style="padding-bottom: var(--db-space-6);">

		<x-db.page-head title="Organizations"
			description="The bodies that make up New York City government, and the groups around them that Databook tracks: unions, political clubs, nonprofits and others that contract with the City." />

		<section class="org-ov-band" aria-labelledby="org-ov-lists-h">
			<h2 id="org-ov-lists-h">Browse</h2>
			<div class="org-ov-lists">
				<a class="db-card" href="{{ route('orgsAgencies') }}"><div class="db-card-body">
					<div class="fw-semibold"><i class="bi bi-building"></i> City Agencies</div>
					@if ($n('agencies') !== null)<div class="org-ov-count">{{ $n('agencies') }}</div>@endif
					<div class="org-ov-note">The City's own agencies, offices, funds and authorities, each with its profile.</div></div></a>
				<a class="db-card" href="{{ route('orgsChart') }}"><div class="db-card-body">
					<div class="fw-semibold"><i class="bi bi-diagram-3"></i> City Org Chart</div>
					<div class="org-ov-note">Who reports to whom, from the Mayor and the other elected offices down.</div></div></a>
				<a class="db-card" href="{{ route('orgsAll') }}"><div class="db-card-body">
					<div class="fw-semibold"><i class="bi bi-collection"></i> All Organizations</div>
					@if ($n('total') !== null)<div class="org-ov-count">{{ $n('total') }}</div>@endif
					<div class="org-ov-note">Every organization Databook tracks, government or not, to search and filter by type.</div></div></a>
				<a class="db-card" href="{{ $nycha }}"><div class="db-card-body">
					<div class="fw-semibold"><i class="bi bi-house"></i> NYCHA</div>
					<div class="org-ov-note">The Housing Authority: its finances, contracts and developments.</div></div></a>
			</div>
		</section>

		<section class="org-ov-band" aria-labelledby="org-ov-kinds-h">
			<h2 id="org-ov-kinds-h">What All Organizations holds</h2>
			@if (empty($ov['available']))
				<p class="org-ov-lead">The counts by kind are not available right now. Every list above still opens.</p>
			@else
				<p class="org-ov-lead">Each record by kind of body. Only the first group is City government; a type links to All Organizations, filtered to it.</p>
				<div class="org-ov-groups">
					@foreach ($ov['groups'] as $g)
						<div>
							<h3><span>{{ $g['label'] }}</span><span class="org-ov-num">{{ number_format((int) $g['count']) }}</span></h3>
							<table>
								@foreach ($g['types'] as $t)
									<tr>
										<td><a href="{{ route('orgsAll', ['type' => $t['type']]) }}">{{ $t['type'] }}</a></td>
										<td class="org-ov-num">{{ number_format((int) $t['count']) }}</td>
									</tr>
								@endforeach
							</table>
						</div>
					@endforeach
				</div>
			@endif
		</section>
	</div>
</div>
@endsection
