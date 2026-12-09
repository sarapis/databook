@extends('layout')

@section('head')
    @include('procurement.partials.ds-styles')
    <style>
        .os-host { font-family: var(--db-font-mono, monospace); word-break: break-all; }
        .os-sub { display: block; color: var(--db-text-muted); font-size: var(--db-text-xs); margin-top: 2px; }
        .os-num { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
        #os-platforms td, #os-libraries td { vertical-align: top; }
        .os-list { margin: 0; padding-left: 1rem; font-size: var(--db-text-sm); }
    </style>
@endsection

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
{{-- Open source the City runs (owner, 2026-11-02): DATABOOK'S OWN LIST, kept outside
     govoss.cat, which stays the source for the alternatives side (Products'
     #open-source block and the Workspace review). Scope is "everything open source
     the City uses that we can discover"; this first version reads one source, the
     monthly web-estate scan, and the page says so.

     ⚠ PUBLIC FIELDS ONLY, as on the host page: no version and no raw header value
     (modules/webestate.split), and only the four grades that say a thing RUNS. --}}
@php
    $ok = (bool) ($oss['available'] ?? false);
    $scan = $oss['scan'] ?? [];
    $sum = $oss['summary'] ?? [];
    $platforms = $oss['platforms'] ?? [];
    $libraries = $oss['libraries'] ?? [];
    $evidence = \App\Custom\WebEstateLabels::EVIDENCE;
    $hostHref = fn ($h) => \App\Custom\DigitalServicesScope::estateHref($h);
    $groups = [
        ['id' => 'os-platforms', 'title' => 'Platforms', 'rows' => $platforms,
         'lead' => 'Servers and applications that a City site runs on.'],
        ['id' => 'os-libraries', 'title' => 'Libraries', 'rows' => $libraries,
         'lead' => 'Code a City page loads in the visitor’s browser: maps, tables, editors, layout.'],
    ];
@endphp
<div class="inner_container">
    <div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">

        <a href="{{ route('research.digital-reform.products') }}" class="db-btn db-btn-ghost db-btn-sm mb-2"><i class="bi bi-arrow-left"></i> Software Products</a>
        <h1>Open source the City runs</h1>
        @include('sub.analysis-banner')

        <p class="db-page-lead">
            Free and open-source software seen running on City websites, product by product, with the
            agencies and sites that run it. This is Databook’s own list: a product appears when we can
            show the City uses it, whether or not any catalogue lists it.
            For open-source <em>alternatives</em> to software the City pays for, see
            <a href="{{ route('research.digital-reform.products') }}#open-source">Software Products</a>.
        </p>

        @if(!$ok)
            <p class="ds-rough">The web-estate scan is not loaded right now, so this list is unavailable.</p>
        @else
            <div class="db-stat-grid mb-3">
                <div class="db-stat is-accent">
                    <div class="db-stat-label">Open-source products</div>
                    <div class="db-stat-value">{{ number_format($sum['products'] ?? 0) }}</div>
                    <div class="db-stat-sub">{{ number_format($sum['platforms'] ?? 0) }} platforms, {{ number_format($sum['libraries'] ?? 0) }} libraries
                        <x-db.provenance-mark tier="derived" compact>
                            <p>Detected by Databook’s passive scan of City websites, not published by the City.</p>
                        </x-db.provenance-mark>
                    </div>
                </div>
                <div class="db-stat">
                    <div class="db-stat-label">City sites</div>
                    <div class="db-stat-value">{{ number_format($sum['hosts'] ?? 0) }}</div>
                    <div class="db-stat-sub">running at least one of them, of {{ number_format($scan['hosts'] ?? 0) }} scanned</div>
                </div>
                <div class="db-stat">
                    <div class="db-stat-label">Agencies</div>
                    <div class="db-stat-value">{{ number_format($sum['orgs'] ?? 0) }}</div>
                    <div class="db-stat-sub">whose sites run one</div>
                </div>
            </div>

            @foreach($groups as $g)
                <h2 class="db-section-title mt-4">{{ $g['title'] }}</h2>
                <p class="ds-band-lead">{{ $g['lead'] }}</p>
                @if(empty($g['rows']))
                    <p class="ds-rough">None seen on evidence strong enough to publish.</p>
                @else
                    <div class="ds-table-wrap" id="{{ $g['id'] }}">
                        <table class="db-table">
                            <thead><tr><th>Product</th><th>Licence</th><th class="os-num">Sites</th><th>Agencies</th><th>How we know</th></tr></thead>
                            <tbody>
                            @foreach($g['rows'] as $p)
                                @php $e = $evidence[$p['evidence']] ?? null; @endphp
                                <tr>
                                    <td><strong>{{ $p['component'] }}</strong>
                                        <details>
                                            <summary class="os-sub">{{ $p['host_count'] === 1 ? 'The site' : 'The ' . $p['host_count'] . ' sites' }}</summary>
                                            <ul class="os-list">
                                                @foreach($p['hosts'] as $h)
                                                    @php $href = $hostHref($h); @endphp
                                                    <li class="os-host">@if($href)<a href="{{ $href }}">{{ $h['host'] }}</a>@else{{ $h['host'] }}@endif</li>
                                                @endforeach
                                            </ul>
                                        </details>
                                    </td>
                                    <td>@if(!empty($p['licence'])){{ $p['licence'] }}@else<span class="os-sub">not checked yet</span>@endif
                                        @if(!empty($p['homepage']))<span class="os-sub"><a href="{{ $p['homepage'] }}" rel="nofollow noopener external">Project site</a></span>@endif
                                    </td>
                                    <td class="os-num" data-order="{{ $p['host_count'] }}">{{ number_format($p['host_count']) }}</td>
                                    <td>
                                        @forelse($p['orgs'] as $o)
                                            @php $oh = \App\Custom\DigitalServicesScope::orgHref($o['id'], $o['name']); @endphp
                                            <span class="os-sub">@if($oh)<a href="{{ $oh }}">{{ $o['name'] }}</a>@else{{ $o['name'] }}@endif</span>
                                        @empty
                                            <span class="os-sub">Not matched to an agency</span>
                                        @endforelse
                                    </td>
                                    <td>@if($e)<span class="db-badge {{ $e[2] }}">{{ $e[0] }}</span><span class="os-sub">{{ $e[1] }}</span>@endif</td>
                                </tr>
                            @endforeach
                            </tbody>
                        </table>
                    </div>
                @endif
            @endforeach

            <h2 class="db-section-title mt-4">What this list cannot see yet</h2>
            <ul>
                @php $lastRun = !empty($scan['scanned']) ? ', last run ' . $scan['scanned'] : ''; @endphp
                <li>It reads one source so far: a passive monthly scan of {{ number_format($scan['hosts'] ?? 0) }} City
                    websites{{ $lastRun }}. Sites that refused the
                    automated request or did not answer are not covered, and software on the City’s internal network
                    is invisible from outside.</li>
                <li>Absence from this list is not evidence the City does not use something.</li>
                <li>The licence is the product’s own, from its project; where it depends on a version the scan
                    does not record, it reads “not checked yet”.</li>
            </ul>
        @endif
    </div>
</div>
@endsection
