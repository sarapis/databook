@extends('layouts.workspace')

@section('content')
{{-- /admin/usage/contributions (UsageAdmin::contributions): what people send in, site-wide, week by
     week. Each store is counted by its own module (api /restricted/usage/contributions). Counts only:
     the items themselves are in Moderation. --}}
@php
    $n = fn ($v) => number_format((int) $v);
    $stores = $u['stores'] ?? [];
    $weekKeys = $u['weeks'] ?? [];
    $labels = \App\Http\Controllers\UsageAdmin::STORES;
    $short = \App\Http\Controllers\UsageAdmin::STORES_SHORT;
    $byWeek = [];
    foreach ($weekKeys as $i => $wk) {
        $byWeek[$wk] = ['total' => 0];
        foreach ($labels as $key => $_)
            $byWeek[$wk][$key] = (int) (($stores[$key]['weeks'][$i]['n'] ?? 0));
        $byWeek[$wk]['total'] = array_sum(array_intersect_key($byWeek[$wk], $labels));
    }
@endphp
<x-db.workspace section="usage">
    @include('admin.usage.partials.tabs', ['tab' => 'contributions'])
    <h1 class="mb-1">Contributions</h1>
    <p class="db-page-lead mb-3">What people send in, week by week. The items themselves are in <a href="{{ route('admin.moderation') }}">Moderation</a>.</p>

    @if ($u === null)
        <x-db.alert tone="danger" class="mb-3">These figures can't be read right now (api status {{ (int) $apiStatus }}).</x-db.alert>
    @else
        <x-db.table-wrap class="mb-4">
            <table class="db-table">
                <thead><tr><th>Kind</th><th class="text-end">All time</th><th class="text-end">From people</th><th class="text-end">Anonymous</th><th>Newest</th></tr></thead>
                <tbody>
                @foreach ($labels as $key => $label)
                    @php $s = $stores[$key] ?? null; @endphp
                    <tr>
                        <td>{{ $label }}</td>
                        @if ($s === null)
                            <td colspan="4" class="text-muted small">Not in use on this server yet.</td>
                        @else
                            <td class="text-end"><strong>{{ $n($s['total']) }}</strong></td>
                            <td class="text-end">{{ $n($s['people']) }}</td>
                            <td class="text-end">{{ $n($s['anonymous']) }}</td>
                            <td class="small">{{ $s['newest'] ? \App\Custom\DateText::date($s['newest']) : '–' }}</td>
                        @endif
                    </tr>
                @endforeach
                </tbody>
            </table>
        </x-db.table-wrap>
        <p class="small text-muted">
            <strong>From people</strong> counts the different accounts that sent each kind; a person who
            sent two kinds counts in both. <strong>Anonymous</strong> was sent without an account.
        </p>

        <h2 class="h5 mt-4">Week by week</h2>
        <p class="small text-muted mb-2">Weeks start on Monday (UTC).</p>
        <x-db.table-wrap>
            <table class="db-table">
                <thead><tr><th>Week of</th>
                    @foreach ($labels as $key => $label)<th class="text-end" title="{{ $label }}">{{ $short[$key] }}</th>@endforeach
                    <th class="text-end">All</th></tr></thead>
                <tbody>
                @foreach (array_reverse($byWeek, true) as $wk => $row)
                    <tr>
                        <td class="small text-nowrap">{{ \App\Custom\DateText::date($wk) }}</td>
                        @foreach ($labels as $key => $_)<td class="text-end">{{ $n($row[$key]) }}</td>@endforeach
                        <td class="text-end"><strong>{{ $n($row['total']) }}</strong></td>
                    </tr>
                @endforeach
                </tbody>
            </table>
        </x-db.table-wrap>
    @endif
</x-db.workspace>
@endsection
