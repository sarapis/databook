@extends('layout')

@section('head')
<style>
    /* Digital Services Analysis: Vendors — the table moved from the Overview's
       tabs in the 2026-08-21 reorg (docs/DIGITAL-REFORM-REORG-PLAN.md). */
    .db-page-lead { max-width: none; }
</style>
@include('procurement.partials.ds-styles')
@endsection

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
@php
    $fmtM = \App\Custom\Money::short(...);
    // The states map's data (owner, 2026-09-30): vendor count per state name, money and
    // the largest names for the tooltip. ⚠ Read by @section('scripts'), so set HERE, in
    // the unconditional top block; built here so the script derives nothing.
    $vendorLocMap = [];
    foreach ((is_array($vendorLoc ?? null) ? ($vendorLoc['states'] ?? []) : []) as $b) {
        $vendorLocMap[$b['name']] = ['vendors' => (int) $b['vendors'], 'committed' => (float) $b['committed'],
                                     'top' => array_map(function ($t) { return $t['vendor_name']; }, $b['top_vendors'] ?? [])];
    }
@endphp
<div class="inner_container">
    <div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">

        {{-- Inside its project site the top menu's Home is the way back (decision 26). --}}
        @if (empty($siteFrame))
        <a href="{{ route('research.digital-reform') }}" class="db-btn db-btn-ghost db-btn-sm mb-2"><i class="bi bi-arrow-left"></i> Digital Services</a>
        @endif
        <h1>Vendors</h1>
        @include('project-site._citing')
        <p class="db-page-lead">
            The {{ number_format($vendors['total'] ?? 0) }} companies holding at least one
            <strong>contract classified as technology</strong>, ranked by <strong>awarded</strong> value.
        </p>
        @include('sub.analysis-tag')
        @include('sub.digital-scope-note', ['scope' => $scope ?? []])

        {{-- The same two views the Overview's Vendors band previews (2026-09-23),
             always at the DEFAULT ranking — see digitalReformVendors(). --}}
        <div class="mt-3 mb-4">
            @include('procurement.partials.vendors-book')
        </div>
        {{-- ⚠ The top-5 tiles that sat here are gone: the band's "Largest by
             committed value" list is the same ranking, eight deep. --}}
        <details class="lic-more mb-4">
            <summary>Why committed value, not payments</summary>
            <p class="lic-sub mb-0 mt-1">
                A vendor holding master agreements is paid under the purchase orders agencies raise
                against them, which carry their own contract ids. Ranking by payments would push
                exactly the largest relationships to the bottom.
            </p>
        </details>

        <div class="db-table-wrap mb-5" id="digital-vendors">
            <div class="px-3 pt-3">
                <form method="GET" action="{{ url()->current() }}#digital-vendors" class="db-filter-bar dr-filter-form">
                    @foreach(request()->except(['vendor_q','vendor_page']) as $k => $v)
                        <input type="hidden" name="{{ $k }}" value="{{ $v }}">
                    @endforeach
                    <div class="db-search">
                        <i class="bi bi-search"></i>
                        <input type="search" name="vendor_q" value="{{ $vendorQ }}" placeholder="Search vendors&hellip;" aria-label="Search vendors">
                    </div>
                    <button type="submit" class="db-btn db-btn-primary db-btn-sm"><i class="bi bi-search"></i> Search</button>
                    @if($vendorQ)
                        <a href="{{ url()->current() }}?{{ http_build_query(request()->except(['vendor_q','vendor_page'])) }}#digital-vendors" class="db-btn db-btn-ghost db-btn-sm">Clear</a>
                    @endif
                </form>
                {{-- ⚠ "Digital Share" retired here. It divided a vendor's tagged spend by
                     their TOTAL City spend, which ranked a physical-guard company fifth
                     at "100% digital". The honest columns are the confirmed ones. --}}
                <p class="text-muted mb-3" style="font-size: var(--db-text-sm);">
                    Technology contracts only, not a vendor&rsquo;s whole City book. <em>Sells</em>
                    lists the publishers a reseller carries.
                </p>
            </div>
            <div class="table-responsive">
                <table class="db-table db-table-striped">
                    <thead>
                        <tr>
                            <th>
                                <a href="{{ request()->fullUrlWithQuery(['vendor_sort' => 'name', 'vendor_order' => ($vendorSort == 'name' && $vendorOrder == 'asc') ? 'desc' : 'asc']) }}#digital-vendors" class="text-decoration-none text-dark">
                                    Vendor @if($vendorSort == 'name'){!! $vendorOrder == 'asc' ? '&uarr;' : '&darr;' !!}@endif
                                </a>
                            </th>
                            <th class="db-num">
                                <a href="{{ request()->fullUrlWithQuery(['vendor_sort' => 'contracts', 'vendor_order' => ($vendorSort == 'contracts' && $vendorOrder == 'asc') ? 'desc' : 'asc']) }}#digital-vendors" class="text-decoration-none text-dark">
                                    Technology contracts @if($vendorSort == 'contracts'){!! $vendorOrder == 'asc' ? '&uarr;' : '&darr;' !!}@endif
                                </a>
                            </th>
                            <th class="db-num">
                                <a href="{{ request()->fullUrlWithQuery(['vendor_sort' => 'amount', 'vendor_order' => ($vendorSort == 'amount' && $vendorOrder == 'asc') ? 'desc' : 'asc']) }}#digital-vendors" class="text-decoration-none text-dark">
                                    Committed @if($vendorSort == 'amount'){!! $vendorOrder == 'asc' ? '&uarr;' : '&darr;' !!}@endif
                                </a>
                            </th>
                            <th class="db-num">Agencies</th>
                            <th>Sells</th>
                        </tr>
                    </thead>
                    <tbody>
                        @forelse(($vendors['vendors'] ?? []) as $vendor)
                        @php
                            $sells = $vendor['sells'] ?? [];
                            $sellsTotal = $vendor['sells_total'] ?? 0;
                        @endphp
                        <tr>
                            <td>
                                @if($vendor['vendor_id'] ?? null)
                                    <a href="/procurement/vendor/{{ $vendor['vendor_id'] }}">{{ $vendor['vendor_name'] }}</a>
                                @else
                                    <a href="/procurement/vendors?q={{ urlencode($vendor['vendor_name']) }}">{{ $vendor['vendor_name'] }}</a>
                                @endif
                            </td>
                            <td class="db-num">{{ number_format($vendor['contract_count'] ?? 0) }}</td>
                            <td class="db-num">{{ $fmtM($vendor['total_awarded'] ?? 0) }}@if ((float) ($vendor['total_ceiling'] ?? 0) > 0)<div class="small text-muted" title="{{ \App\Custom\AuthorizedLimit::DEFINITION }}">+ {{ $fmtM($vendor['total_ceiling']) }} registered amount</div>@endif</td>
                            <td class="db-num">{{ number_format($vendor['agencies'] ?? 0) }}</td>
                            <td class="small">
                                @if($sellsTotal > 0)
                                    {{ implode(', ', $sells) }}
                                    @if($sellsTotal > count($sells))
                                        <span class="text-muted">and {{ number_format($sellsTotal - count($sells)) }} more
                                        ({{ number_format($sellsTotal) }} publishers in total)</span>
                                    @endif
                                @else
                                    <span class="text-muted">No licensed products &mdash; services, hardware or telecom</span>
                                @endif
                            </td>
                        </tr>
                        @empty
                        <tr><td colspan="5" class="text-center text-muted py-4">No vendors match &ldquo;{{ $vendorQ }}&rdquo;.</td></tr>
                        @endforelse
                    </tbody>
                </table>
            </div>
            @if(($vendors['total_pages'] ?? 0) > 1)
            <div class="db-table-footer">
                <span class="db-table-count">Page {{ $vendorPage }} of {{ number_format($vendors['total_pages']) }} · {{ number_format($vendors['total'] ?? 0) }} entries</span>
                <nav aria-label="Vendors pagination">
                    <ul class="pagination db-pagination mb-0">
                        <li class="page-item {{ $vendorPage == 1 ? 'disabled' : '' }}">
                            @if($vendorPage == 1)<span class="page-link">Previous</span>@else<a class="page-link" href="{{ request()->fullUrlWithQuery(['vendor_page' => $vendorPage - 1]) }}#digital-vendors">Previous</a>@endif
                        </li>
                        <li class="page-item {{ $vendorPage >= ($vendors['total_pages'] ?? 1) ? 'disabled' : '' }}">
                            @if($vendorPage >= ($vendors['total_pages'] ?? 1))<span class="page-link">Next</span>@else<a class="page-link" href="{{ request()->fullUrlWithQuery(['vendor_page' => $vendorPage + 1]) }}#digital-vendors">Next</a>@endif
                        </li>
                    </ul>
                </nav>
            </div>
            @endif
        </div>

        {{-- ================= WHERE VENDORS ARE BASED (owner, 2026-09-30) =================
             By headquarters: US states by the company the City PAYS, countries by its
             ultimate PARENT. Each location is a hand edit, else grounded research with
             citations (research_vendor_hq.py), else the address the vendor registered in
             PASSPort; `sources` says how many of each. Money is the table's own: committed,
             with master-agreement ceilings stated apart and never added. --}}
        @php
            $vl = is_array($vendorLoc ?? null) ? $vendorLoc : null;
            $vlStates = $vl['states'] ?? [];
            $vlCountries = $vl['countries'] ?? [];
            $vlSrc = $vl['sources'] ?? [];
            $vlTop = function ($b) {
                $names = array_map(function ($t) { return $t['vendor_name']; }, $b['top_vendors'] ?? []);
                return count($names) ? 'Largest by committed value: ' . implode('; ', $names) . '.' : '';
            };
            $vlCeil = function ($b) use ($fmtM) {
                return ((float) ($b['ceiling'] ?? 0)) > 0
                    ? 'Not included: ' . $fmtM($b['ceiling']) . ' registered amount on master agreements. ' . \App\Custom\AuthorizedLimit::DEFINITION
                    : '';
            };
            // Composed here: a Blade directive glued to the word before it is not compiled.
            $vlRest = number_format($vlSrc['passport'] ?? 0) . ' use the address registered in PASSPort'
                . (($vlSrc['curated'] ?? 0) > 0 ? ', ' . number_format($vlSrc['curated']) . ' are hand-edited' : '')
                . (($vlSrc['unknown'] ?? 0) > 0 ? ', and ' . number_format($vlSrc['unknown']) . ' are not known' : '') . '.';
        @endphp
        @include('procurement.partials.licenses-by', ['licBy' => $licBy ?? [], 'which' => 'vendor'])
        <div class="mb-5" id="vendor-locations">
            <h2 class="lic-h2"><i class="bi bi-geo-alt"></i> Where vendors are based</h2>
            @if($vl)
                <p class="lic-sub mb-3">
                    By headquarters: the map and the states table count the company the City pays; the countries
                    table counts its ultimate parent, so a US arm of a foreign firm is counted abroad there.
                    {{ number_format($vlSrc['researched'] ?? 0) }} of {{ number_format($vl['vendors'] ?? 0) }} locations are
                    <span class="db-badge db-badge-neutral">AI-researched</span> with cited sources{!! \App\Custom\HelpIcon::info('Each researched location comes from a web search with citations; an answer the search did not support is discarded, never guessed. Where there is none, the address the vendor registered with the City in PASSPort is used, which can be a branch office. A hand edit always wins.') !!};
                    {{ $vlRest }}
                </p>
                <div class="row g-3">
                    <div class="col-lg-7">
                        <div class="db-chart-card h-100">
                            <div class="db-chart-head"><span class="db-chart-title">Vendor headquarters by state</span></div>
                            <div class="db-chart-body" style="height: 380px;"><canvas id="vendorStateMap" aria-label="Map of US states shaded by how many of the City's technology vendors are headquartered there"></canvas></div>
                            <p class="ds-chart-note">Shaded by the number of vendors headquartered in each state (a log scale, so New York does not wash out the rest). Hover or tap a state for its vendors and committed value.</p>
                        </div>
                    </div>
                    <div class="col-lg-5">
                        <div class="db-table-wrap h-100">
                            <table class="db-table db-dt" id="vendorStateTable">
                                <thead><tr><th>State</th><th class="lic-num">Vendors</th>
                                    <th class="lic-num">Committed{!! \App\Custom\HelpIcon::info('What the ordinary contracts of the vendors headquartered there obligate. ' . \App\Custom\AuthorizedLimit::DEFINITION) !!}</th></tr></thead>
                                <tbody>
                                @foreach($vlStates as $b)
                                    <tr>
                                        <td>{{ $b['name'] }}{!! \App\Custom\HelpIcon::info($vlTop($b)) !!}</td>
                                        <td class="lic-num" data-order="{{ (int) $b['vendors'] }}">{{ number_format($b['vendors']) }}</td>
                                        <td class="lic-num" data-order="{{ (int) $b['committed'] }}">{{ $fmtM($b['committed']) }}{!! \App\Custom\HelpIcon::info($vlCeil($b)) !!}</td>
                                    </tr>
                                @endforeach
                                </tbody>
                            </table>
                        </div>
                    </div>
                </div>
                <div class="db-table-wrap mt-3">
                    <div class="px-3 pt-3"><h3 class="lic-h2" style="font-size: var(--db-text-base);">By country of the parent company</h3></div>
                    <table class="db-table db-dt" id="vendorCountryTable">
                        <thead><tr><th>Country</th><th class="lic-num">Vendors</th><th class="lic-num">Contracts</th>
                            <th class="lic-num">Committed{!! \App\Custom\HelpIcon::info('What the ordinary contracts of those vendors obligate. ' . \App\Custom\AuthorizedLimit::DEFINITION) !!}</th></tr></thead>
                        <tbody>
                        @foreach($vlCountries as $b)
                            <tr>
                                <td>{{ $b['name'] }}{!! \App\Custom\HelpIcon::info($vlTop($b)) !!}</td>
                                <td class="lic-num" data-order="{{ (int) $b['vendors'] }}">{{ number_format($b['vendors']) }}</td>
                                <td class="lic-num" data-order="{{ (int) $b['contracts'] }}">{{ number_format($b['contracts']) }}</td>
                                <td class="lic-num" data-order="{{ (int) $b['committed'] }}">{{ $fmtM($b['committed']) }}{!! \App\Custom\HelpIcon::info($vlCeil($b)) !!}</td>
                            </tr>
                        @endforeach
                        </tbody>
                    </table>
                </div>
            @else
                <p class="text-muted">Vendor locations are not available right now.</p>
            @endif
        </div>

    </div> <!-- /.container -->
</div> <!-- /.inner_container -->
@endsection

@section('scripts')
@include('sub.chartjs')
{{-- The states map (owner, 2026-09-30): the choropleth plugin and the US shapes, both from jsdelivr. --}}
<script src="https://cdn.jsdelivr.net/npm/chartjs-chart-geo@4"></script>
<script>
document.addEventListener('DOMContentLoaded', function () {
    var el = document.getElementById('vendorStateMap');
    var byState = @json($vendorLocMap ?? []);
    if (!el || !window.Chart || !window.ChartGeo) { return; }
    var money = function (v) { return window.DBChart ? DBChart.money(v) : ('$' + Math.round(v)); };
    fetch('https://cdn.jsdelivr.net/npm/us-atlas@3/states-10m.json').then(function (r) { return r.json(); }).then(function (us) {
        var nation = ChartGeo.topojson.feature(us, us.objects.nation).features[0];
        var states = ChartGeo.topojson.feature(us, us.objects.states).features;
        new Chart(el, {
            type: 'choropleth',
            data: {
                labels: states.map(function (d) { return d.properties.name; }),
                datasets: [{
                    label: 'Vendors headquartered',
                    outline: nation,
                    // ⚠ A state with no vendor is NaN, drawn in the neutral "missing" colour:
                    // a log scale has no place for zero.
                    data: states.map(function (d) {
                        var s = byState[d.properties.name];
                        return { feature: d, value: s ? s.vendors : NaN };
                    })
                }]
            },
            options: {
                showOutline: true,
                plugins: {
                    legend: { display: false },
                    tooltip: { callbacks: { label: function (c) {
                        var s = byState[c.raw.feature.properties.name];
                        if (!s) { return c.raw.feature.properties.name + ': no vendors'; }
                        var out = [c.raw.feature.properties.name + ': ' + s.vendors + (s.vendors === 1 ? ' vendor' : ' vendors'),
                                   money(s.committed) + ' committed'];
                        if (s.top.length) { out.push('Largest: ' + s.top.join('; ')); }
                        return out;
                    } } }
                },
                scales: {
                    projection: { axis: 'x', projection: 'albersUsa' },
                    color: { axis: 'x', type: 'colorLogarithmic', interpolate: 'blues', missing: '#eef0f3',
                             legend: { position: 'bottom-right', align: 'right' } }
                }
            }
        });
    }).catch(function () { el.closest('.db-chart-card').querySelector('.ds-chart-note').textContent = 'The map could not load; the table beside it has every state.'; });
});
document.addEventListener('DOMContentLoaded', function () {
    if (!window.Chart) { return; }
    if (window.DBChart) { DBChart.apply(Chart); }
    @include('procurement.partials.slice-pies-js')
    @include('procurement.partials.vendors-book-js')
    // AFTER the pies: the HTML legends are the only legend.
    paintLegends();
});
</script>
@endsection
