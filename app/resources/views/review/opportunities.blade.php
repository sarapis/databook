@extends('layouts.workspace')

@section('content')
{{-- The Workspace's Opportunities task (OpportunitiesWorkspace::index;
     docs/OPPORTUNITIES-PLAN.md §4.4, step 6). It replaced Renewal review and Upcoming
     solicitations: ONE queue of the contracts up for renewal and the upcoming technology
     solicitations, the planning window first (decision 6 to 12 months away), then every
     other entry by decision date. Every rule is the api's modules/opportunities.py, read
     through /oce/opportunities, the list the public page reads: its counts are this page's. --}}
@php
    $counts = $data['counts'] ?? [];
    $rows = $data['rows'] ?? [];
    $opts = $data['options'] ?? [];
    $total = (int) ($data['filtered_total'] ?? 0);
    $page = (int) ($data['page'] ?? 1);
    $pages = (int) ($data['total_pages'] ?? 0);
    $win = ($data['rules'] ?? [])['planning_window_months'] ?? [6, 12];
    $kindWord = ['renewal' => 'Renewal', 'upcoming' => 'Upcoming'];
    $url = function (array $over) use ($filters) {
        $q = array_merge($filters, $over);
        $q = array_filter($q, fn ($v) => $v !== null && $v !== '' && $v !== 0);
        unset($q['page']);
        if (!empty($over['page']) && $over['page'] > 1) $q['page'] = $over['page'];
        return route('review.opportunities') . ($q ? '?' . http_build_query($q) : '');
    };
    // The old Renewal Review Queue's filters, carried by its 301 (WorkspaceMoves): shown so
    // the reader sees why the list is shorter, each with a way out.
    $carried = array_filter([
        'flag' => isset($filters['flag']) ? 'Flag: ' . str_replace('_', ' ', $filters['flag']) : null,
        'year' => isset($filters['year']) ? 'Ends in ' . $filters['year'] : null,
        'agency' => isset($filters['agency']) ? 'Agency: ' . $filters['agency'] : null,
        'product' => isset($filters['product']) ? 'Product: ' . $filters['product'] : null,
        'license' => isset($filters['license']) ? 'Software licences only' : null,
    ]);
    $inWindow = function ($e) use ($win) {
        $m = ($e['decision'] ?? [])['months_away'] ?? null;
        return $m !== null && $m >= $win[0] && $m <= $win[1];
    };
    $shownWindowHead = false;
    $shownRestHead = false;
@endphp
<x-db.workspace section="opportunities">
    <div class="db-eyebrow"><a href="{{ route('my.project', ['project' => \App\Custom\WorkspaceNav::DS_PROJECT]) }}">Digital Services</a></div>
    <h1 class="mb-1">Opportunities</h1>
    @include('sub.analysis-tag', ['tagBody' => 'Each entry brings together City records with analysis. Everything marked AI was produced by a model or matched automatically and has not been checked by a person; everything marked Reviewed was.'])
    <p class="db-ws-hub-intro">
        Technology contracts up for renewal and upcoming technology solicitations, in one queue: first the
        <strong>planning window</strong> (a decision {{ $win[0] }} to {{ $win[1] }} months away, when there is still time
        to plan an alternative), then every other entry, soonest decision first. Open one for its dossier: the facts,
        the research questions and the brief, and one form to add what you find.
    </p>

    @if (!$available)
        <x-db.alert tone="warning">The opportunities list could not be read just now. Please try again shortly.</x-db.alert>
    @else
        {{-- One line: OpportunitiesWorkspaceTest reads this sentence whole. --}}
        <p class="db-meta" id="opp-counts">In the queue: {{ number_format((int) ($counts['renewal'] ?? 0)) }} contracts up for renewal and {{ number_format((int) ($counts['upcoming'] ?? 0)) }} upcoming technology solicitations; {{ number_format((int) ($counts['planning_window'] ?? 0)) }} in the planning window.</p>

        <nav class="db-ws-status-filter" aria-label="Which entries">
            @foreach (['' => 'Both', 'renewal' => 'Renewals', 'upcoming' => 'Upcoming'] as $k => $label)
                @php $on = ($filters['kind'] ?? '') === $k; @endphp
                <a href="{{ $url(['kind' => $k, 'page' => null]) }}" class="db-ws-status-tab{{ $on ? ' is-active' : '' }}"@if ($on) aria-current="page"@endif>{{ $label }}</a>
            @endforeach
        </nav>

        <form method="get" action="{{ route('review.opportunities') }}" class="d-flex flex-wrap gap-2 align-items-end mb-3">
            @if (!empty($filters['kind']))<input type="hidden" name="kind" value="{{ $filters['kind'] }}">@endif
            <label class="small">Agency
                <select name="org" class="form-select form-select-sm">
                    <option value="">All agencies</option>
                    @foreach ($opts['agencies'] ?? [] as $a)
                        @if (!empty($a['org_id']))
                        <option value="{{ (int) $a['org_id'] }}" @selected(($filters['org'] ?? 0) === (int) $a['org_id'])>{{ $a['name'] }}</option>
                        @endif
                    @endforeach
                </select>
            </label>
            <button type="submit" class="db-btn db-btn-sm db-btn-outline">Show</button>
        </form>

        @if ($carried)
            <p class="small">
                Filtered by:
                @foreach ($carried as $k => $label)
                    <span class="db-badge db-badge-neutral">{{ $label }} <a href="{{ $url([$k => null, 'page' => null]) }}" aria-label="Remove this filter">&times;</a></span>
                @endforeach
            </p>
        @endif

        <p class="db-meta">{{ number_format($total) }} {{ $total === 1 ? 'entry' : 'entries' }} in this view.</p>

        <x-db.table-wrap>
            <table class="table db-table">
                <thead><tr>
                    <th scope="col">Decision</th><th scope="col">Entry</th><th scope="col" class="text-end">Value</th>
                    <th scope="col">Product</th><th scope="col">Open source</th><th scope="col">AI coding</th>
                </tr></thead>
                <tbody>
                @forelse ($rows as $e)
                    @php
                        $ag = $e['agency'] ?? [];
                        $cands = ($e['oss'] ?? [])['candidates'] ?? [];
                        $w = $inWindow($e);
                    @endphp
                    @if ($w && !$shownWindowHead)
                        @php $shownWindowHead = true; @endphp
                        <tr><th colspan="6" scope="rowgroup">Planning window: decision in {{ $win[0] }} to {{ $win[1] }} months</th></tr>
                    @elseif (!$w && !$shownRestHead)
                        @php $shownRestHead = true; @endphp
                        <tr><th colspan="6" scope="rowgroup">Every other entry, soonest decision first</th></tr>
                    @endif
                    <tr>
                        <td class="small">{{ \App\Custom\OpportunityPage::decision($e['decision'] ?? []) }}</td>
                        <td>
                            <span class="db-badge db-badge-neutral">{{ $kindWord[$e['kind']] ?? $e['kind'] }}</span>
                            <a class="fw-semibold" href="{{ route('review.opportunity', ['kind' => $e['kind'], 'id' => $e['id']]) }}">{{ $e['title'] ?: $e['id'] }}</a>
                            <div class="small">{{ $ag['name'] ?? '' }} &middot; {{ $e['method'] ?: 'method not recorded' }}</div>
                            @if (!empty($e['link']))
                                <div class="small text-muted">Likely replaces {{ $e['link']['contract_id'] }} ({{ !empty($e['link']['reviewed']) ? 'reviewed' : 'suggested match' }})</div>
                            @endif
                        </td>
                        <td class="text-end small" data-order="{{ (float) (($e['value'] ?? [])['amount'] ?? 0) }}">{{ \App\Custom\OpportunityPage::value($e['value'] ?? []) }}</td>
                        <td class="small">{{ \App\Custom\OpportunityPage::product($e['product'] ?? []) }}</td>
                        <td class="small">
                            @forelse (array_slice($cands, 0, 2) as $c)
                                <div>{{ $c['candidate'] }} <x-db.provenance-mark :tier="($c['provenance'] ?? 'ai') === 'reviewed' ? 'reviewed' : 'ai'" compact>@include('procurement.partials.opportunity-candidate-panel', ['cand' => $c])</x-db.provenance-mark></div>
                            @empty
                                <span class="text-muted">None on record</span>
                            @endforelse
                        </td>
                        <td class="small">
                            @include('procurement.partials.ai-coding-assessment', ['assessments' => array_values(array_filter([$e['ai_coding'] ?? null])), 'publisher' => ($e['product'] ?? [])['publisher'] ?? '', 'compact' => true, 'points' => (($e['rating_breakdown'] ?? [])['ai_coding'] ?? [])['points'] ?? null])
                        </td>
                    </tr>
                @empty
                    <tr><td colspan="6" class="text-muted">No entry matches these filters.</td></tr>
                @endforelse
                </tbody>
            </table>
        </x-db.table-wrap>

        @if ($pages > 1)
        <nav aria-label="Pages" class="mb-3">
            @if ($page > 1)<a class="db-btn db-btn-sm db-btn-outline" href="{{ $url(['page' => $page - 1]) }}">Previous</a>@endif
            <span class="small mx-2">Page {{ $page }} of {{ $pages }}</span>
            @if ($page < $pages)<a class="db-btn db-btn-sm db-btn-outline" href="{{ $url(['page' => $page + 1]) }}">Next</a>@endif
        </nav>
        @endif

        <p class="db-meta">
            The renewal entries as a spreadsheet: <a href="{{ route('review.opportunities.export') }}">download the CSV</a>.
            The same list, public: <a href="{{ route('research.digital-reform.opportunities') }}">Opportunities on the Digital Services site</a>.
            Data as of {{ \App\Custom\DateText::date($data['as_of'] ?? null) ?? '' }}.
        </p>
    @endif
</x-db.workspace>
@endsection
