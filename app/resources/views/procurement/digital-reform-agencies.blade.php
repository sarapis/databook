@extends('layout')

@section('head')
    @include('procurement.partials.ds-styles')
@endsection

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
{{-- Agencies: every org in the section's contract scope, each row linking to its
     Digital Services tab. ⚠ Every figure is read API-side from that org's OWN
     slice (the fields its tab's summary tiles show), so a row and its tab cannot
     disagree; nothing on this page is computed here. --}}
@php
    $ok = (bool) ($d['available'] ?? false);
    $pending = (bool) ($d['pending'] ?? false);
    $rows = $d['agencies'] ?? [];
    $fmtM = \App\Custom\Money::short(...);
    // ⚠ Committed money only; ceilings are stated beside it and never added (#294).
    $total = array_sum(array_map(fn ($r) => (float) ($r['committed_value'] ?? 0), $rows));
    $ceilTotal = array_sum(array_map(fn ($r) => (float) ($r['ceiling_value'] ?? 0), $rows));
    $mastTotal = array_sum(array_map(fn ($r) => (int) ($r['masters'] ?? 0), $rows));
@endphp
<div class="inner_container db-home">
    <h1 class="db-profile-title">Agencies</h1>
    @include('project-site._citing')
    <p class="db-page-lead">
        Every agency with technology contracts in this section, and what each one buys, runs
        and has coming up for renewal. Pick an agency to open its Digital Services page.
        For every City website, by agency, see <a href="{{ route('research.digital-reform.web-estate') }}">Sites</a>.
    </p>
    @include('sub.analysis-tag')

    @if(!$ok)
        <x-db.alert tone="info">The agency list is not available right now.</x-db.alert>
    @elseif($pending)
        <x-db.alert tone="info">The agency list is being built. Refresh in about half a minute.</x-db.alert>
    @elseif(empty($rows))
        <x-db.alert tone="info">No agency has technology contracts in this section.</x-db.alert>
    @else
        <p class="text-muted mt-3" style="font-size: var(--db-text-sm);">
            {{ number_format(count($rows)) }} agencies, {{ $fmtM($total) }} committed in technology contracts between them.
            @if($ceilTotal > 0)
                A further {{ $fmtM($ceilTotal) }} is the registered amount on {{ number_format($mastTotal) }} master agreements
                &mdash; not money agreed to be paid &mdash; so it is not in the value columns.
            @endif
            Each agency is counted under every name it publishes under.
        </p>
        <div class="table-responsive">
            <table class="db-table db-dt" id="ds-t-agencies" data-db-page="25">
                <thead><tr>
                    <th>Agency</th>
                    <th class="db-num">Tech contracts</th>
                    <th class="db-num">Committed</th>
                    <th class="db-num">Active, committed</th>
                    <th class="db-num">Expiring before 2030</th>
                    <th class="db-num">Publishers</th>
                    <th class="db-num">Vendors</th>
                    <th class="db-num">Web hosts</th>
                </tr></thead>
                <tbody>
                @foreach($rows as $r)
                    <tr>
                        <td><a href="{{ \App\Custom\DigitalServicesScope::tabUrl($r['org_id'], $r['name']) }}">{{ $r['name'] }}</a></td>
                        <td class="db-num">{{ number_format($r['contracts']) }}</td>
                        <td class="db-num" data-order="{{ (float) $r['committed_value'] }}">{{ $fmtM($r['committed_value']) }}</td>
                        <td class="db-num" data-order="{{ (float) $r['active_committed'] }}">{{ $fmtM($r['active_committed']) }} <span class="text-muted">({{ number_format($r['active_committed_count'] ?? 0) }})</span></td>
                        <td class="db-num" data-order="{{ (float) $r['queue_value'] }}">@if($r['queue_count'] > 0){{ number_format($r['queue_committed_count'] ?? 0) }} <span class="text-muted">({{ $fmtM($r['queue_value']) }})</span>@else&mdash;@endif</td>
                        <td class="db-num">{{ number_format($r['families']) }}</td>
                        <td class="db-num">{{ number_format($r['vendors']) }}</td>
                        <td class="db-num" data-order="{{ (int) $r['hosts'] }}">@if($r['hosts'] > 0){{ number_format($r['hosts']) }}@else&mdash;@endif</td>
                    </tr>
                @endforeach
                </tbody>
            </table>
        </div>
    @endif
    @include('procurement.partials.licenses-by', ['licBy' => $licBy ?? [], 'which' => 'agency'])
</div>
@endsection
