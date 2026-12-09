@extends('layout')

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
<div class="inner_container">
    <div class="container" style="padding-bottom: var(--db-space-5);">

        <x-db.page-head title="Procurement" class="mb-3"
            description="The City's contracts, solicitations and vendors, from the Mayor's Office of Contract Services, NYC Open Data and Checkbook NYC.">
            <x-slot:actions>
                <a href="{{ route('procurement.review-priority') }}" class="db-btn db-btn-outline db-btn-sm">Contracts worth a closer look</a>
                <a href="{{ route('procurement.datasources') }}" class="db-btn db-btn-outline db-btn-sm">How this section is built</a>
            </x-slot:actions>
        </x-db.page-head>

        {{-- Summary stats. A failed or slow call shows a dash and says so, never zeros
             (ProcurementController::index, $statsUnavailable). --}}
        @php
            $na = $statsUnavailable ?? false;
            $tile = fn ($k) => $na ? '—' : number_format($stats[$k] ?? 0);
        @endphp
        @if ($na)
            <div class="db-alert db-alert-warning mb-3"><div class="db-alert-body">The contract and spending figures are not available right now. Try again in a minute.</div></div>
        @endif
        <div class="db-stat-grid mb-5">
            <a href="{{ route('procurement.contracts') }}" class="db-stat" style="text-decoration:none;">
                <div class="db-stat-label">Contracts</div>
                <div class="db-stat-value">{{ $tile('contracts') }}</div>
            </a>
            <a href="{{ route('procurement.vendors') }}" class="db-stat" style="text-decoration:none;">
                <div class="db-stat-label">Vendors</div>
                <div class="db-stat-value">{{ $tile('vendors') }}</div>
            </a>
            <a href="{{ route('procurement.solicitations') }}" class="db-stat" style="text-decoration:none;">
                <div class="db-stat-label">Solicitations</div>
                <div class="db-stat-value">{{ $tile('solicitations') }}</div>
            </a>
            <a href="{{ route('orgs') }}" class="db-stat" style="text-decoration:none;">
                <div class="db-stat-label">Agencies</div>
                <div class="db-stat-value">{{ $tile('agencies') }}</div>
            </a>
            <a href="{{ route('procurement.transactions') }}" class="db-stat is-accent" style="text-decoration:none;">
                <div class="db-stat-label">Total Spending @include('procurement.partials.source_badge', ['source' => 'checkbook'])</div>
                <div class="db-stat-value">{{ ($na || ($stats['spending'] ?? null) === null) ? '—' : '$' . number_format($stats['spending'] / 1e9, 1) . 'B' }}</div>
            </a>
        </div>

        {{-- Featured Research --}}
        <h3 class="mb-3">Featured Research</h3>
        <div class="db-card mb-5" style="overflow:hidden;">
            <div class="row g-0">
                <div class="col-md-8 d-flex align-items-center" style="background:var(--db-primary); color:var(--db-white); padding:var(--db-space-5);">
                    <div>
                        <h2 style="color:var(--db-white);" class="mb-3">Digital Service Reform</h2>
                        <p class="mb-4" style="color:var(--db-text-on-navy-muted); font-size:var(--db-text-md);">An in-depth analysis of who is selling digital services to NYC, what those services entail, when contracts expire, and identifying renewal risks.</p>
                        <a href="{{ route('research.digital-reform') }}" class="db-btn db-btn-primary db-btn-lg">Explore Project</a>
                    </div>
                </div>
                <div class="col-md-4 d-flex align-items-center justify-content-center" style="background:var(--db-navy-050); padding:var(--db-space-4); color:var(--db-gray-400);">
                    <i class="bi bi-laptop" style="font-size: 5rem;"></i>
                </div>
            </div>
        </div>

        {{-- Insights Dashboard --}}
        <h3 class="mb-3">Insights</h3>

        <div class="db-chart-card mb-4">
            <div class="db-chart-head"><span class="db-chart-title">Spending Trends @include('procurement.partials.source_badge', ['source' => 'checkbook'])</span></div>
            <div class="db-chart-body" style="height: 300px;"><canvas id="timeChart"></canvas></div>
        </div>

        {{-- ⚠ Committed money only, each contract once (audit B2): a master agreement's
             registered amount is not money committed, so it is stated here, apart. --}}
        @php $regAmt = $stats['registered_amount'] ?? null; $regN = $stats['registered_amount_count'] ?? null; @endphp
        <p class="db-text-muted mb-3" style="font-size: var(--db-text-sm);">The four charts below show committed money on registered contracts, each contract counted once.@if(!$na && $regAmt !== null && $regN) Master agreements are not in them: their registered amounts, ${{ number_format($regAmt / 1e9, 1) }}B across {{ number_format($regN) }} agreements, are not money committed.@endif</p>

        <div class="row">
            <div class="col-md-6 mb-4">
                <div class="db-chart-card h-100">
                    <div class="db-chart-head"><span class="db-chart-title">Top Agencies (Committed) @include('procurement.partials.source_badge', ['source' => 'mocs'])</span></div>
                    <div class="db-chart-body" style="height: 250px;"><canvas id="agencyChart"></canvas></div>
                </div>
            </div>
            <div class="col-md-6 mb-4">
                <div class="db-chart-card h-100">
                    <div class="db-chart-head"><span class="db-chart-title">Top Vendors (Committed) @include('procurement.partials.source_badge', ['source' => 'mocs'])</span></div>
                    <div class="db-chart-body" style="height: 250px;"><canvas id="vendorChart"></canvas></div>
                </div>
            </div>
        </div>

        <div class="row">
            <div class="col-md-6 mb-4">
                <div class="db-chart-card h-100">
                    <div class="db-chart-head"><span class="db-chart-title">Top Industries (Committed) @include('procurement.partials.source_badge', ['source' => 'mocs'])</span></div>
                    <div class="db-chart-body" style="height: 280px;"><canvas id="industryChart"></canvas></div>
                </div>
            </div>
            <div class="col-md-6 mb-4">
                <div class="db-chart-card h-100">
                    <div class="db-chart-head"><span class="db-chart-title">Procurement Methods (Committed) @include('procurement.partials.source_badge', ['source' => 'mocs'])</span></div>
                    <div class="db-chart-body" style="height: 280px;"><canvas id="methodChart"></canvas></div>
                </div>
            </div>
        </div>

        {{-- ⚠ THE CAPITAL SECTION MOVED TO /projects (owner request, 2026-09-09).
             It was added here 2026-07-13 (`eaad8a9`) when no rebuilt capital
             section existed and CheckbookNYC published no capital feed, so a
             procurement page was the only place those figures could live. With
             /projects and /projects/about built it was the same numbers in two
             places — which is exactly what produced the 5,128-vs-12,929
             disagreement between this page and the rebuilt Overview.
             ⚠ `$capital` and `$capitalSpend` are no longer passed by
             ProcurementController either; a view-data key kept for a block that
             no longer exists is how a payload quietly goes stale. --}}

        {{-- Quick Actions --}}
        <h3 class="mb-3 mt-4">Explore Data</h3>
        <div class="row">
            <div class="col-md-4 mb-3">
                <a href="{{ route('procurement.vendors') }}" class="db-btn db-btn-outline db-btn-lg w-100"><i class="bi bi-building"></i> Search Vendors</a>
            </div>
            <div class="col-md-4 mb-3">
                <a href="{{ route('procurement.contracts') }}" class="db-btn db-btn-outline db-btn-lg w-100"><i class="bi bi-file-earmark-text"></i> Search Contracts</a>
            </div>
            <div class="col-md-4 mb-3">
                <a href="{{ route('procurement.solicitations') }}" class="db-btn db-btn-outline db-btn-lg w-100"><i class="bi bi-megaphone"></i> Browse Solicitations</a>
            </div>
        </div>

    </div>
