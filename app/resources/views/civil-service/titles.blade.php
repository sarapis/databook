@extends('layout')

{{-- The Civil Service Reform project site's analysis of the title system (owner,
     2026-10-13). Reads `analysis` from api/generate_dashboard.py's file, which the api
     rewrites after every ingest of the titles or the position schedule. The City's
     titles themselves stay on /titles. --}}

@section('head')
    <meta name="description" content="How New York City uses its civil service titles: which are used, which are dormant, and which positions sit outside the City's titles list." />
    @include('civil-service._styles')
@endsection

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
@php
    $ok = is_array($a) && !empty($a['presence']);
    $pres = $ok ? $a['presence'] : [];
    $listed = array_sum(array_column($pres, 'titles'));
    $dormant = $ok ? count($a['dormant']) : 0;
    $used = 0;
    foreach ($pres as $p) { if ($p['positions'] || $p['civil_list']) { $used += $p['titles']; } }
    $up = $ok ? $a['unlisted_positions'] : [];
    $uc = $ok ? $a['unlisted_civil_list'] : [];
    $pct = fn ($n, $d) => $d > 0 ? number_format($n / $d * 100, 0) . '%' : '–';
    $label = function ($p) {
        $on = [];
        if ($p['positions'])   { $on[] = 'positions'; }
        if ($p['civil_list'])  { $on[] = 'people on the Civil List'; }
        if ($p['active_list']) { $on[] = 'an active exam list'; }
        if (!$on) { return 'None of these (dormant)'; }
        return ucfirst(implode(', ', $on));
    };
    $presChart = array_map(fn ($p) => [
        'label' => $label($p),
        'titles' => $p['titles'],
        'dormant' => !($p['positions'] || $p['civil_list'] || $p['active_list']),
    ], $pres);
    // How few titles hold how much of the salaried workforce (modules/titlecoverage; an agency
    // user's suggestion, 2026-11-14). Absent until the dashboard file is regenerated: the old
    // datasets chart stands in.
    $cov = $ok && !empty($a['coverage']['listed']['curve']) ? $a['coverage'] : null;
    $covRows = $cov ? array_map(fn ($s) => ['share' => (int) $s,
        'listed' => $cov['listed']['thresholds'][$s] ?? null,
        'all' => $cov['all']['thresholds'][$s] ?? null], array_keys($cov['listed']['thresholds'])) : [];
    $pub = $ok && strlen($a['publication_date'] ?? '') === 8
        ? \App\Custom\DateText::date($a['publication_date']) : null;
