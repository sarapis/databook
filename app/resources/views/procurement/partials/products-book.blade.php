{{-- ============================================================
     THE PRODUCTS BOOK — value by function, the largest families, value by
     procurement route. ONE partial for the Overview's Products band AND the
     Products page, which leads with it (2026-09-23). Needs $prodBlocks
     (ProcurementController::_productsBookBlocks). The middle chart is the
     largest-families list by default and "Value by kind" when the page passes
     $prodMiddle = 'kind' (the agency tab), and the How-it-is-bought table
     (partials/money-routes) when it passes 'routes' with $bookMoney and
     $bookContracts (the Products page, owner 2026-09-30). The JS half is
     `products-book-js`, which needs `slice-pies-js`.
     ============================================================ --}}
@php
    $pb = $prodBlocks ?? null;
    // ⚠ Defined here when the including page has not, so the partial carries its
    // own dependencies. Same formatter and renderer as the Overview's.
    if (!isset($fmtM)) {
        $fmtM = \App\Custom\Money::short(...);
    }
    // ⚠ The link rule has ONE owner, App\Custom\SliceLinks; this is only a name for it.
    // The How-it-is-bought table needs half the row (four columns); the two pies
    // beside it take a quarter each, as they do on the agency tab.
    $bookRoutes = ($prodMiddle ?? 'families') === 'routes';
    $bookSide = $bookCol ?? ($bookRoutes ? 'col-lg-3 col-md-6' : 'col-lg-4');
    $bookMid  = $bookCol ?? ($bookRoutes ? 'col-lg-6' : 'col-lg-4');
    $bookLinks = function ($block, $route, $param) {
        return \App\Custom\SliceLinks::links($block, $route, $param);
    };
    // ⭐ What every chart here measures (App\Custom\FamilyRank): FY paid, both routes,
    // once loaded; committed while the payment scan is cold. Each note says which.
    $bookBasis = $pb ? \App\Custom\FamilyRank::basis(!empty($pb['paid']), $pb['fy'] ?? null) : 'committed';
    $bookBasisNote = ($pb && !empty($pb['paid']))
        ? 'By what the City paid in FY' . ($pb['fy'] ?? '') . ', own contracts plus orders under master agreements. '
            // How old the order money is (audit M9 follow-up, test_master_sources.py).
            . \App\Custom\MasterFigures::asOf($pb['as_of'] ?? [])
        : 'By committed value; master agreements count $0 until payments load.';
