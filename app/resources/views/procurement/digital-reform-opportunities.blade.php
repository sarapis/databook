@extends('layout')

@section('head')
<style>
    /* Opportunities (docs/OPPORTUNITIES-PLAN.md §4.1, step 3). */
    .db-page-lead { max-width: none; }
    .opp-views { display: flex; flex-wrap: wrap; gap: var(--db-space-2); margin-bottom: var(--db-space-3); align-items: center; }
    .opp-filters { display: flex; flex-wrap: wrap; gap: var(--db-space-2) var(--db-space-3); align-items: flex-end; }
    .opp-filters label { display: block; font-size: var(--db-text-sm); margin-bottom: 2px; }
    .opp-cands { margin: 0; padding: 0; list-style: none; }
    .opp-title { font-weight: 600; }
</style>
@include('procurement.partials.ds-styles')
@endsection

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
@php
    // ⚠ Precomputed: a Blade directive beside punctuation does not compile.
    $fmtM = \App\Custom\Money::short(...);
    $counts = $data['counts'] ?? [];
    $rows = $data['rows'] ?? [];
    $opts = $data['options'] ?? [];
    $total = (int) ($data['filtered_total'] ?? 0);
    $page = (int) ($data['page'] ?? 1);
    $pages = (int) ($data['total_pages'] ?? 0);
    $win = ($data['rules'] ?? [])['planning_window_months'] ?? [6, 12];
    $when = $filters['when'] ?? 'ahead';
    $sort = $filters['sort'] ?? 'decision';
    // The default view (owner, 2026-10-21): decisions AHEAD, soonest first, both types.
    $sortLabels = [
        'decision' => 'Decision date, soonest first',
        'value'    => 'Value, largest first',
        'score'    => 'Opportunity rating, highest first',
    ];
    $whenLabels = [
        'ahead'    => 'Upcoming: a decision date ahead',
        'planning' => 'Decision in ' . $win[0] . '–' . $win[1] . ' months (planning window)',
        'overdue'  => 'Overdue: renewal pending or planned date passed',
        'any'      => 'Any date',
    ];
    $url = function (array $over) use ($filters) {
        $q = array_merge($filters, $over);
        // Defaults stay out of the address: the list opens on them.
        if (($q['when'] ?? '') === 'ahead') unset($q['when']);
        if (($q['sort'] ?? '') === 'decision') unset($q['sort']);
        $q = array_filter($q, fn ($v) => $v !== null && $v !== '' && $v !== 0);
        unset($q['page']);
        if (!empty($over['page']) && $over['page'] > 1) $q['page'] = $over['page'];
        return route('research.digital-reform.opportunities') . ($q ? '?' . http_build_query($q) : '');
    };
    $kindWord = ['renewal' => 'Renewal', 'upcoming' => 'Solicitation'];
