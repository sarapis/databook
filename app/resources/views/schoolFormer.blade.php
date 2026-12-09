@extends('layout')
{{-- A school code no longer in the school register (api modules/schoolregister `former`; owner, 2026-11-30: a page,
     never a 404). Served 410: the City no longer lists the school, and the URL is kept only to say so.
     ⚠ It never says the school CLOSED unless the City's own 2019-20 file said so: the City publishes no closure
     list, and a school can leave the Quality Reports for a year, merge or change its code. --}}
@php
	$pagetitle = $former['name'] . ' · No longer listed';
	$status = $former['status_2019'] ?? null;
	$when = $former['last_listed'] ?? null;
	if (($former['source'] ?? '') === 'locations_2019' && $status === 'Initiated, never opened') {
		$lead = "The Department of Education's 2019-20 list recorded this school as planned but never opened.";
	} elseif (($former['source'] ?? '') === 'locations_2019' && $status === 'Closed') {
		$lead = "The Department of Education's 2019-20 list recorded this school as closed.";
	} else {
		$lead = "This school was last on the Department of Education's {$when} list. It has no School Quality Report in the newest school year, so it is not on DOE's current list of schools.";
	}
@endphp

@section('head')
	<meta name="description" content="{{ $former['name'] }} is no longer on the NYC Department of Education's list of schools." />
	<meta name="robots" content="noindex" />
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
<div class="inner_container">
	<div class="container" style="padding-top: var(--db-space-5); padding-bottom: var(--db-space-5);">
		<div class="db-profile-main mb-3">
			<div class="db-profile-kicker">
				<span class="db-type-label">School</span>
				<span class="db-badge db-badge-neutral">No longer listed</span>
			</div>
			<h1 class="db-profile-title">{{ $former['name'] }}</h1>
		</div>

		<p style="max-width: 70ch;">{{ $lead }}</p>

		<div class="row mx-0 my-3">
			<div class="col-lg-3 col-md-4 col-sm-6 col-12">
				<small class="text-muted">DBN</small><br />
				<h6>{{ $former['dbn'] ?? '' }}</h6>
			</div>
			<div class="col-lg-3 col-md-4 col-sm-6 col-12">
				<small class="text-muted">Location Code</small><br />
				<h6>{{ $former['location_code'] }}</h6>
			</div>
			<div class="col-lg-3 col-md-4 col-sm-6 col-12">
				<small class="text-muted">Last listed</small><br />
				<h6>{{ $when }}</h6>
			</div>
		</div>

		<p class="small text-muted" style="max-width: 70ch;">
			Databook's school pages cover the schools on DOE's current list: every school with a School Quality Report
			in the newest school year. A school that merged or moved may be listed under another name or code.
		</p>

		<form class="db-search mb-3" action="{{ route('search') }}" method="get" role="search" style="max-width: 480px;">
			<i class="bi bi-search"></i>
			<input type="search" name="q" placeholder="Search Databook…" aria-label="Search Databook">
		</form>
		<p><a href="{{ route('schools') }}">All current schools</a></p>
	</div>
</div>
@endsection
