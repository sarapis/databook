@extends('layout')

@section('menubar')
	@include('sub.menubar')
@endsection

{{-- ============================================================
     /finances/budget: the City's expense budget, citywide. Leads with the budget book
     (the overview's band), then every agency at each stage. Two sources, each named on
     its columns: OMB's Expense Budget for the stages (one publication per stage,
     /oce/budget/stages) and Checkbook NYC for how the year went (/oce/budget/agencies,
     grouped by organisation). They meet on the organisation id; this view looks rows
     up and computes no figure. An agency opens its explorer (finances.budget.agency).
     ============================================================ --}}
@php
    $short = \App\Custom\Money::short(...);
    $fy = $stages['fiscal_year'] ?? ($summary['fiscal_year'] ?? null);
    $years = $stages['years'] ?? [];
    $agencies = $stages['agencies'] ?? [];
    $cb = collect($checkbookAgencies['data'] ?? []);
    $cbByOrg = $cb->filter(fn ($r) => !empty($r['org_id']))->keyBy(fn ($r) => (string) $r['org_id']);
    $omOrgs = collect($agencies)->pluck('org_id')->filter()->map(fn ($v) => (string) $v)->all();
    // Each OMB budget unit is an agency, a community board or not an agency's budget
    // (ombbudget.kind); a unit with nothing at any stage this year is named, not listed.
    $byKind = fn ($k) => collect($agencies)->filter(fn ($a) => ($a['kind'] ?? 'agency') === $k && !($a['empty'] ?? false))->values();
    $mainRows = $byKind('agency');
    $boardRows = $byKind('community_board');
    $notAgency = $byKind('not_agency');
    $emptyRows = collect($agencies)->filter(fn ($a) => $a['empty'] ?? false)->values();
    $boards = $stages['community_boards'] ?? ['count' => 0, 'stages' => []];
    // Checkbook lines no OMB unit carries (the API joins them to OMB's org by name
    // first, ombbudget.join_to_omb), listed only when they hold money.
    $cbOnly = $cb->filter(fn ($r) => empty($r['org_id']) || !in_array((string) $r['org_id'], $omOrgs, true));
    $cbOnlyZero = $cbOnly->filter(fn ($r) => !($r['adopted'] || $r['modified'] || $r['spent']))->count();
    $cbOnly = $cbOnly->filter(fn ($r) => $r['adopted'] || $r['modified'] || $r['spent'])->values();
    $label = fn ($a) => $a['name'] ?? \Illuminate\Support\Str::title(\Illuminate\Support\Str::lower($a['agency_name']));
    $cats = $summary['by_category'] ?? [];
@endphp

