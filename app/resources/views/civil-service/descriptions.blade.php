@extends('layout')

{{-- The Civil Service Reform project site's analysis of DCAS's title specifications
     (owner, 2026-10-13). Which titles have a specification comes from the specs DCAS
     released under FOIL (scripts/rebuild-titles-analysis.py); use comes from the
     position schedule and the Civil List. Reads `analysis` from
     api/generate_dashboard.py's file. --}}

@section('head')
    <meta name="description" content="Which New York City civil service titles have a published specification, how old the specifications are, and which jobs have none." />
    @include('civil-service._styles')
@endsection

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
@php
    $ok = is_array($a) && !empty($a['specs']);
    $sp = $ok ? $a['specs'] : [];
    $pct = fn ($n, $d) => $d > 0 ? number_format($n / $d * 100, 0) . '%' : '–';
    $old = $ok ? $a['pre1990_in_use'] : [];
    // Positions in titles with no specification, by agency: the ten largest and the rest.
    $byAgency = $ok ? $a['missing_by_agency'] : [];
    $topAgency = array_slice($byAgency, 0, 10);
    $restAgency = array_slice($byAgency, 10);
    $restSum = array_sum(array_column($restAgency, 'positions'));
    $agencyChart = array_map(fn ($r) => ['label' => $r['agency'], 'value' => (int) $r['positions'], 'other' => false], $topAgency);
    if ($restAgency) {
        $agencyChart[] = ['label' => count($restAgency) . ' other agencies', 'value' => (int) $restSum, 'other' => true];
    }
@endphp
<div class="inner_container">
    <div class="container cs-page">
        @include('civil-service._titles-nav')
        <h1>Title specifications</h1>
        @include('project-site._citing')
        <p class="db-page-lead">
            A title specification is DCAS's official description of a civil service title: its duties,
            typical tasks, qualifications and lines of promotion. The City does not publish them as data.
            DCAS released them under a Freedom of Information request, and Databook read
            {{ number_format($sp['files'] ?? 0) }} into fields; each is on its title's page, and all of them are in the
            <a href="https://title-viewer.wegov.nyc" rel="nofollow">title viewer</a>.
        </p>

        @if(!$ok)
            <div class="db-alert db-alert-warning" role="alert">
                <i class="bi bi-exclamation-triangle"></i>
                <div class="db-alert-body">This analysis is not available right now. Please try again shortly.</div>
            </div>
        @else

        <div class="db-stat-grid mb-2">
            <div class="db-stat is-accent">
                <div class="db-stat-label">Titles in use with a specification</div>
                <div class="db-stat-value">{{ $pct($sp['used_with_spec'], $sp['used_titles']) }}</div>
                <div class="db-stat-sub">{{ number_format($sp['used_with_spec']) }} of {{ number_format($sp['used_titles']) }} titles with positions or people</div>
            </div>
            <div class="db-stat">
                <div class="db-stat-label">People covered</div>
                <div class="db-stat-value">{{ $pct($sp['people_with_spec'], $sp['of_listed_people']) }}</div>
                <div class="db-stat-sub">{{ number_format($sp['people_with_spec']) }} of {{ number_format($sp['of_listed_people']) }} on the {{ $a['civil_list_year'] }} Civil List in listed titles</div>
            </div>
            <div class="db-stat">
                <div class="db-stat-label">Specifications from before 1990, still in use</div>
                <div class="db-stat-value">{{ number_format($old['titles']) }}</div>
                <div class="db-stat-sub">covering {{ number_format($old['people']) }} people</div>
            </div>
        </div>
        <p class="text-muted small mb-4">
            <x-db.provenance-mark tier="derived" compact /> Calculated by Databook. Measured against the
            {{ number_format($sp['of_titles']) }} titles in the City's titles dataset; the Department of
            Education's, CUNY's and the Transit Authority's own titles are outside it
            (<a href="{{ route('civil-service.titles') }}#gaps">Titles</a>).
            {{ number_format($sp['not_in_titles']) }} of the released specifications are for codes the dataset no longer lists.
        </p>

        <section class="mb-5">
            <div class="db-eyebrow">Gaps</div>
            {{-- "released": every title has a specification; these are the ones DCAS has not released (an agency user, 2026-11-14). --}}
            <h2>Titles in use with no released specification</h2>
            <p>{{ number_format(count($a['missing_specs'])) }} titles hold positions or people and have no
                specification among those released. The largest is Police Officer: its night-shift and
                detective variants are titles of their own, and none came with a specification. Whether
                specifications exist for these titles and were not released, or were never written, is a
                question for DCAS.</p>
            <div class="row">
                <div class="col-lg-7">
                    <x-db.table-wrap>
                        <table class="db-table db-table-striped db-dt">
                            <thead><tr><th>Code</th><th>Title</th><th class="db-num">Positions</th><th class="db-num">People ({{ $a['civil_list_year'] }})</th></tr></thead>
                            <tbody>
                            @foreach($a['missing_specs'] as $r)
                                <tr>
                                    <td class="cs-code"><a href="{{ route('title', ['id' => $r['code']]) }}">{{ $r['code'] }}</a></td>
                                    <td>{{ $r['title'] }}</td>
                                    <td class="db-num" data-order="{{ $r['positions'] }}">{{ number_format($r['positions']) }}</td>
                                    <td class="db-num" data-order="{{ $r['people'] }}">{{ number_format($r['people']) }}</td>
                                </tr>
                            @endforeach
                            </tbody>
                        </table>
                    </x-db.table-wrap>
                </div>
                <div class="col-lg-5">
                    <x-db.chart-card class="cs-h380" title="Scheduled positions in titles with no released specification, by agency">
                        <canvas id="agencyChart"></canvas>
                    </x-db.chart-card>
                </div>
            </div>
        </section>

        <section class="mb-5">
            <div class="db-eyebrow">Age</div>
            <h2>How old the specifications are</h2>
            <p>Half of the dated specifications for titles in use took effect in
                {{ $a['median_spec_year_in_use'] }} or earlier. {{ number_format($old['titles']) }} took effect before
                1990 and still cover {{ number_format($old['people']) }} people; the table below lists the oldest first.</p>
            <x-db.chart-card class="cs-h300" title="Specifications by the decade they took effect">
                        <canvas id="decadeChart"></canvas>
            </x-db.chart-card>
            <h3 class="h5 mt-4">Oldest specifications still in use</h3>
            <x-db.table-wrap>
                <table class="db-table db-table-striped db-dt">
                    <thead><tr><th>Code</th><th>Title</th><th>Took effect</th><th class="db-num">Positions</th><th class="db-num">People ({{ $a['civil_list_year'] }})</th></tr></thead>
                    <tbody>
                    @foreach($a['oldest_in_use'] as $r)
                        <tr>
                            <td class="cs-code"><a href="{{ route('titleSection', ['id' => $r['code'], 'section' => 'description']) }}">{{ $r['code'] }}</a></td>
                            <td>{{ $r['title'] }}</td>
                            <td data-order="{{ \App\Custom\DateText::order($r['effective']) }}">{{ \App\Custom\DateText::date($r['effective']) }}</td>
                            <td class="db-num" data-order="{{ $r['positions'] }}">{{ number_format($r['positions']) }}</td>
                            <td class="db-num" data-order="{{ $r['people'] }}">{{ number_format($r['people']) }}</td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </x-db.table-wrap>
        </section>

        <p class="small text-muted">
            Sources: title specifications released by DCAS under the Freedom of Information Law
            (<a href="https://title-viewer.wegov.nyc" rel="nofollow">title viewer</a>);
            <a href="https://data.cityofnewyork.us/d/nzjr-3966" rel="nofollow">NYC Civil Service Titles</a>,
            <a href="https://data.cityofnewyork.us/d/f4wx-5ve6" rel="nofollow">position schedule</a> and
            <a href="https://data.cityofnewyork.us/d/ye3c-m4ga" rel="nofollow">Civil List</a>.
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
    var accent = window.DBChart ? DBChart.accent : '#2491ff';
    var grey = window.DBChart ? DBChart.sliceOther : '#b8bfc6';
    var ag = @json($agencyChart);
    new Chart(document.getElementById('agencyChart'), {
        type: 'bar',
        data: { labels: ag.map(function (r) { return r.label; }),
                datasets: [{ data: ag.map(function (r) { return r.value; }),
                             backgroundColor: ag.map(function (r) { return r.other ? grey : navy; }), borderRadius: 4 }] },
        options: { indexAxis: 'y', maintainAspectRatio: false, plugins: { legend: { display: false } },
                   scales: { x: { title: { display: true, text: 'Scheduled positions' } },
                             y: { ticks: { callback: function (v) { var l = this.getLabelForValue(v);
                                  return l.length > 30 ? l.slice(0, 29) + '…' : l; } } } } }
    });
    var d = @json($a['spec_decades']);
    new Chart(document.getElementById('decadeChart'), {
        type: 'bar',
        data: { labels: d.map(function (r) { return r.decade; }),
                datasets: [
                    { label: 'For a title in use', data: d.map(function (r) { return r.in_use; }), backgroundColor: navy, borderRadius: 4 },
                    { label: 'For a title not in use', data: d.map(function (r) { return r.specs - r.in_use; }), backgroundColor: grey, borderRadius: 4 }
                ] },
        options: { maintainAspectRatio: false,
                   scales: { x: { stacked: true }, y: { stacked: true, title: { display: true, text: 'Specifications' } } } }
    });
});
</script>
@endif
@endsection
