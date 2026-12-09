@extends('layout')

{{-- The Civil Service Reform project site's "Low-paying titles" Page (docs/TITLE-EXPLORER-PLAN.md
     §9b): a question agency users brought, answered in public. It is the /titles explorer's
     own query (/get/titles/analysis, modules/titleanalysis) on their defaults, so the two
     never disagree (site_consistency checks it). No figure is typed here. --}}

@section('head')
    <meta name="description" content="Which New York City civil service titles pay least, how many people hold them, and where they work." />
    @include('civil-service._styles')
@endsection

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
@php $fv = fn ($k) => $filters[$k] ?? ''; @endphp
<div class="inner_container">
<div class="container cs-page">
    @include('civil-service._titles-nav')
    <h1 class="h3 mb-2">Low-paying titles</h1>
    <p class="mb-2">See from the City’s own data the size of the City’s low-paying civil service titles, what share of
        the workforce holds them, and which agencies employ them.</p>

    <form method="get" action="{{ route('civil-service.low-pay') }}" class="row g-2 align-items-end mb-3" id="lp-form">
        @include('partials.title-staff-select', ['fv' => $fv, 'id' => 'lp-staff'])
        <div class="col-6 col-md-3"><label class="form-label small mb-1" for="lp-minp">Titles held by at least this many <span data-count-unit>{{ $fv('staff') === 'all' ? 'people' : 'salaried staff' }}</span></label>
            <input class="form-control form-control-sm" id="lp-minp" name="min_people" type="number" min="0" value="{{ $fv('min_people') }}"></div>
        <div class="col-6 col-md-3"><label class="form-label small mb-1" for="lp-maxpay">Budgeted mean pay under $</label>
            <input class="form-control form-control-sm" id="lp-maxpay" name="max_pay" type="number" min="0" step="1000" value="{{ $fv('max_pay') }}"></div>
        <div class="col-12 col-md-2"><label class="form-label small mb-1" for="lp-union">Union (optional)</label>
            <input class="form-control form-control-sm" id="lp-union" name="union" value="{{ $fv('union') }}" maxlength="80"></div>
        {{-- Even rows (owner, 2026-11-17): the four fields, then the tick, then the buttons. --}}
        <div class="col-12 small">
            {{-- An unticked box sends nothing, so the default would come back: send listed=0 instead. --}}
            <input type="hidden" name="listed" value="0">
            <label><input type="checkbox" name="listed" value="1" @if ($fv('listed') !== '0') checked @endif> only titles in the City’s titles list</label>
        </div>
        <input type="hidden" name="sort" value="{{ $fv('sort') ?: 'people' }}">
        <div class="col-12 d-flex gap-2">
            <button type="submit" class="db-btn db-btn-primary db-btn-sm">Update</button>
            <a class="db-btn db-btn-ghost db-btn-sm" href="{{ route('civil-service.low-pay') }}">Reset</a>
        </div>
    </form>

    @include('partials.title-explorer-results', ['result' => $result, 'filters' => $filters,
        'routeName' => 'civil-service.low-pay', 'csvUrl' => $csvUrl, 'limit' => 200])

    <h2 class="h5 mt-4">How to read it</h2>
    <ul class="small">
        <li><strong>Pay is budgeted, not received.</strong> It is the mean the City budgets for a title’s full-time
            positions in the Position Schedule, weighted by positions across agencies. A title with no budgeted
            positions has no pay here and is left out. What people are actually paid, by pay class, is not in this
            figure yet.</li>
        <li><strong>Salaried staff</strong>, the default count, is everyone on the Civil List paid an annual rate in the
            year. Hourly, daily and per-session staff are left out; choose “Everyone on the Civil List” to count them, which can
            exceed the budgeted positions. The Civil List does not say who is full-time.</li>
        <li><strong>Share</strong> is the title’s count over the same count for the whole Civil List that year.</li>
        <li><strong>These thresholds are a starting point.</strong> Set the count, the size and the pay to your own question.</li>
        <li>Each title opens on its own page on Databook: who uses it, its exams and lists.
            <a href="{{ $explorerUrl }}">Open these filters in the titles explorer</a> for more, or download the CSV.</li>
        <li>Not yet here: a mayoral / non-mayoral switch, and how often each title’s exam is offered.</li>
    </ul>
</div>
</div>
@endsection