@endphp
            @if($pb)
            {{-- `bookBare` (the agency tab) leaves the row to the caller, which puts
                 the Data band's card in the same row; `bookCol` sizes the cards. --}}
            @if(empty($bookBare))<div class="row g-4">@endif
                <div class="{{ $bookSide }}">
                    <div class="db-chart-card h-100">
                        <div class="db-chart-head"><span class="db-chart-title">Value by function</span></div>
                        <div class="db-chart-body" style="height: 260px;"><canvas id="ovFunctionChart"></canvas></div>
                        <div class="ds-seglinks">
                            @foreach($bookLinks($pb['functions'], 'research.digital-reform.product-capability', 'cap') as $l)
                                @if($l['href'])<a href="{{ $l['href'] }}" data-c="{{ $l['color'] }}"><i class="ds-sw"></i>{{ $l['label'] }}</a>@else<span data-c="{{ $l['color'] }}"><i class="ds-sw"></i>{{ $l['label'] }}</span>@endif
                            @endforeach
                        </div>
                        {{-- ⚠ THE COVERAGE IS STATED, NOT IMPLIED. A function view
                             that reaches 98% of the money reads as the whole of it
                             unless it says otherwise, and the contracts it misses
                             were never given a function at all — which is a
                             different thing from the "not identified" wedge inside
                             the chart. --}}
                        <p class="ds-chart-note">
                            What the product is for. Covers
                            {{ $fmtM($pb['fn_value'] ?? 0) }} of
                            {{ $fmtM($pb['summary']['total_value'] ?? 0) }} committed;
                            {{ number_format(($pb['summary']['contracts'] ?? 0) - ($pb['fn_contracts'] ?? 0)) }}
                            contracts carry no function at all and are not shown. Wedges: {{ lcfirst($bookBasisNote) }}
                        </p>
                    </div>
                </div>
                {{-- The Products page's How-it-is-bought table goes in the RIGHT column
                     (owner, 2026-09-30), after the route pie: see the end of the row. --}}
                @if(($prodMiddle ?? 'families') === 'routes')
                @elseif(($prodMiddle ?? 'families') === 'kind')
                <div class="{{ $bookCol ?? 'col-lg-4' }}">
                    <div class="db-chart-card h-100">
                        <div class="db-chart-head"><span class="db-chart-title">Value by kind</span></div>
                        {{-- ⚠ BARS, not a pie (Products gap #1, 2026-09-25): every kind shows,
                             unfolded, largest first. Links from the one owner (SliceLinks), and
                             an agency tab's `bookOrg` keeps each bar on that agency's list.
                             The abstention bar is grey and never a link. --}}
                        @php
                            $kindBlock = $pb['kinds'] ?? ['items' => [], 'max' => 0];
                            $kindLinks = \App\Custom\SliceLinks::links($kindBlock, 'research.digital-reform.products', 'class', 'family-detail',
                                                                         !empty($bookOrg) ? ['org' => (int) $bookOrg] : []);
                            $kindMax = max(1.0, (float) ($kindBlock['max'] ?? 0));
                        @endphp
                        <div class="ds-rank ds-kind-bars">
                            @foreach($kindBlock['items'] ?? [] as $ki => $k)
                                @php
                                    $kHref = $kindLinks[$ki]['href'] ?? null;
                                    // A real kind is never "0%": below the rounding it reads "<0.1%".
                                    $kShare = ($k['share'] <= 0 && $k['value'] > 0) ? '<0.1%' : $k['share'] . '%';
                                    $kTitle = number_format($k['contracts']) . ' contracts, ' . $kShare . ' of the value ' . $bookBasis;
                                @endphp
                                @if($kHref)<a class="ds-bar-row" href="{{ $kHref }}" title="{{ $kTitle }}">@else<div class="ds-bar-row ds-bar-abstain" title="{{ $kTitle }}">@endif
                                    <span class="ds-bar-name">{{ $k['label'] }}</span>
                                    <span class="ds-bar-val">{{ $fmtM($k['value']) }} <span class="ds-bar-share">{{ $kShare }}</span></span>
                                    <span class="ds-bar-track" aria-hidden="true"><i style="width: {{ max(1, round(100 * $k['value'] / $kindMax)) }}%;"></i></span>
                                @if($kHref)</a>@else</div>@endif
                            @endforeach
                        </div>
                        <p class="ds-chart-note">
                            What kind of purchase it is. {{ $bookBasisNote }} Pick one to list its contracts;
                            <a href="#classes">the table below</a> gives each kind's lever.
                        </p>
                    </div>
                </div>
                @else
                <div class="{{ $bookCol ?? 'col-lg-4' }}">
                    <div class="db-chart-card h-100">
                        <div class="db-chart-head"><span class="db-chart-title">Largest publishers</span></div>
                        <div class="ds-rank">
                            @foreach($pb['families'] as $f)
                                <a class="ds-rank-row" @if ($famHref = \App\Custom\FamilyLink::href($f['slug'] ?? '')) href="{{ $famHref }}" @endif>
                                    <span class="ds-rank-name">{{ $f['key'] ?? '' }}</span>
                                    <span class="ds-rank-val">{{ $fmtM(\App\Custom\FamilyRank::figure($f, !empty($pb['families_paid']))) }}</span>
                                </a>
                            @endforeach
                        </div>
                        <p class="ds-chart-note">
                            Top {{ count($pb['families']) }} of {{ number_format($pb['totals']['families'] ?? 0) }},
                            @if(!empty($pb['families_paid']))
                                by what the City paid in FY{{ $pb['families_fy'] }}, own contracts plus orders under master agreements.
                            @else
                                by committed value; master agreements count $0 until payments load.
                            @endif
                        </p>
                    </div>
                </div>
                @endif
                <div class="{{ $bookSide }}">
                    <div class="db-chart-card h-100">
                        <div class="db-chart-head"><span class="db-chart-title">Value by procurement route</span></div>
                        <div class="db-chart-body" style="height: 260px;"><canvas id="ovRouteChart"></canvas></div>
                        <div class="ds-seglinks">
                            {{-- ⚠ To the PRODUCTS drill-down, not the Contracts page: this pie counts
                                 licence contracts, and Contracts lists every tech contract (measured
                                 2026-09-25: a 735-contract slice opened a 2,157-contract list). An agency
                                 tab passes `bookOrg`, so its slice opens that agency's list. --}}
                            @foreach(\App\Custom\SliceLinks::links($pb['route'], 'research.digital-reform.products', 'method', 'family-detail', !empty($bookOrg) ? ['org' => (int) $bookOrg] : []) as $l)
                                @if($l['href'])<a href="{{ $l['href'] }}" data-c="{{ $l['color'] }}"><i class="ds-sw"></i>{{ $l['label'] }}</a>@else<span data-c="{{ $l['color'] }}"><i class="ds-sw"></i>{{ $l['label'] }}</span>@endif
                            @endforeach
                        </div>
                        <p class="ds-chart-note">
                            How the purchase was made. {{ $bookBasisNote }} Pick one to list its contracts.
                        </p>
                    </div>
                </div>
                @if($bookRoutes)
                <div class="{{ $bookMid }}">
                    <div class="db-chart-card h-100">
                        <div class="db-chart-head"><span class="db-chart-title">How it is bought</span></div>
                        @include('procurement.partials.money-routes', ['mr' => $bookMoney ?? [], 'fmtM' => $fmtM, 'mrContracts' => $bookContracts ?? 0, 'mrInCard' => true])
                    </div>
                </div>
                @endif
            @if(empty($bookBare))</div>@endif
            @else
            <p class="text-muted">Product analysis is not available right now.</p>
            @endif