@endphp
<div class="inner_container">
    <div class="container cs-page">
        @include('civil-service._titles-nav')
        <h1>How the City uses its titles</h1>
        @include('project-site._citing')
        <p class="db-page-lead">
            Every City job is filled under a civil service title. The City lists its titles in one
            dataset, schedules positions against them in another, and pays people under them in a
            third. Putting the three together shows how much of the title system is used, and how
            much of the workforce the list leaves out.
        </p>

        @if(!$ok)
            <div class="db-alert db-alert-warning" role="alert">
                <i class="bi bi-exclamation-triangle"></i>
                <div class="db-alert-body">This analysis is not available right now. Please try again shortly.</div>
            </div>
        @else

        <div class="db-stat-grid mb-2">
            <div class="db-stat is-accent">
                <div class="db-stat-label">Titles the City lists</div>
                <div class="db-stat-value">{{ number_format($listed) }}</div>
                <div class="db-stat-sub">{{ number_format($used) }} in use: positions or people</div>
            </div>
            <div class="db-stat">
                <div class="db-stat-label">Dormant titles</div>
                <div class="db-stat-value">{{ number_format($dormant) }}</div>
                <div class="db-stat-sub">no positions, no one on the Civil List, no active list</div>
            </div>
            <div class="db-stat">
                <div class="db-stat-label">Positions outside the list</div>
                <div class="db-stat-value">{{ $pct($up['positions'], $up['of_positions']) }}</div>
                <div class="db-stat-sub">{{ number_format($up['positions']) }} of {{ number_format($up['of_positions']) }} scheduled positions, in {{ number_format($up['codes']) }} codes</div>
            </div>
        </div>
        <p class="text-muted small mb-4">
            <x-db.provenance-mark tier="derived" compact /> Calculated by Databook from the City's
            titles, its <x-db.term slug="position-schedule">position schedule</x-db.term>{{ $pub ? ' (published ' . $pub . ')' : '' }} and the
            {{ $a['civil_list_year'] }} <x-db.term slug="civil-list">Civil List</x-db.term>. <x-db.term slug="civil-service-title">Title codes</x-db.term> are matched after padding to five
            characters: the position schedule drops leading zeros.
        </p>

        <section class="mb-5">
            <div class="db-eyebrow">Use</div>
            <h2>Where each title turns up</h2>
            <p>A title is <x-db.term slug="title-in-use">in use</x-db.term> if positions are scheduled under it or someone on the Civil List holds
                it. An active <x-db.term slug="eligible-list">eligible list</x-db.term> means an exam has produced candidates for it.</p>
            <div class="row">
                <div class="col-lg-7">
                    @if ($cov)
                        <x-db.chart-card class="cs-h300" title="How many titles hold how much of the salaried workforce">
                            <canvas id="coverageChart" role="img" aria-label="Share of salaried staff held by the largest titles, counted from the largest down"></canvas>
                        </x-db.chart-card>
                    @else
                        <x-db.chart-card class="cs-h300" title="Titles, by the datasets they appear in">
                            <canvas id="presenceChart"></canvas>
                        </x-db.chart-card>
                    @endif
                </div>
                <div class="col-lg-5">
                    <x-db.chart-card class="cs-h300" title="Scheduled positions per title">
                        <canvas id="bucketChart"></canvas>
                    </x-db.chart-card>
                </div>
            </div>
            <p class="small text-muted">{{ number_format($a['in_use_no_positions']) }} titles have people
                or an active list but no scheduled positions.</p>
            @if ($cov)
                <h3 class="h5 mt-3" id="coverage">The largest titles hold most of the workforce</h3>
                <x-db.table-wrap>
                    <table class="db-table db-table-striped">
                        <thead><tr><th>Share of salaried staff</th>
                            <th class="db-num">Titles needed, of {{ number_format($cov['listed']['titles']) }} listed titles with salaried staff</th>
                            <th class="db-num">Titles needed, of {{ number_format($cov['all']['titles']) }} codes with salaried staff</th></tr></thead>
                        <tbody>
                        @foreach ($covRows as $r)
                            <tr data-db-item="figure:titles-coverage-{{ $r['share'] }}"><td>{{ $r['share'] }}%</td>
                                <td class="db-num">{{ $r['listed'] !== null ? number_format($r['listed']) : '—' }}</td>
                                <td class="db-num">{{ $r['all'] !== null ? number_format($r['all']) : '—' }}</td></tr>
                        @endforeach
                        </tbody>
                    </table>
                </x-db.table-wrap>
                <p class="small text-muted"><x-db.provenance-mark tier="derived" compact /> Salaried staff: people on the
                    {{ $a['civil_list_year'] }} Civil List paid an annual rate, {{ number_format($cov['listed']['staff']) }} in titles the City lists
                    and {{ number_format($cov['all']['staff']) }} in all codes (the Transit Authority's, CUNY's and the Department of Education's
                    own included). Titles are counted from the largest down; only titles with salaried staff count.
                    The same people are counted on the <a href="{{ route('titles') }}#explorer">titles explorer</a>.</p>
            @endif
        </section>

        <section class="mb-5" id="gaps">
            <div class="db-eyebrow">Gaps</div>
            <h2>Jobs the titles list leaves out</h2>
            <p>{{ $pct($up['positions'], $up['of_positions']) }} of scheduled positions, and
                {{ number_format($uc['people']) }} of the {{ number_format($uc['of_people']) }} people on the
                {{ $a['civil_list_year'] }} Civil List, hold a code the City's titles dataset does not list.
                Teachers, school staff and CUNY faculty are hired under the Department of Education's and
                CUNY's own titles, and the Transit Authority keeps its own. None of these codes appears on
                <a href="{{ route('titles') }}">Civil Service Titles</a>, with a pay band or a specification.</p>
            <div class="row">
                <div class="col-lg-6">
                    <h3 class="h5">Largest codes in the position schedule</h3>
                    <x-db.table-wrap>
                        <table class="db-table db-table-striped">
                            <thead><tr><th>Code</th><th>Title</th><th class="db-num">Positions</th></tr></thead>
                            <tbody>
                            @foreach($up['top'] as $r)
                                <tr><td class="cs-code">{{ $r['code'] }}</td><td>{{ $r['title'] }}</td><td class="db-num">{{ number_format($r['positions']) }}</td></tr>
                            @endforeach
                            </tbody>
                        </table>
                    </x-db.table-wrap>
                </div>
                <div class="col-lg-6">
                    <h3 class="h5">Civil List, {{ $a['civil_list_year'] }}: people in unlisted codes</h3>
                    <x-db.table-wrap>
                        <table class="db-table db-table-striped">
                            <thead><tr><th>Agency</th><th class="db-num">Codes</th><th class="db-num">People</th></tr></thead>
                            <tbody>
                            @foreach($uc['agencies'] as $r)
                                <tr><td>{{ $r['agency'] }}</td><td class="db-num">{{ number_format($r['codes']) }}</td><td class="db-num">{{ number_format($r['people']) }}</td></tr>
                            @endforeach
                            </tbody>
                        </table>
                    </x-db.table-wrap>
                </div>
            </div>
        </section>

        <section class="mb-5" id="dormant">
            <div class="db-eyebrow">Consolidation</div>
            <h2>Dormant titles</h2>
            <p>{{ number_format($dormant) }} of the {{ number_format($listed) }} titles the City lists have no
                scheduled positions, no one on the {{ $a['civil_list_year'] }} Civil List and no active
                eligible list. They are the first candidates to retire or merge. Some are kept on purpose
                (a title held open for a future exam), which the data cannot show.</p>
            <x-db.table-wrap>
                <table class="db-table db-table-striped db-dt">
                    <thead><tr><th>Code</th><th>Title</th><th>Specification</th></tr></thead>
                    <tbody>
                    @foreach($a['dormant'] as $r)
                        <tr>
                            <td class="cs-code"><a href="{{ route('title', ['id' => $r['code']]) }}">{{ $r['code'] }}</a></td>
                            <td>{{ $r['title'] }}</td>
                            <td data-order="{{ $r['spec'] ? ($r['effective'] ? substr($r['effective'], -4) : '9999') : '0' }}">{{ $r['spec'] ? ($r['effective'] ? 'Dated ' . $r['effective'] : 'Yes, undated') : 'None released' }}</td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </x-db.table-wrap>
        </section>

        <p class="small text-muted">
            Sources: <a href="https://data.cityofnewyork.us/d/nzjr-3966" rel="nofollow">NYC Civil Service Titles</a>,
            <a href="https://data.cityofnewyork.us/d/f4wx-5ve6" rel="nofollow">position schedule</a>,
            <a href="https://data.cityofnewyork.us/d/ye3c-m4ga" rel="nofollow">Civil List</a> and
            <a href="https://data.cityofnewyork.us/d/vx8i-nprf" rel="nofollow">active eligible lists</a>.
            The titles themselves are listed on <a href="{{ route('titles') }}">Civil Service Titles</a>.
        </p>
        @endif
    </div>