@endphp
<div class="inner_container">
    <div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">

        @if (empty($siteFrame))
        <a href="{{ route('research.digital-reform') }}" class="db-btn db-btn-ghost db-btn-sm mb-2"><i class="bi bi-arrow-left"></i> Digital Services</a>
        @endif
        <h1>Opportunities</h1>
        @include('sub.analysis-tag', ['tagBody' => 'Open-source candidates marked AI were matched automatically from the govoss.cat catalogue, and AI-coding assessments marked AI were proposed by a classifier. Neither has been checked by a person until it is marked Reviewed. Treat them as prompts to investigate, not determinations.'])
        <p class="db-page-lead">
            Upcoming technology solicitations and City technology contracts up for renewal, in one list. Each entry
            says when the decision falls, what the City spends, and whether there is an opportunity to do it
            differently: an <strong>open-source</strong> product that could replace it, or software a small City team
            could <strong>build and maintain with AI coding tools</strong>, including by customising an open-source
            alternative. The list opens on the decisions still ahead, soonest first. Entries whose decision is already
            due are under <strong>Overdue</strong>; the <strong>planning window</strong> filter shows decisions
            {{ $win[0] }} to {{ $win[1] }} months away, while there is still time to plan an alternative.
        </p>

        @if (!$available)
            <div class="db-alert db-alert-warning" role="alert">
                <i class="bi bi-exclamation-triangle"></i>
                <div class="db-alert-body">The list of opportunities is not available right now. Please try again shortly.</div>
            </div>
        @else
        <p class="ds-chart-note mb-3">
            In the list: {{ number_format((int) ($counts['renewal'] ?? 0)) }} contracts up for renewal and
            {{ number_format((int) ($counts['upcoming'] ?? 0)) }} upcoming technology solicitations
            ({{ number_format((int) ($counts['linked'] ?? 0)) }} linked to the contract they likely replace):
            {{ number_format((int) ($counts['decision_ahead'] ?? 0)) }} with a decision ahead and {{ number_format((int) ($counts['overdue'] ?? 0)) }} overdue.
            {{ number_format((int) ($counts['with_oss_candidate'] ?? 0)) }} have an open-source candidate;
            {{ number_format($buildAiCount) }} are assessed as an AI-coding opportunity.
        </p>

        <nav class="opp-views" aria-label="Sort">
            <span class="small">Sort by</span>
            @foreach ($sortLabels as $s => $label)
                <a href="{{ $url(['sort' => $s, 'page' => null]) }}"
                   class="db-btn db-btn-sm {{ $sort === $s ? 'db-btn-primary' : 'db-btn-outline' }}"
                   @if ($sort === $s) aria-current="page" @endif>{{ $label }}</a>
            @endforeach
        </nav>

        <form method="get" action="{{ route('research.digital-reform.opportunities') }}" class="opp-filters mb-3" aria-label="Filters">
            @if ($sort !== 'decision')<input type="hidden" name="sort" value="{{ $sort }}">@endif
            <div>
                <label for="opp-kind">Type</label>
                <select id="opp-kind" name="kind" class="db-select">
                    <option value="">Both</option>
                    <option value="renewal" @selected(($filters['kind'] ?? '') === 'renewal')>Renewal</option>
                    <option value="upcoming" @selected(($filters['kind'] ?? '') === 'upcoming')>Solicitation</option>
                </select>
            </div>
            <div>
                <label for="opp-when">Decision</label>
                <select id="opp-when" name="when" class="db-select">
                    @foreach ($whenLabels as $w => $wl)
                        <option value="{{ $w }}" @selected($when === $w)>{{ $wl }}</option>
                    @endforeach
                </select>
            </div>
            @if ($when === 'ahead')
            <div>
                <label for="opp-within">Decision due within</label>
                <select id="opp-within" name="within" class="db-select">
                    <option value="">Any time</option>
                    @foreach ([3, 6, 12, 24] as $w)
                        <option value="{{ $w }}" @selected((int) ($filters['within'] ?? 0) === $w)>{{ $w }} months</option>
                    @endforeach
                </select>
            </div>
            @endif
            <div>
                <label for="opp-org">Agency</label>
                <select id="opp-org" name="org" class="db-select">
                    <option value="">Every agency</option>
                    @foreach ($opts['agencies'] ?? [] as $a)
                        @if (!empty($a['org_id']))
                        <option value="{{ $a['org_id'] }}" @selected((int) ($filters['org'] ?? 0) === (int) $a['org_id'])>{{ $a['name'] }}</option>
                        @endif
                    @endforeach
                </select>
            </div>
            <div>
                <label for="opp-purchase">Kind of purchase</label>
                <select id="opp-purchase" name="purchase" class="db-select">
                    <option value="">Any</option>
                    @foreach ($opts['purchase_kinds'] ?? [] as $pk)
                        <option value="{{ $pk }}" @selected(($filters['purchase'] ?? '') === $pk)>{{ \App\Custom\PurchaseClass::label($pk) }}</option>
                    @endforeach
                </select>
            </div>
            <div>
                <label for="opp-value">Value</label>
                <select id="opp-value" name="value_min" class="db-select">
                    <option value="">Any</option>
                    @foreach ([100000 => '$100K or more', 1000000 => '$1M or more', 10000000 => '$10M or more'] as $vv => $vl)
                        <option value="{{ $vv }}" @selected((int) ($filters['value_min'] ?? 0) === $vv)>{{ $vl }}</option>
                    @endforeach
                </select>
            </div>
            <div class="form-check">
                <input class="form-check-input" type="checkbox" name="oss" value="1" id="opp-oss" @checked(($filters['oss'] ?? '') === '1')>
                <label class="form-check-label" for="opp-oss">Has open-source alternative</label>
            </div>
            <div class="form-check">
                <input class="form-check-input" type="checkbox" name="build_ai" value="1" id="opp-ai" @checked(($filters['build_ai'] ?? '') === '1')>
                <label class="form-check-label" for="opp-ai">AI-coding opportunity</label>
            </div>
            <div><button type="submit" class="db-btn db-btn-sm db-btn-primary">Apply</button></div>
        </form>

        <p class="mb-2"><strong>{{ number_format($total) }}</strong> {{ $total === 1 ? 'entry matches' : 'entries match' }}.
            {{ $sortLabels[$sort] ?? '' }}.
        </p>
        {{-- ⚠ A combination that matches nothing says WHICH filter excludes what (the api's
             `relaxed` counts), and links the same choices with that one filter off: an empty
             list must never read as "nothing is coming" (#948, superseded). --}}
        @if ($total === 0)
            @php [$emptySentence, $emptyWays] = \App\Custom\OpportunityPage::emptyNote($filters, $data['relaxed'] ?? [], $opts['agencies'] ?? []); @endphp
            <p class="mb-3 ds-chart-note" data-empty-explained>
                {{ $emptySentence }}
                @if (count($emptyWays))
                    With one filter taken off:
                    @foreach ($emptyWays as [$wl, $wn, $wover])
                        <a href="{{ $url($wover + ['page' => null]) }}">{{ $wl }}</a> ({{ number_format($wn) }} {{ $wn === 1 ? 'entry' : 'entries' }}){{ $loop->last ? '.' : ';' }}
                    @endforeach
                @endif
            </p>
        @endif

        <div class="db-table-wrap mb-3">
            <div class="table-responsive">
                <table class="db-table db-table-striped">
                    <thead><tr>
                        <th>Decision</th><th>Entry</th><th class="db-num">Value</th><th>Product</th>
                        <th>Open source</th>
                        <th class="db-num">Rating <x-db.provenance-mark tier="derived" compact>@include('procurement.partials.opportunity-rating-explainer')</x-db.provenance-mark></th>
                    </tr></thead>
                    <tbody>
                    @forelse ($rows as $e)
                        @php
                            $ag = $e['agency'] ?? [];
                            $agHref = \App\Custom\DigitalServicesScope::agencyHref($ag['published_as'] ?? '', null, $ag['org_id'] ?? null);
                            $cands = ($e['oss'] ?? [])['candidates'] ?? [];
                            $addAlt = \App\Custom\OpportunityPage::addAlternativeHref($e['kind'], $e['id'], $signedIn);
                        @endphp
                        <tr>
                            <td class="small">{{ \App\Custom\OpportunityPage::decision($e['decision'] ?? []) }}</td>
                            <td>
                                <span class="db-badge db-badge-neutral">{{ $kindWord[$e['kind']] ?? $e['kind'] }}</span>
                                <a class="opp-title" href="{{ \App\Custom\OpportunityPage::href($e['kind'], $e['id']) }}">{{ $e['title'] ?: $e['id'] }}</a>
                                <div class="small">@if ($agHref)<a href="{{ $agHref }}">{{ $ag['name'] ?? '' }}</a>@else{{ $ag['name'] ?? '' }}@endif · {{ $e['method'] ?: 'method not recorded' }}</div>
                                @if ($e['kind'] === 'renewal')
                                    <div class="small">Contract <a href="{{ \App\Custom\OpportunityPage::contractHref($e['id'], $signedIn) }}">{{ $e['id'] }}</a></div>
                                @endif
                                @if (!empty($e['link']))
                                    <div class="small text-muted">Likely replaces <a href="{{ \App\Custom\OpportunityPage::contractHref($e['link']['contract_id'], $signedIn, !empty($e['link']['in_renewal_queue'])) }}">{{ $e['link']['contract_id'] }}</a> ({{ !empty($e['link']['reviewed']) ? 'reviewed' : 'suggested match' }})</div>
                                @endif
                            </td>
                            <td class="db-num small" data-order="{{ (float) (($e['value'] ?? [])['amount'] ?? 0) }}">{{ \App\Custom\OpportunityPage::value($e['value'] ?? []) }}</td>
                            <td class="small">{{ \App\Custom\OpportunityPage::product($e['product'] ?? []) }}</td>
                            <td class="small">
                                @forelse (array_slice($cands, 0, 2) as $c)
                                    <div>{{ $c['candidate'] }} <x-db.provenance-mark :tier="($c['provenance'] ?? 'ai') === 'reviewed' ? 'reviewed' : 'ai'" compact>@include('procurement.partials.opportunity-candidate-panel', ['cand' => $c])</x-db.provenance-mark></div>
                                @empty
                                    @if ($addAlt)<a href="{{ $addAlt }}" data-add-alternative>Add an alternative</a>@else<span class="text-muted">None on record</span>@endif
                                @endforelse
                            </td>
                            <td class="db-num small" data-order="{{ (int) ($e['rating'] ?? -1) }}">{{ \App\Custom\OpportunityPage::rating($e['rating'] ?? null) }}</td>
                        </tr>
                    @empty
                        <tr><td colspan="6" class="text-muted">No entry matches these filters.</td></tr>
                    @endforelse
                    </tbody>
                </table>
            </div>
        </div>

        @if ($pages > 1)
        <nav aria-label="Pages" class="mb-3">
            @if ($page > 1)<a class="db-btn db-btn-sm db-btn-outline" href="{{ $url(['page' => $page - 1]) }}">Previous</a>@endif
            <span class="small mx-2">Page {{ $page }} of {{ $pages }}</span>
            @if ($page < $pages)<a class="db-btn db-btn-sm db-btn-outline" href="{{ $url(['page' => $page + 1]) }}">Next</a>@endif
        </nav>
        @endif

        <p class="ds-chart-note">
            <strong>How the rating works.</strong> Calculated, out of 10, with fixed bands (a 7 means the same
            thing next month): up to 3.5 points for open source and up to 3.5 for AI coding (a value marked AI, not
            yet reviewed by a person, counts a little less than a reviewed one), plus up to 3 for size, from committed money only. A master
            agreement's registered amount is not money committed, so it adds no size points; a solicitation has no
            published estimate, so it uses the committed value of the contract it is shown to replace, when one is
            linked. An entry with no open-source candidate and no AI-coding opportunity has no rating ("—"). The
            Calculated mark on the Rating column gives the bands; each entry's page shows its own points. Sorted by value, each entry ranks by the value it shows; a solicitation has none
            published, so it comes last. Data as of {{ \App\Custom\DateText::date($data['as_of'] ?? null) ?? '' }}.
        </p>
        @endif
    </div>
</div>
@endsection