@section('content')
@include('finances.partials.styles')
<div class="inner_container">
    <div class="container" style="padding-bottom: var(--db-space-6);">
        <x-db.page-head title="Budget"
            description="What the City plans to spend, at each stage the budget is published, and what it spent." />
        <p class="fin-band-lead" style="margin-bottom: var(--db-space-3);">
            The Mayor publishes a Preliminary and an Executive budget; the Council adopts it in June
            (<x-db.term slug="budget-stage">the stages</x-db.term>). During the year the
            <x-db.term slug="adopted-budget">adopted budget</x-db.term> becomes the
            <x-db.term slug="modified-budget">modified budget</x-db.term>, money is
            <x-db.term slug="budget-committed">committed</x-db.term> and
            <x-db.term slug="budget-spent">spent</x-db.term>.
        </p>
        @if($years)
            <form class="fin-year" method="get" action="{{ route('finances.budget') }}">
                <h2>FY{{ $fy }}</h2>
                <label class="visually-hidden" for="finYear">Fiscal year</label>
                <select id="finYear" name="fiscal_year" class="form-select form-select-sm" style="width: auto;" onchange="this.form.submit()">
                    @foreach(array_reverse($years) as $y)
                        <option value="{{ $y }}" @selected($y == $fy)>FY{{ $y }}{{ $y > ($stages['latest_year'] ?? $y) ? ' (in progress)' : '' }}</option>
                    @endforeach
                </select>
                <noscript><button class="db-btn db-btn-secondary db-btn-sm">Show</button></noscript>
            </form>
        @endif

        @include('finances.partials.budget-book', ['bookChart' => 'budgetBook'])

        <section class="fin-band" aria-labelledby="fin-ag-h">
            <div class="fin-band-head">
                <div>
                    <h2 id="fin-ag-h" class="fin-band-title">By agency</h2>
                    <p class="fin-band-lead">Each agency at each stage of FY{{ $fy }}, then how its year went. Open an agency to see it over time and against others.</p>
                </div>
            </div>
            @if($agencies)
                <div class="db-table-wrap fin-table-wrap">
                    <table class="db-table">
                        <thead>
                            <tr><th></th><th colspan="4" class="text-center">OMB, at each stage</th><th colspan="2" class="text-center">Checkbook NYC</th></tr>
                            <tr><th>Agency</th><th class="fin-num">Preliminary</th><th class="fin-num">Executive</th><th class="fin-num">Adopted</th>
                                <th class="fin-num">Positions</th><th class="fin-num">Modified</th><th class="fin-num">Spent</th></tr>
                        </thead>
                        <tbody>
                            @foreach($mainRows as $a)
                                @include('finances.partials.budget-agency-row', ['a' => $a, 'cbByOrg' => $cbByOrg, 'fy' => $fy, 'short' => $short, 'label' => $label])
                            @endforeach
                        </tbody>
                        @if($boardRows->isNotEmpty())
                            <tbody>
                                <tr class="fin-fold-row">
                                    <td class="fw-semibold">
                                        <button class="fin-fold" type="button" data-bs-toggle="collapse" data-bs-target="#finBoards" aria-expanded="false" aria-controls="finBoards">
                                            <i class="bi bi-chevron-right" aria-hidden="true"></i> Community boards ({{ $boards['count'] }})
                                        </button>
                                    </td>
                                    @foreach(['Preliminary', 'Executive', 'Adopted'] as $name)
                                        <td class="fin-num">{{ isset($boards['stages'][$name]) ? $short($boards['stages'][$name]['total']) : '—' }}</td>
                                    @endforeach
                                    <td class="fin-num">{{ isset($boards['stages']['Adopted']) ? number_format($boards['stages']['Adopted']['positions']) : '—' }}</td>
                                    <td class="fin-num text-muted" colspan="2">each board below</td>
                                </tr>
                            </tbody>
                            <tbody id="finBoards" class="collapse">
                                @foreach($boardRows->sortBy(fn ($a) => $label($a), SORT_NATURAL | SORT_FLAG_CASE) as $a)
                                    @include('finances.partials.budget-agency-row', ['a' => $a, 'cbByOrg' => $cbByOrg, 'fy' => $fy, 'short' => $short, 'label' => $label])
                                @endforeach
                            </tbody>
                        @endif
                    </table>
                </div>
                @if($emptyRows->isNotEmpty())
                    <p class="fin-note">Listed by OMB with no budget in FY{{ $fy }}: {{ $emptyRows->map(fn ($a) => $label($a))->implode(', ') }}.</p>
                @endif
            @else
                <x-db.empty title="The budget by agency is not available right now." />
            @endif

            @if($notAgency->isNotEmpty() || $cbOnly->isNotEmpty())
                <h3 class="fin-book-h">Not an agency's budget</h3>
                <p class="fin-note" style="margin-bottom: var(--db-space-2);">City-wide lines: debt service, pension contributions, miscellaneous costs and adjustments. They are never compared with an agency.</p>
                @if($notAgency->isNotEmpty())
                    <div class="db-table-wrap fin-table-wrap mb-3">
                        <table class="db-table">
                            <thead><tr><th>Budget unit</th><th class="fin-num">Preliminary</th><th class="fin-num">Executive</th><th class="fin-num">Adopted</th>
                                <th class="fin-num">Positions</th><th class="fin-num">Modified</th><th class="fin-num">Spent</th></tr></thead>
                            <tbody>
                                @foreach($notAgency as $a)
                                    @include('finances.partials.budget-agency-row', ['a' => $a, 'link' => false, 'cbByOrg' => $cbByOrg, 'fy' => $fy, 'short' => $short, 'label' => $label])
                                @endforeach
                            </tbody>
                        </table>
                    </div>
                @endif
                @if($cbOnly->isNotEmpty())
                    <p class="fin-note" style="margin-bottom: var(--db-space-2);">In Checkbook NYC only, with no unit in OMB's budget this year:</p>
                    <div class="db-table-wrap fin-table-wrap">
                        <table class="db-table">
                            <thead><tr><th>Budget unit</th><th class="fin-num">Adopted</th><th class="fin-num">Modified</th><th class="fin-num">Spent</th></tr></thead>
                            <tbody>
                                @foreach($cbOnly as $r)
                                    <tr><td>{{ $r['name'] ?? $r['agency'] }}</td><td class="fin-num">{{ $short($r['adopted']) }}</td>
                                        <td class="fin-num">{{ $short($r['modified']) }}</td><td class="fin-num">{{ $short($r['spent']) }}</td></tr>
                                @endforeach
                            </tbody>
                        </table>
                    </div>
                @endif
                @if($cbOnlyZero)
                    <p class="fin-note">{{ $cbOnlyZero }} more Checkbook NYC {{ $cbOnlyZero === 1 ? 'line holds' : 'lines hold' }} nothing in FY{{ $fy }}.</p>
                @endif
            @endif
        </section>

        @if($cats)
            <section class="fin-band" aria-labelledby="fin-cat-h">
                <h2 id="fin-cat-h" class="fin-band-title">Largest spending categories</h2>
                <p class="fin-band-lead" style="margin-bottom: var(--db-space-3);">FY{{ $summary['fiscal_year'] ?? $fy }}, Checkbook NYC.</p>
                <div class="db-ranked-list">
                    @foreach($cats as $i => $c)
                        <div class="db-ranked-item">
                            <span class="db-ranked-rank">{{ $i + 1 }}</span>
                            <span class="db-ranked-name">{{ \Illuminate\Support\Str::title(\Illuminate\Support\Str::lower($c['category'])) }}</span>
                            <span class="db-ranked-value">{{ $short($c['modified'] ?? 0) }}</span>
                        </div>
                    @endforeach
                </div>
            </section>
        @endif
    </div>
</div>
@endsection

@section('scripts')
	@include('finances.partials.charts-js')
@endsection
