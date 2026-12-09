@extends('layout')

@section('head')
{{-- Published with the rest of the license analysis 2026-08-11. ⚠ This page was
     nearly LEFT BEHIND on noindex while its parents were published — and family
     pages link straight into it via the Function link, so it would have been
     reachable-but-unindexed: exactly the incoherent middle state that publishing
     was meant to end. If the analysis is ever unpublished, unpublish this too. --}}
<style>
    .db-page-lead { max-width: none; }
    .lic-note { background: var(--db-gray-050, #f8f9fb); border-left: 3px solid var(--db-border-strong);
                padding: var(--db-space-3); margin-bottom: var(--db-space-4); font-size: var(--db-text-sm); }
    .lic-h2 { font-size: var(--db-text-lg); margin: 0; }
    .lic-num { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
    .lic-sub { font-size: var(--db-text-2xs); color: var(--db-text-muted); }
    .lic-prod { font-size: var(--db-text-2xs); color: var(--db-text-muted); display: block; white-space: normal; }
</style>
@endsection

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
@php
    // ⚠ Plain text only — echoed through Blade escaping.
    $sum = $cap['summary'] ?? [];
    // ⭐ Ranked by what the City paid in the last full FY once loaded, committed
    // breaking ties (App\Custom\FamilyRank, the Products page's owner): Office
    // productivity is one Microsoft agreement bought through master agreements, $0
    // committed, so a committed ranking put it below its own resellers' tails.
    $capPaid  = \App\Custom\FamilyRank::paidLoaded($sum['money'] ?? []);
    $capFy    = $sum['money']['last_fy'] ?? null;
    $products = \App\Custom\FamilyRank::rank($cap['products'] ?? [], $capPaid);
    $agencies = \App\Custom\FamilyRank::rank($cap['agencies'] ?? [], $capPaid);
    $rows = $cap['contracts'] ?? [];
    $capKey = $cap['capability'] ?? '';

    $fmtM = \App\Custom\Money::short(...);
    // ⚠ NO LABEL MAP HERE. The label is served by the API, which reads it from
    // api/seed/license_capability_vocab.csv. This file and the index page each
    // carried their own partial copy of that mapping and BOTH had fallen behind
    // the seed -- 18 of the 46 tags in use rendered as raw kebab-case keys on a
    // published page, because labelling a new tag meant editing two views nobody
    // thought to open. Falls back to the raw key if the API is older.
    $label = $cap['label'] ?? ($capKey !== '' ? $capKey : 'Software function');
    // Both factors matter: many products across many agencies is fragmentation;
    // many agencies on two products is a citywide agreement working correctly.
    $fragmented = ($sum['products'] ?? 0) >= 5 && ($sum['agencies'] ?? 0) >= 3;
@endphp
<div class="inner_container">
    <div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">

        <a href="{{ route('research.digital-reform.products') }}" class="db-btn db-btn-ghost db-btn-sm mb-2"><i class="bi bi-arrow-left"></i> Software Licenses</a>
        <h1>{{ $label }}</h1>
        {{-- ⚠ THE ANALYSIS IDENTITY, RESTORED. The header simplification on the
             storyboard branch dropped the `db-analysis-badge` eyebrow from all
             seven Digital Services pages. On the five index pages that is fine
             — each already includes this banner AND says "Analysis" in its own
             `<h1>`. This page and the capability page had NEITHER, so they were
             left as public, indexable, AI-derived pages carrying no marking at
             all, against a comment at the top of this very file saying "Do not
             remove them".
             ⭐ The banner is the STRONGER marker the badge was standing in for:
             a sentence naming the interpretation layer, not a one-word chip. --}}
        @include('sub.analysis-banner')

        @if($capKey === 'other')
            <div class="lic-note">
                <strong><i class="bi bi-question-circle"></i> Not a function.</strong>
                These contracts describe themselves too vaguely to place in any function. They are
                grouped so the volume is visible, not because they are related to each other.
            </div>
        @else
            <p class="db-page-lead">
                <strong>{{ number_format($sum['products'] ?? 0) }} different products</strong> bought by
                {{ number_format($sum['agencies'] ?? 0) }} agencies to do this one job, across
                {{ number_format($sum['contracts'] ?? 0) }} contracts.
            </p>
        @endif

        <div class="db-stat-grid mb-4">
            <div class="db-stat">
                <div class="db-stat-label">Distinct products</div>
                <div class="db-stat-value">{{ number_format($sum['products'] ?? 0) }}</div>
            </div>
            <div class="db-stat">
                <div class="db-stat-label">Agencies</div>
                <div class="db-stat-value">{{ number_format($sum['agencies'] ?? 0) }}</div>
            </div>
            @php $capLim = \App\Custom\AuthorizedLimit::limitText($fmtM, ($sum['money'] ?? [])['authorized_limit'] ?? 0, ($sum['money'] ?? [])['masters'] ?? 0); @endphp
            <div class="db-stat is-accent">
                <div class="db-stat-label">Committed</div>
                <div class="db-stat-value">{{ $fmtM($sum['value'] ?? 0) }}</div>
                @if($capLim)
                <div class="db-stat-sub">Not included: {{ $capLim }} <i class="bi bi-info-circle" title="{{ \App\Custom\AuthorizedLimit::DEFINITION }}"></i></div>
                @endif
            </div>
            <div class="db-stat">
                <div class="db-stat-label">Vendors</div>
                <div class="db-stat-value">{{ number_format($sum['vendors'] ?? 0) }}</div>
            </div>
        </div>

        @if($fragmented && $capKey !== 'other')
        <div class="lic-note">
            <strong><i class="bi bi-question-circle"></i> Worth asking:</strong>
            is there already a citywide agreement these should ride, or should there be?
            <i class="bi bi-exclamation-triangle"></i> Many products across many agencies is a consolidation question, not an answer &mdash;
            some of these will be genuinely different tools that happen to share a function label,
            and the label itself is AI-assigned from contract text unless the product&rsquo;s
            classification has been reviewed by hand.
        </div>
        @endif

        <div class="db-table-wrap mb-5">
            <div class="px-3 pt-3">
                <h2 class="lic-h2"><i class="bi bi-box-seam"></i> The products</h2>
                {{-- How old the master figures are: Checkbook's registered amounts and the order payments (audit M9 follow-up). --}}
                <p class="lic-sub mb-0">{{ \App\Custom\MasterFigures::asOf($cap['as_of'] ?? []) }}</p>
            </div>
            <table class="db-table db-dt">
                <thead>
                    <tr><th>Product</th><th class="lic-num">Contracts</th><th class="lic-num">Agencies</th>@if($capPaid)<th class="lic-num">Paid FY{{ $capFy }}</th>@endif<th class="lic-num">Committed</th><th>Purchase type</th></tr>
                </thead>
                <tbody>
                @foreach($products as $p)
                    <tr>
                        <td>
                            @if(!empty($p['slug']))
                                <a @if ($famHref = \App\Custom\FamilyLink::href($p['slug'])) href="{{ $famHref }}" @endif><strong>{{ $p['key'] }}</strong></a>
                            @else
                                <strong>{{ $p['key'] }}</strong>
                            @endif
                            @if(!empty($p['summary']))
                                <span class="lic-prod">{{ $p['summary'] }}</span>
                            @endif
                        </td>
                        <td class="lic-num">{{ number_format($p['contracts']) }}</td>
                        <td class="lic-num">{{ number_format($p['agencies']) }}</td>
                        @if($capPaid)<td class="lic-num" data-order="{{ (float) ($p['paid_last_fy'] ?? 0) }}">{{ $fmtM($p['paid_last_fy'] ?? 0) }}</td>@endif
                        <td class="lic-num">{{ $fmtM($p['value']) }}</td>
                        <td class="lic-sub">{{ $p['purchase_class'] ?? '' }}</td>
                    </tr>
                @endforeach
                </tbody>
            </table>
        </div>

        <div class="db-table-wrap mb-5">
            <div class="px-3 pt-3">
                <h2 class="lic-h2"><i class="bi bi-building"></i> Agencies buying it</h2>
            </div>
            <table class="db-table db-dt">
                <thead><tr><th>Agency</th><th class="lic-num">Contracts</th><th class="lic-num">Products</th>@if($capPaid)<th class="lic-num">Paid FY{{ $capFy }}</th>@endif<th class="lic-num">Committed</th></tr></thead>
                <tbody>
                @foreach($agencies as $a)
                    <tr>
                        <td><a href="{{ \App\Custom\DigitalServicesScope::agencyHref($a['key'], route('agency.procurement', ['name' => $a['key']]), $a['org_id'] ?? null) }}">{{ $a['key'] }}</a></td>
                        <td class="lic-num">{{ number_format($a['contracts']) }}</td>
                        <td class="lic-num">{{ number_format($a['product_count'] ?? count($a['products'] ?? [])) }}</td>
                        @if($capPaid)<td class="lic-num" data-order="{{ (float) ($a['paid_last_fy'] ?? 0) }}">{{ $fmtM($a['paid_last_fy'] ?? 0) }}</td>@endif
                        <td class="lic-num">{{ $fmtM($a['value']) }}</td>
                    </tr>
                @endforeach
                </tbody>
            </table>
        </div>

        <div class="lic-note">
            <strong><i class="bi bi-info-circle"></i> How this grouping is made</strong>
            Function tags are assigned by AI from the descriptions the City recorded on each
            contract, against a fixed vocabulary. <strong>Most are not human-reviewed</strong>; a tag
            is reviewed only where its publisher&rsquo;s classification was curated by hand. A
            wrong tag puts a product in the wrong comparison.
            <i class="bi bi-exclamation-triangle"></i> NYC already maintains a commodity taxonomy and applies it to about a quarter of all
            contracts &mdash; but <strong>none</strong> of the software licenses, because those codes
            live on solicitations and license purchases rarely produce one. This page reconstructs
            what the City already knows.
        </div>
    </div>
</div>
@endsection