</div>

<script>
    // Hydrate the capital mini-dashboard tiles from precomputed homepage stats,
    // using the same globStatView() formatter (gs_finshort/gs_thousandscomma) the
    // /projects/capital page uses, so figures match exactly.
    $(function () {
        try { globStatView(@json($globStats ?? [])); } catch (e) { console.warn('capital stats hydrate failed', e); }
    });
</script>
@include('sub.chartjs')
<script>
    DBChart.apply(Chart);

    document.addEventListener('DOMContentLoaded', function() {
        const money = DBChart.money;
        const commonOptions = {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { position: 'bottom' },
                tooltip: {
                    callbacks: {
                        label: function(context) {
                            let label = context.dataset.label || '';
                            if (label) { label += ': '; }
                            const val = context.parsed.y !== undefined && context.parsed.y !== null ? context.parsed.y : context.parsed;
                            label += new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 }).format(val);
                            return label;
                        }
                    }
                }
            }
        };

        // Time Chart (Line with area)
        new Chart(document.getElementById('timeChart'), {
            type: 'line',
            data: {
                labels: {{ Js::from($stats['charts']['time']['labels'] ?? []) }},
                datasets: [{
                    label: 'Total Spending',
                    data: {{ Js::from($stats['charts']['time']['values'] ?? []) }},
                    borderColor: DBChart.accent,
                    backgroundColor: DBChart.accentFill,
                    borderWidth: 2, fill: true, tension: 0.3, pointRadius: 3, pointHoverRadius: 6
                }]
            },
            options: { ...commonOptions, plugins: { ...commonOptions.plugins, legend: { display: false } },
                scales: { y: { beginAtZero: true, grid: { color: DBChart.grid }, ticks: { callback: money } }, x: { grid: { display: false } } }
            }
        });

        // Top Agencies (Horizontal Bar)
        new Chart(document.getElementById('agencyChart'), {
            type: 'bar',
            data: {
                labels: {{ Js::from($stats['charts']['agencies']['labels'] ?? []) }},
                datasets: [{ label: 'Committed', data: {{ Js::from($stats['charts']['agencies']['values'] ?? []) }}, backgroundColor: DBChart.navy, borderRadius: 4 }]
            },
            options: { ...commonOptions, indexAxis: 'y',
                scales: { x: { grid: { color: DBChart.grid }, ticks: { callback: money } }, y: { grid: { display: false } } },
                plugins: { ...commonOptions.plugins, legend: { display: false } }
            }
        });

        // Top Vendors (Horizontal Bar)
        new Chart(document.getElementById('vendorChart'), {
            type: 'bar',
            data: {
                labels: {{ Js::from($stats['charts']['vendors']['labels'] ?? []) }},
                datasets: [{ label: 'Committed', data: {{ Js::from($stats['charts']['vendors']['values'] ?? []) }}, backgroundColor: DBChart.accent, borderRadius: 4 }]
            },
            options: { ...commonOptions, indexAxis: 'y',
                scales: { x: { grid: { color: DBChart.grid }, ticks: { callback: money } }, y: { grid: { display: false } } },
                plugins: { ...commonOptions.plugins, legend: { display: false } }
            }
        });

        // Industries (Doughnut)
        const industryLabels = {{ Js::from($stats['charts']['industries']['labels'] ?? []) }};
        const industryValues = {{ Js::from($stats['charts']['industries']['values'] ?? []) }};
        if (industryLabels.length > 0) {
            new Chart(document.getElementById('industryChart'), {
                type: 'doughnut',
                data: { labels: industryLabels, datasets: [{ data: industryValues, backgroundColor: DBChart.palette, borderWidth: 1 }] },
                options: { responsive: true, maintainAspectRatio: false,
                    plugins: { legend: { position: 'right', labels: { boxWidth: 12, font: { size: 10 }, padding: 8 } },
                        tooltip: { callbacks: { label: ctx => '$' + ctx.raw.toLocaleString() } } } }
            });
        }

        // Procurement Methods (Doughnut)
        const methodLabels = {{ Js::from($stats['charts']['methods']['labels'] ?? []) }};
        const methodValues = {{ Js::from($stats['charts']['methods']['values'] ?? []) }};
        if (methodLabels.length > 0) {
            new Chart(document.getElementById('methodChart'), {
                type: 'doughnut',
                data: { labels: methodLabels, datasets: [{ data: methodValues, backgroundColor: DBChart.palette, borderWidth: 1 }] },
                options: { responsive: true, maintainAspectRatio: false,
                    plugins: { legend: { position: 'right', labels: { boxWidth: 12, font: { size: 10 }, padding: 8 } },
                        tooltip: { callbacks: { label: ctx => '$' + ctx.raw.toLocaleString() } } } }
            });
        }
    });
</script>
@endsection
