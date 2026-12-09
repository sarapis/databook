@extends('layout')

@section('menubar')
	@include('sub.menubar')
@endsection

{{-- ============================================================
     /finances/payroll: what the City pays its workforce, from NYC Open Data's Citywide
     Payroll (owner, 2026-10-27). Not Checkbook's payroll feed: it files uniformed
     overtime under "other" (FY2025 NYPD overtime $145M there, $1.09B in Open Data), so
     its overtime figure leaves out most of the City's. The same source as each agency's
     Workforce tab, so the two agree. Leads with the payroll book (the overview's band),
     then by agency (grouped by organisation, linked to its Workforce tab), top titles,
     and the pay-by-title explorer. Computes nothing.
     ============================================================ --}}
@php
    $short = \App\Custom\Money::short(...);
    $fy = $payroll['fiscal_year'] ?? $payroll['latest_year'] ?? null;
    $years = array_column($payroll['by_year'] ?? [], 'year');
    $rows = $agencies['data'] ?? [];
    $byNumber = (bool) array_filter($rows, fn ($r) => !empty($r['named_by_payroll_number']));
    $titles = $payroll['by_title'] ?? [];
    $rf = $recFilters ?? [];
    $recRows = $records['data'] ?? [];
    $rpage = (int) ($records['page'] ?? 1); $rpages = (int) ($records['pages'] ?? 1);
    $rtotal = (int) ($records['total'] ?? count($recRows));
    $active = array_filter(['q' => $rf['q'] ?? '', 'agency' => $rf['agency'] ?? '', 'fiscal_year' => $rf['fiscal_year'] ?? '',
        'sort' => $rf['sort'] ?? '', 'order' => $rf['order'] ?? ''], fn ($v) => $v !== '' && $v !== null);
    $base = route('finances.payroll');
    $pageUrl = fn ($p) => $base . '?' . http_build_query(array_merge($active, ['page' => $p]));
    $exportUrl = \App\Custom\DatabookAPI::url('/oce/payroll/records/export?' . http_build_query(array_merge(['fiscal_year' => $fy], $active)));
    $sorts = ['total_pay' => 'Total pay', 'overtime' => 'Overtime', 'regular' => 'Regular pay', 'people' => 'People',
              'avg_annual_base' => 'Average annual salary', 'title' => 'Title (A–Z)'];
    $wf = fn ($orgId, $name) => route('orgSection', ['id' => $orgId, 'orgslug' => \Illuminate\Support\Str::slug($name), 'section' => 'workforce']);
@endphp

@section('content')
@include('finances.partials.styles')
<div class="inner_container">
    <div class="container" style="padding-bottom: var(--db-space-6);">
        <x-db.page-head title="Payroll"
            description="What the City pays the people it employs: regular pay, overtime and other pay, by agency and title. No names." />
        @if($years)
            <form class="fin-year" method="get" action="{{ $base }}">
                <h2>FY{{ $fy }}</h2>
                <label class="visually-hidden" for="finYear">Fiscal year</label>
                <select id="finYear" name="fiscal_year" class="form-select form-select-sm" style="width: auto;" onchange="this.form.submit()">
                    @foreach(array_reverse($years) as $y)<option value="{{ $y }}" @selected($y == $fy)>FY{{ $y }}</option>@endforeach
                </select>
                <noscript><button class="db-btn db-btn-secondary db-btn-sm">Show</button></noscript>
            </form>
        @endif

        @include('finances.partials.payroll-book', ['bookChart' => 'payrollBook'])

        <div class="db-alert db-alert-info mt-3" style="display: flex; gap: var(--db-space-2);">
            <i class="bi bi-info-circle" aria-hidden="true"></i>
            <div><strong>Why NYC Open Data's payroll.</strong> Checkbook NYC also publishes the payroll, but files police officers' and
                firefighters' overtime under "other pay", so its overtime figure leaves out most of the City's. Each agency's Workforce tab
                reads the same payroll as this page.</div>
        </div>

        <section class="fin-band" aria-labelledby="pay-ag-h">
            <h2 id="pay-ag-h" class="fin-band-title">By agency</h2>
            <p class="fin-band-lead" style="margin-bottom: var(--db-space-3);">FY{{ $fy }}. An agency opens its Workforce tab: people paid, starts and separations, titles.
                @if($byNumber)
                    The City published this year's payroll without agency names, so each record is filed under the agency its payroll number named in earlier years.
                    <x-db.provenance-mark tier="derived"><dl><dt>How</dt><dd>The payroll number is the City's code for the paying agency. A record with no agency name takes the agency its payroll number named in the newest year the City published one.</dd></dl></x-db.provenance-mark>
                @endif
            </p>
            @if($rows)
                <div class="db-table-wrap fin-table-wrap">
                    <table class="db-table">
                        <thead><tr><th>Agency</th><th class="fin-num">Total pay</th><th class="fin-num">Regular</th><th class="fin-num">Overtime</th>
                            <th class="fin-num">Other</th><th class="fin-num">People</th></tr></thead>
                        <tbody>
                            @foreach($rows as $r)
                                <tr>
                                    <td class="fw-semibold">@if($r['org_id'] ?? null)<a href="{{ $wf($r['org_id'], $r['name'] ?? $r['agency']) }}">{{ $r['name'] ?? $r['agency'] }}</a>@else{{ $r['agency'] }}@endif</td>
                                    <td class="fin-num" data-order="{{ $r['total_pay'] }}">{{ $short($r['total_pay']) }}</td>
                                    <td class="fin-num" data-order="{{ $r['regular'] }}">{{ $short($r['regular']) }}</td>
                                    <td class="fin-num" data-order="{{ $r['overtime'] }}">{{ $short($r['overtime']) }}</td>
                                    <td class="fin-num" data-order="{{ $r['other'] }}">{{ $short($r['other']) }}</td>
                                    <td class="fin-num">{{ number_format($r['people']) }}</td>
                                </tr>
                            @endforeach
                        </tbody>
                    </table>
                </div>
            @else
                <x-db.empty title="Payroll by agency is not available right now." />
            @endif
        </section>

        @if($titles)
            <section class="fin-band" aria-labelledby="pay-t-h">
                <h2 id="pay-t-h" class="fin-band-title">Titles with the most pay</h2>
                <p class="fin-band-lead" style="margin-bottom: var(--db-space-3);">FY{{ $fy }}, every agency together.</p>
                <div class="db-ranked-list">
                    @foreach($titles as $i => $t)
                        <div class="db-ranked-item">
                            <span class="db-ranked-rank">{{ $i + 1 }}</span>
                            <span class="db-ranked-name">{{ $t['title'] }}<span class="text-muted" style="font-size: var(--db-text-2xs);"> · {{ number_format($t['people']) }} people</span></span>
                            <span class="db-ranked-value">{{ $short($t['total_pay']) }}</span>
                        </div>
                    @endforeach
                </div>
            </section>
        @endif

        <section class="fin-band" aria-labelledby="pay-x-h">
            <div class="d-flex align-items-center flex-wrap mb-2" style="gap: var(--db-space-2);">
                <h2 id="pay-x-h" class="fin-band-title mb-0">Pay by title and agency</h2>
                <span class="db-badge db-badge-neutral">{{ number_format($rtotal) }} row{{ $rtotal == 1 ? '' : 's' }}</span>
                <a href="{{ $exportUrl }}" class="db-btn db-btn-outline db-btn-sm ms-auto"><i class="bi bi-download"></i> Export CSV</a>
            </div>
            <form method="GET" action="{{ $base }}" class="db-filter-bar mb-3">
                <input class="db-input" type="search" name="q" value="{{ $rf['q'] ?? '' }}" placeholder="Search title or agency…" style="min-width: 240px;" autocomplete="off">
                <select class="db-select" name="sort" aria-label="Sort by">
                    @foreach($sorts as $k => $lbl)<option value="{{ $k }}" @selected(($rf['sort'] ?? 'total_pay') === $k)>{{ $lbl }}</option>@endforeach
                </select>
                <select class="db-select" name="order" aria-label="Order">
                    <option value="desc" @selected(($rf['order'] ?? 'desc') === 'desc')>High → low</option>
                    <option value="asc" @selected(($rf['order'] ?? '') === 'asc')>Low → high</option>
                </select>
                @if(($rf['agency'] ?? '') !== '')<input type="hidden" name="agency" value="{{ $rf['agency'] }}">@endif
                @if(($rf['fiscal_year'] ?? '') !== '' && $rf['fiscal_year'] !== null)<input type="hidden" name="fiscal_year" value="{{ $rf['fiscal_year'] }}">@endif
                <button type="submit" class="db-btn db-btn-primary">Apply</button>
                @if(count($active))<a href="{{ $base }}" class="db-btn db-btn-outline">Clear</a>@endif
            </form>
            <div class="db-table-wrap fin-table-wrap">
                <table class="db-table">
                    <thead><tr><th>Title</th><th>Agency</th><th class="fin-num">Total pay</th><th class="fin-num">Overtime</th>
                        <th class="fin-num">Average annual salary</th><th class="fin-num">People</th></tr></thead>
                    <tbody>
                        @forelse($recRows as $r)
                            <tr>
                                <td class="fw-semibold">{{ $r['title'] ?? '—' }}</td>
                                <td class="text-muted">{{ $r['agency'] ?? '—' }}</td>
                                <td class="fin-num">{{ $short($r['total_pay'] ?? 0) }}</td>
                                <td class="fin-num">{{ $short($r['overtime'] ?? 0) }}</td>
                                <td class="fin-num">{{ ($r['avg_annual_base'] ?? null) ? $short($r['avg_annual_base']) : '—' }}</td>
                                <td class="fin-num">{{ number_format($r['people'] ?? 0) }}</td>
                            </tr>
                        @empty
                            <tr><td colspan="6" class="text-muted text-center py-4">No rows match your filters.</td></tr>
                        @endforelse
                    </tbody>
                </table>
            </div>
            @if($rpages > 1)
                <div class="d-flex align-items-center justify-content-center mt-3" style="gap: var(--db-space-1);">
                    <a class="db-page {{ $rpage <= 1 ? 'is-disabled' : '' }}" href="{{ $rpage <= 1 ? '#' : $pageUrl(max($rpage - 1, 1)) }}">Previous</a>
                    <span class="db-page is-disabled">Page {{ number_format($rpage) }} of {{ number_format($rpages) }}</span>
                    <a class="db-page {{ $rpage >= $rpages ? 'is-disabled' : '' }}" href="{{ $rpage >= $rpages ? '#' : $pageUrl(min($rpage + 1, $rpages)) }}">Next</a>
                </div>
            @endif
            <p class="fin-note">The payroll has no employee ID, so a person is a name plus agency start date, counted once within each agency.
                The average annual salary is over salaries paid per year; hourly and daily rates are not averaged in.</p>
        </section>
    </div>
</div>
@endsection

@section('scripts')
	@include('finances.partials.charts-js')
@endsection
