@extends('layout')

@section('head')
<style>
    /* One Opportunities entry (docs/OPPORTUNITIES-PLAN.md §4.1, step 3). */
    .db-page-lead { max-width: none; }
    .opp-facts { display: grid; grid-template-columns: minmax(10rem, 14rem) 1fr; gap: var(--db-space-1) var(--db-space-3); margin-bottom: var(--db-space-4); }
    .opp-facts dt { font-weight: 600; }
    .opp-facts dd { margin: 0; }
    @media (max-width: 640px) { .opp-facts { grid-template-columns: 1fr; } }
    .opp-list { padding-left: 1.2rem; }
    .opp-credit { font-size: var(--db-text-sm); color: var(--db-text-muted); }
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
    $kindWord = ['renewal' => 'Contract up for renewal', 'upcoming' => 'Upcoming solicitation'];
    $ag = $entry['agency'] ?? [];
    $agHref = \App\Custom\DigitalServicesScope::agencyHref($ag['published_as'] ?? '', null, $ag['org_id'] ?? null);
    $product = $entry['product'] ?? [];
    $oss = $entry['oss'] ?? [];
    $cands = $oss['candidates'] ?? [];
    $rb = $entry['rating_breakdown'] ?? [];
    $link = $entry['link'] ?? null;
    $evidence = $contrib['evidence'] ?? [];
    $corrections = $contrib['corrections'] ?? [];
    $reviews = $contrib['reviews'] ?? [];
    $context = $contrib['context'] ?? [];
    $contribUp = (bool) ($contrib['available'] ?? false);
    $famHref = \App\Custom\FamilyLink::href($product['slug'] ?? '');
    // Who is viewing decides only where a link points (OpportunitiesController::signedIn).
    $addAlt = \App\Custom\OpportunityPage::addAlternativeHref($kind, $id, $signedIn ?? false);
    $dated = function ($c) {
        return !empty($c['reviewed_at']) ? 'reviewed ' . $c['reviewed_at'] : 'published ' . ($c['published_at'] ?? '') . ' by a trusted contributor';
    };
