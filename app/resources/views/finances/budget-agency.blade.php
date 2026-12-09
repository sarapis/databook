@extends('layout')

@section('menubar')
	@include('sub.menubar')
@endsection

{{-- /finances/budget/agency/{id}: one agency's expense budget at each stage, over time
     and against other agencies (the budget explorer, finances/partials/budget-explorer).
     The same partial is the first page of the agency profile's Finances tabs. --}}
@section('content')
@php
    $name = $agency['name'] ?? \Illuminate\Support\Str::title(\Illuminate\Support\Str::lower($agency['agency_name'] ?? 'Agency'));
    $explorerUrl = fn (array $q) => route('finances.budget.agency', ['id' => $orgId])
        . (($q = array_filter($q, fn ($v) => $v !== null && $v !== '')) ? '?' . http_build_query($q) : '');
    $agencyUrl = fn ($id) => route('finances.budget.agency', ['id' => $id]);
@endphp
<x-db.hero eyebrow="Finances · Expense budget" :title="$name">
    <p>Its budget at each stage the City publishes it, personal services and other than personal services apart,
        with budgeted positions, over time and against other agencies.
        <a href="{{ route('orgProfile', ['id' => $orgId, 'orgslug' => \Illuminate\Support\Str::slug($name)]) }}" style="color: inherit;">Agency profile <i class="bi bi-arrow-right"></i></a></p>
</x-db.hero>
<div class="inner_container">
    <div class="container" style="padding-top: var(--db-space-4); padding-bottom: var(--db-space-6);">
        @include('finances.partials.budget-explorer')
    </div>
</div>
@endsection

@section('scripts')
	@include('finances.partials.charts-js')
@endsection
