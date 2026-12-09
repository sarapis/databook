@extends('layout')

@section('head')
    @include('procurement.partials.ds-styles')
    <style>
        .we-host { font-family: var(--db-font-mono, monospace); word-break: break-all; }
        .we-sub { display: block; color: var(--db-text-muted); font-size: var(--db-text-xs); margin-top: 2px; }
        .we-num { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
        #we-hosts td { vertical-align: top; }
    </style>
@endsection

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
{{-- The web estate index (owner, 2026-11-03): every City site the monthly scan covers,
     each linked to its own page through DigitalServicesScope::estateHref (under its org
     when it has one, else on this site). ⚠ PUBLIC FIELDS ONLY, as on the host page:
     no security header, server or version reaches this payload. --}}
@php
    $ok = (bool) ($we['available'] ?? false);
    $scan = $we['scan'] ?? [];
    $sum = $we['summary'] ?? [];
    $hosts = $we['hosts'] ?? [];
    $kindLabel = \App\Custom\WebEstateLabels::HOST_KIND;
    $pageKindLabel = \App\Custom\WebEstateLabels::PAGE_KIND;
@endphp
<div class="inner_container">
    <div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">

        <h1>Sites</h1>
        @include('sub.analysis-banner')

        <p class="db-page-lead">
            Every City website the monthly scan covers, with the agency it belongs to and what it was seen
            running. Each site has its own page. For the open-source software across all of them, see
            <a href="{{ route('research.digital-reform.open-source') }}">Open source the City runs</a>.
        </p>

        @if(!$ok)
            <p class="ds-rough">The web-estate scan is not loaded right now, so this list is unavailable.</p>
        @else
            <div class="db-stat-grid mb-3">
                <div class="db-stat is-accent">
                    <div class="db-stat-label">City sites</div>
                    <div class="db-stat-value">{{ number_format($sum['hosts'] ?? 0) }}</div>
                    <div class="db-stat-sub">{{ number_format($sum['rendered'] ?? 0) }} return a full public page
                        <x-db.provenance-mark tier="derived" compact>
                            <p>Found and checked by Databook’s passive scan of City websites, not published by the City.</p>
                        </x-db.provenance-mark>
                    </div>
                </div>
                <div class="db-stat">
                    <div class="db-stat-label">Matched to an agency</div>
                    <div class="db-stat-value">{{ number_format($sum['matched'] ?? 0) }}</div>
                    <div class="db-stat-sub">across {{ number_format($sum['orgs'] ?? 0) }} organizations</div>
                </div>
                <div class="db-stat">
                    <div class="db-stat-label">Software seen running</div>
                    <div class="db-stat-value">{{ number_format($sum['running'] ?? 0) }}</div>
                    <div class="db-stat-sub">sites where at least one component was seen loading</div>
                </div>
            </div>

            <div class="ds-table-wrap" id="we-hosts">
                <table class="db-table db-dt" data-db-page="50">
                    <thead><tr><th>Site</th><th>Agency</th><th>Kind</th><th>State</th><th class="we-num">Seen running</th><th class="we-num">Open source</th></tr></thead>
                    <tbody>
                    @foreach($hosts as $h)
                        @php $oh = !empty($h['org_id']) ? \App\Custom\DigitalServicesScope::orgHref($h['org_id'], $h['org_name']) : null; @endphp
                        <tr>
                            <td><a class="we-host" href="{{ \App\Custom\DigitalServicesScope::estateHref($h) }}">{{ $h['host'] }}</a>
                                @if(!empty($h['name']))<span class="we-sub">@include('procurement.partials.web-estate-site-name', ['h' => $h, 'compact' => true])</span>@endif
                            </td>
                            <td>@if(!empty($h['org_id']))@if($oh)<a href="{{ $oh }}">{{ $h['org_name'] }}</a>@else{{ $h['org_name'] }}@endif
                                @else<span class="we-sub">Not matched</span>@endif</td>
                            <td>{{ $kindLabel[$h['host_kind'] ?? ''] ?? ($h['host_kind'] ?? '—') }}</td>
                            <td>{{ $pageKindLabel[$h['page_kind'] ?? ''] ?? ($h['page_kind'] ?? '—') }}</td>
                            <td class="we-num" data-order="{{ $h['running'] }}">{{ number_format($h['running']) }}</td>
                            <td class="we-num" data-order="{{ $h['open_source'] }}">{{ number_format($h['open_source']) }}</td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </div>

            <x-db.provenance-legend :tiers="['derived', 'reviewed']" class="mb-3" />

            <h2 class="db-section-title mt-4">What this list cannot see</h2>
            <ul>
                @php $lastRun = !empty($scan['scanned']) ? ', last run ' . $scan['scanned'] : ''; @endphp
                <li>The sites come from a passive monthly scan{{ $lastRun }}, found through certificate logs, the City’s
                    Open Data plan and its organization registry. It is a floor, not a complete list.</li>
                <li>A site that refused the automated request or did not answer is listed, but little could be
                    checked. Not publicly reachable does not mean retired.</li>
                <li>A site's name is what its own page calls it. When a site refused the scan or showed only a
                    server's default page, the name comes from a real browser's visit, the Internet Archive
                    (marked, with the capture date) or Databook's reviewed list (marked); with none of those, the
                    site is listed by its address alone. A refusal page's title (“Access Denied”) is never used
                    as a name.</li>
                <li>Absence from this scan is not evidence something is unused.</li>
            </ul>
        @endif
    </div>
</div>
@endsection

@section('scripts')
{{-- Filter by agency (owner, 2026-11-03), from the one column-filter builder. Runs after
     db-tables.js has made the table (its ready handler is registered first). "Not
     matched" is a choice too: the sites no org claims. --}}
<script>
$(function () {
    var t = $('#we-hosts table.db-dt');
    if (!t.length || !window.DBTable || !$.fn.DataTable.isDataTable(t[0])) { return; }
    DBTable.columnFilters(t.DataTable(), {columns: [1], exact: true, labels: {1: 'Agency'}});
});
</script>
@endsection
