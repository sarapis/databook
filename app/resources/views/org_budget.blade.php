@extends('layout')

@section('head')
	<meta name="description" content="{{ $snippet }}" />
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

{{-- The agency profile's Budget page, the Finances tab group's first (2026-10-27): the
     budget explorer, the same partial and payload as /finances/budget/agency/{id}
     (FinancesController::explorer via Organizations::orgBudget). The raw OMB tables
     stay as the group's other tabs. --}}
@section('content')
	@include('sub.orgheader', ['active' => $section])
@php
	$explorerUrl = fn (array $q) => route('orgSection', ['id' => $id, 'orgslug' => $orgslug, 'section' => 'budget'])
		. (($q = array_filter($q, fn ($v) => $v !== null && $v !== '')) ? '?' . http_build_query($q) : '');
	$agencyUrl = fn ($oid) => route('finances.budget.agency', ['id' => $oid]);
@endphp
<div class="inner_container">
	<div class="container" style="padding-top: var(--db-space-4); padding-bottom: var(--db-space-6);">
		@include('finances.partials.budget-explorer')
	</div>
</div>
@endsection

@section('scripts')
	@include('finances.partials.charts-js')
@endsection