@endphp
<div class="inner_container">
    <div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">

        <a href="{{ route('research.digital-reform.opportunities') }}" class="db-btn db-btn-ghost db-btn-sm mb-2"><i class="bi bi-arrow-left"></i> Opportunities</a>

        @if (!$available)
            <h1>Opportunity</h1>
            <div class="db-alert db-alert-warning" role="alert">
                <i class="bi bi-exclamation-triangle"></i>
                <div class="db-alert-body">This entry is not available right now. Please try again shortly.</div>
            </div>
        @else
        <p class="mb-1"><span class="db-badge db-badge-neutral">{{ $kindWord[$kind] ?? $kind }}</span> <span class="small text-muted">{{ $id }}</span></p>
        <h1>{{ $entry['title'] ?: $id }}</h1>
        @include('sub.analysis-tag', ['tagBody' => 'This entry brings together City records with analysis. Everything marked AI was produced by a model or matched automatically and has not been checked by a person; everything marked Reviewed was. Contributions are marked Volunteer.'])

        <dl class="opp-facts">
            <dt>Agency</dt>
            <dd>@if ($agHref)<a href="{{ $agHref }}">{{ $ag['name'] ?? '' }}</a>@else{{ $ag['name'] ?? '' }}@endif</dd>
            <dt>Value</dt>
            <dd>{{ \App\Custom\OpportunityPage::value($entry['value'] ?? []) }}
                @if ($kind === 'upcoming')<span class="small text-muted">: PASSPort publishes no estimate for a solicitation.</span>@endif
            </dd>
            <dt>Decision</dt>
            <dd>{{ \App\Custom\OpportunityPage::decision($entry['decision'] ?? []) }}</dd>
            <dt>Procurement method</dt>
            <dd>{{ $entry['method'] ?: 'Not recorded' }}</dd>
            @if (!empty($entry['purchase_kind']))
            <dt>Kind of purchase</dt>
            <dd>{{ \App\Custom\PurchaseClass::label($entry['purchase_kind']) }}</dd>
            @endif
            <dt>Product line</dt>
            <dd>@if ($famHref)<a href="{{ $famHref }}">{{ \App\Custom\OpportunityPage::product($product) }}</a>@else{{ \App\Custom\OpportunityPage::product($product) }}@endif</dd>
            @if ($kind === 'renewal')
            <dt>Vendor</dt>
            <dd>{{ ($entry['vendor'] ?? [])['name'] ?? '' }}</dd>
            <dt>Current contract</dt>
            <dd><a href="{{ \App\Custom\OpportunityPage::contractHref($id, $signedIn ?? false) }}">{{ $id }}</a></dd>
            @if (!empty($entry['replaced_by']))
            <dt>Replacement solicitation</dt>
            <dd>
                @foreach ($entry['replaced_by'] as $r)
                    <div><a href="{{ \App\Custom\OpportunityPage::href('upcoming', $r['epin']) }}">{{ $r['title'] ?: $r['epin'] }}</a>
                        <span class="small text-muted">({{ !empty($r['reviewed']) ? 'reviewed link' : 'suggested match, confidence ' . number_format((float) $r['confidence'], 2) }})</span></div>
                @endforeach
            </dd>
            @endif
            @else
            <dt>Current contract</dt>
            <dd>
                @if ($link)
                    <a href="{{ \App\Custom\OpportunityPage::contractHref($link['contract_id'], $signedIn ?? false, !empty($link['in_renewal_queue'])) }}">{{ $link['contract_id'] }}</a>
                    @if (!empty($link['title'])) {{ $link['title'] }}@endif
                    @if (!empty($link['vendor']['name'])) · {{ $link['vendor']['name'] }}@endif
                    @if (!empty($link['value'])) · {{ \App\Custom\OpportunityPage::value($link['value']) }}@endif
                    @if (!empty($link['reviewed']))
                        <x-db.provenance-mark tier="reviewed" />
                    @else
                        <x-db.provenance-mark tier="derived" label="Suggested match">
                            <dl>
                                <dt>Confidence</dt><dd>{{ number_format((float) $link['confidence'], 2) }} (shown at {{ number_format($threshold, 2) }} or above)</dd>
                                <dt>Matched on</dt><dd>{{ collect($link['matched_on'] ?? [])->map(fn ($v, $k) => $k . ': ' . (is_array($v) ? implode(', ', $v) : $v))->implode('; ') }}</dd>
                            </dl>
                        </x-db.provenance-mark>
                        <span class="small text-muted">A suggested match, not yet reviewed.</span>
                    @endif
                    @if (empty($link['in_renewal_queue']))<span class="small text-muted">(no longer in the renewal queue)</span>@endif
                @elseif (!empty($entry['link_reviewed_none']))
                    A new purchase: a reviewer found it replaces no contract. <x-db.provenance-mark tier="reviewed" />
                @else
                    <span class="text-muted">No current contract is linked with enough confidence.</span>
                @endif
            </dd>
            @endif
        </dl>

        <h2 class="h4" id="opportunity">Opportunity</h2>
        <h3 class="h5">Open-source candidates</h3>
        @if (!($oss['line_known'] ?? true) && ($product['status'] ?? '') === 'publisher_only')
            <p class="small">{{ $product['publisher'] ?? '' }} has several product lines and this entry's line is unknown, so no assessment is shown.</p>
        @endif
        @if (count($cands))
            <div class="db-table-wrap mb-3"><div class="table-responsive">
                <table class="db-table">
                    <thead><tr><th>Open-source product</th><th>Fit</th><th>Licence</th><th>Why</th></tr></thead>
                    <tbody>
                    @foreach ($cands as $c)
                        <tr>
                            <td>@if (!empty($c['url']))<a href="{{ $c['url'] }}" rel="noopener">{{ $c['candidate'] }}</a>@else{{ $c['candidate'] }}@endif
                                <x-db.provenance-mark :tier="($c['provenance'] ?? 'ai') === 'reviewed' ? 'reviewed' : 'ai'" /></td>
                            <td>{{ ucfirst($c['confidence'] ?? '') }}</td>
                            <td class="small">{{ $c['licence'] ?? '' }}</td>
                            <td class="small" style="white-space: normal;">{{ $c['why'] ?? '' }}</td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </div></div>
            <p class="small">Assessed at the {{ ($oss['unit'] ?? '') === 'line' ? 'product line' : 'publisher' }}: it applies to every entry for {{ \App\Custom\OpportunityPage::product($product) }}.</p>
        @else
            @if ($addAlt)
                <p>No open-source alternative is on record for this product yet. <a href="{{ $addAlt }}" data-add-alternative>Add an alternative</a></p>
            @else
                <p class="text-muted">None on record for this product.</p>
            @endif
        @endif

        <h3 class="h5">AI coding</h3>
        @include('procurement.partials.ai-coding-assessment', ['assessments' => array_values(array_filter([$entry['ai_coding'] ?? null])), 'publisher' => $product['publisher'] ?? '', 'customise' => $entry['customise'] ?? null, 'emptyText' => 'Not assessed yet for this product.'])

        <h3 class="h5">Opportunity rating <x-db.provenance-mark tier="derived">@include('procurement.partials.opportunity-rating-explainer')</x-db.provenance-mark></h3>
        @if (($entry['rating'] ?? null) === null)
            <p data-rating>No rating: {{ $rb['why_none'] ?? 'no open-source candidate or AI-coding opportunity is on record for this product' }}.</p>
        @else
            <p class="mb-1" data-rating><strong>{{ \App\Custom\OpportunityPage::rating($entry['rating']) }}</strong>
                <span class="small text-muted">({{ \App\Custom\OpportunityPage::points($rb['total_points'] ?? 0) }} points, rounded)</span></p>
        @endif
        <table class="db-table mb-3" data-rating-breakdown>
            <thead><tr><th>Part</th><th class="db-num">Points</th><th>Why</th></tr></thead>
            <tbody>
            @foreach (\App\Custom\OpportunityPage::RATING_PARTS as $rk => $rl)
                @php
                    $rp = $rb[$rk] ?? [];
                    $rpTier = ['ai' => 'ai', 'reviewed' => 'reviewed'][$rp['provenance'] ?? ''] ?? null;
                    $rpWhy = ($rp['why'] ?? '') . (($rk === 'size' && ($rp['value'] ?? null) !== null) ? ' (' . $fmtM($rp['value']) . ')' : '');
                @endphp
                <tr><td>{{ $rl }}</td>
                    <td class="db-num">{{ \App\Custom\OpportunityPage::points($rp['points'] ?? 0) }} of {{ \App\Custom\OpportunityPage::points($rp['max'] ?? 0) }}</td>
                    <td class="small">{{ $rpWhy }}
                        @if ($rpTier) <x-db.provenance-mark :tier="$rpTier" compact>{{-- the value itself, with its evidence, is in the section above --}}<p class="mb-0">{{ $rpTier === 'ai' ? 'Proposed by a model or the catalogue, not yet reviewed by a person: it counts a little less than a reviewed one.' : 'Checked by a Databook reviewer: it counts in full.' }}</p></x-db.provenance-mark>@endif</td></tr>
            @endforeach
            </tbody>
        </table>

        <h2 class="h4" id="brief">Brief</h2>
        @if (is_array($brief) && empty($brief['unavailable']))
            <p class="mb-1"><x-db.provenance-mark tier="ai">
                <dl><dt>Model</dt><dd>{{ $brief['model'] ?? '' }}, {{ \App\Custom\DateText::date($brief['made_at'] ?? null) ?? '' }}</dd></dl>
            </x-db.provenance-mark>
            <span class="small text-muted">Drafted by a model from the City's records and checked so that every figure in it is in them; not reviewed by a person.</span></p>
            @if (!empty($brief['summary']))<p>{{ $brief['summary'] }}</p>@endif
            @if (!empty($brief['checks']))
                <p class="mb-1"><strong>What to check</strong></p>
                <ul class="opp-list">@foreach ($brief['checks'] as $q)<li>{{ $q }}</li>@endforeach</ul>
            @endif
            @if (!empty($brief['questions']))
                <p class="mb-1"><strong>{{ ($brief['kind'] ?? '') === 'renewal_questions' ? 'Questions worth asking before it renews' : 'Questions worth asking' }}</strong></p>
                <ul class="opp-list">@foreach ($brief['questions'] as $q)<li>{{ $q }}</li>@endforeach</ul>
            @endif
        @elseif (is_array($brief))
            <p class="text-muted">The brief is not available right now.</p>
        @else
            <p class="text-muted">No brief has been drafted for this entry yet.</p>
        @endif

        <h2 class="h4" id="contributions">What people added</h2>
        @if (config('identity.enabled'))
        <p>
            <a class="db-btn db-btn-sm db-btn-primary" href="{{ route('research.digital-reform.opportunity.add', ['kind' => $kind, 'id' => $id]) }}"><i class="bi bi-plus-lg" aria-hidden="true"></i> Add to this entry</a>
            <span class="small text-muted">Anyone signed in can save evidence, suggest an open-source replacement, give an AI-coding assessment, correct a fact, write a short review or add context. A reviewer checks each before it appears, unless its author is trusted.</span>
        </p>
        @endif
        @if (!$contribUp)
            <p class="text-muted">Contributions are not available right now.</p>
        @else
            <h3 class="h5">Evidence</h3>
            @forelse ($evidence as $n)
                <div class="mb-2">{{ $n['body'] }} @if (!empty($n['source_url']))<a href="{{ $n['source_url'] }}" rel="noopener nofollow">Source</a>@endif
                    <x-db.provenance-mark tier="volunteer" />
                    <div class="opp-credit">{{ $n['credit'] }}, {{ $dated($n) }}</div></div>
            @empty
                <p class="text-muted small">No evidence saved yet.</p>
            @endforelse

            <h3 class="h5">Corrections accepted</h3>
            @forelse ($corrections as $c)
                <div class="mb-2"><strong>{{ $c['label'] }}:</strong> {{ $c['value'] }}
                    @if (!empty($c['source_url']))<a href="{{ $c['source_url'] }}" rel="noopener nofollow">Source</a>@endif
                    <x-db.provenance-mark tier="volunteer" />
                    <div class="opp-credit">{{ $c['credit'] }}, {{ $dated($c) }}</div></div>
            @empty
                <p class="text-muted small">None.</p>
            @endforelse

            <h3 class="h5">Reviews</h3>
            @forelse ($reviews as $r)
                <div class="mb-2">{{ $r['body'] }} @if (!empty($r['source_url']))<a href="{{ $r['source_url'] }}" rel="noopener nofollow">Source</a>@endif
                    <x-db.provenance-mark tier="volunteer" />
                    <div class="opp-credit">{{ $r['credit'] }}, {{ $dated($r) }}</div></div>
            @empty
                <p class="text-muted small">None yet.</p>
            @endforelse

            <h3 class="h5">Context</h3>
            <p class="small text-muted">Context comes from people who say they write as a vendor, as agency staff, as a researcher or as someone else. A reviewer accepted each; it is shown with that role and no name. Agency staff write unofficially: nothing here is an agency's position.</p>
            @forelse ($context as $c)
                <div class="mb-2"><strong>Context from {{ $c['role_label'] }}:</strong> {{ $c['body'] }}
                    @if (!empty($c['source_url']))<a href="{{ $c['source_url'] }}" rel="noopener nofollow">Source</a>@endif
                    <span class="opp-credit">({{ $c['reviewed_at'] ? 'accepted ' . $c['reviewed_at'] : 'published ' . $c['published_at'] }})</span></div>
            @empty
                <p class="text-muted small">None yet.</p>
            @endforelse
            @if (count($contributors))
                <p class="opp-credit">Contributors: {{ implode(', ', $contributors) }}.</p>
            @endif
        @endif
        <p class="ds-chart-note mt-4">Data as of {{ \App\Custom\DateText::date($asOf) }}.</p>
        @endif
    </div>
</div>
@endsection
