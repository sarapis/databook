@extends('layouts.workspace')

@section('content')
{{-- /admin/usage/traffic (UsageAdmin::traffic): page requests to databook.nyc, counted by
     scripts/timing-rollup.sh from nginx's log (api /restricted/usage/traffic). By page class only. --}}
@php
    $n = fn ($v) => number_format((int) $v);
    $ok = $u && ($u['collected'] ?? false);
    $tot = $ok ? $u['totals'] : [];
    $dayRows = $ok ? $u['days'] : [];
    $maxDay = max(1, ...array_map(fn ($d) => (int) $d['reader'] + (int) $d['crawler'], $dayRows ?: [['reader' => 1, 'crawler' => 0]]));
    $top = $ok ? $u['top'] : ['reader' => [], 'crawler' => []];
    $all = (int) ($tot['reader'] ?? 0) + (int) ($tot['crawler'] ?? 0);
    $crawlerShare = $all ? round(100 * (int) $tot['crawler'] / $all) . '% of all requests' : '';
    $readerSub = 'not a crawler by name';
    $slowSub = 'took 5 seconds or more';
@endphp
<x-db.workspace section="usage">
    @include('admin.usage.partials.tabs', ['tab' => 'traffic'])
    <h1 class="mb-1">Traffic</h1>
    <p class="db-page-lead mb-3">Page requests to databook.nyc, from the web server's log: readers and crawlers apart.</p>
    @include('admin.usage.partials.window', ['days' => $days, 'routeName' => 'admin.usage.traffic'])
    @include('admin.usage.partials.unavailable', ['u' => $u, 'apiStatus' => $apiStatus, 'apiDetail' => $apiDetail, 'script' => 'scripts/timing-rollup.sh'])

    @if ($ok)
        @include('admin.usage.partials.coverage', ['cov' => $u['coverage'], 'what' => 'The timing rollup'])
        <x-db.stat-grid class="mb-3">
            <x-db.stat label="Reader requests" :sub="$readerSub" accent>{{ $n($tot['reader']) }}</x-db.stat>
            <x-db.stat label="Crawler requests" :sub="$crawlerShare">{{ $n($tot['crawler']) }}</x-db.stat>
            <x-db.stat label="Slow" :sub="$slowSub">{{ $n($tot['slow']) }}</x-db.stat>
            <x-db.stat label="Server errors" sub="5xx answers">{{ $n($tot['errors']) }}</x-db.stat>
        </x-db.stat-grid>
        <x-db.alert tone="info" class="mb-4">
            <strong>A reader is not a person.</strong> A request is a reader's when its User-Agent names
            no crawler, and most of those are still automated: Google Analytics, which filters bots,
            counts far fewer people. Read these as an upper bound on people; Google Analytics
            is not connected here yet.
        </x-db.alert>

        <div class="row g-4 mb-4">
            <div class="col-lg-5">
                <h2 class="h5">Day by day</h2>
                <x-db.table-wrap>
                    <table class="db-table">
                        <thead><tr><th>Day</th><th class="text-end">Readers</th><th class="text-end">Crawlers</th><th class="text-end">Slow</th><th class="text-end">5xx</th></tr></thead>
                        <tbody>
                        @foreach (array_reverse($dayRows) as $d)
                            <tr>
                                <td class="small text-nowrap">{{ \App\Custom\DateText::date($d['day']) }}</td>
                                <td class="text-end">{{ $n($d['reader']) }}</td>
                                <td class="text-end text-muted">{{ $n($d['crawler']) }}</td>
                                <td class="text-end">{{ $n($d['slow']) }}</td>
                                <td class="text-end">{{ $n($d['errors']) }}</td>
                            </tr>
                        @endforeach
                        </tbody>
                    </table>
                </x-db.table-wrap>
            </div>
            <div class="col-lg-7">
                @foreach (['reader' => 'Most requested by readers', 'crawler' => 'Most requested by crawlers'] as $side => $heading)
                    @php $rows = $top[$side] ?? []; $maxRow = max(1, ...array_map(fn ($r) => (int) $r['requests'], $rows ?: [['requests' => 1]])); @endphp
                    <h2 class="h5 {{ $side === 'crawler' ? 'mt-4' : '' }}">{{ $heading }}</h2>
                    @if (!$rows)
                        <p class="text-muted">None in this window.</p>
                    @else
                    <x-db.table-wrap>
                        <table class="db-table">
                            <thead><tr><th>Page class</th><th>Requests</th><th class="text-end">Worst p95</th><th class="text-end">Slow</th><th class="text-end">5xx</th></tr></thead>
                            <tbody>
                            @foreach ($rows as $r)
                                <tr>
                                    <td class="small"><code>{{ $r['path_class'] }}</code></td>
                                    <td>@include('admin.usage.partials.bar', ['value' => $r['requests'], 'max' => $maxRow])</td>
                                    <td class="text-end small">{{ $r['worst_p95_s'] === null ? '–' : number_format($r['worst_p95_s'], 2) . 's' }}</td>
                                    <td class="text-end">{{ $n($r['slow']) }}</td>
                                    <td class="text-end">{{ $n($r['errors']) }}</td>
                                </tr>
                            @endforeach
                            </tbody>
                        </table>
                    </x-db.table-wrap>
                    @endif
                @endforeach
                <p class="small text-muted mt-2">A page class groups addresses of one kind (every contract page is one class). <strong>Worst p95</strong> is the slowest day's 95th percentile.</p>
            </div>
        </div>
    @endif
</x-db.workspace>
@endsection