</div>
@endsection

@section('scripts')
@if($ok)
@include('sub.chartjs')
<script>
document.addEventListener('DOMContentLoaded', function () {
    if (!window.Chart) { return; }
    if (window.DBChart) { DBChart.apply(Chart); }
    var navy = window.DBChart ? DBChart.navy : '#162e51';
    var grey = window.DBChart ? DBChart.sliceOther : '#b8bfc6';
    var cov = @json($cov);
    if (cov && document.getElementById('coverageChart')) {
        var line = function (b, color, label) {
            return { label: label, data: b.curve.map(function (p) { return { x: p[0], y: p[1] }; }),
                     borderColor: color, backgroundColor: color, pointRadius: 0, borderWidth: 2.5, tension: 0.15 };
        };
        new Chart(document.getElementById('coverageChart'), {
            type: 'line',
            data: { datasets: [line(cov.listed, navy, 'Titles the City lists'),
                               line(cov.all, window.DBChart ? DBChart.accent : '#2491ff', 'All codes')] },
            options: { maintainAspectRatio: false, parsing: false,
                       plugins: { legend: { position: 'bottom' },
                                  tooltip: { callbacks: { label: function (c) { return c.dataset.label + ': the largest ' + c.parsed.x.toLocaleString() + ' titles hold ' + c.parsed.y.toFixed(1) + '%'; } } } },
                       scales: { x: { type: 'logarithmic', min: 1, title: { display: true, text: 'Largest titles, counted from the top (log scale)' },
                                      ticks: { callback: function (v) { return [1, 10, 100, 1000].indexOf(v) >= 0 ? v.toLocaleString() : ''; } } },
                                 y: { min: 0, max: 100, title: { display: true, text: 'Share of salaried staff' },
                                      ticks: { callback: function (v) { return v + '%'; } } } } }
        });
    }
    var pres = @json($presChart);
    if (document.getElementById('presenceChart')) new Chart(document.getElementById('presenceChart'), {
        type: 'bar',
        data: { labels: pres.map(function (p) { return p.label; }),
                datasets: [{ data: pres.map(function (p) { return p.titles; }),
                             backgroundColor: pres.map(function (p) { return p.dormant ? grey : navy; }), borderRadius: 4 }] },
        options: { indexAxis: 'y', maintainAspectRatio: false, plugins: { legend: { display: false } },
                   scales: { x: { title: { display: true, text: 'Titles' } } } }
    });
    var b = @json($a['buckets']);
    new Chart(document.getElementById('bucketChart'), {
        type: 'bar',
        data: { labels: b.map(function (r) { return r.label; }),
                datasets: [{ data: b.map(function (r) { return r.titles; }), backgroundColor: navy, borderRadius: 4 }] },
        options: { maintainAspectRatio: false, plugins: { legend: { display: false } },
                   scales: { x: { title: { display: true, text: 'Scheduled positions' } },
                             y: { title: { display: true, text: 'Titles' } } } }
    });
});
</script>
@endif
@endsection
