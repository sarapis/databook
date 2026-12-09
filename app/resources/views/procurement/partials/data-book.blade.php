{{-- ============================================================
     THE DATA BOOK — value by kind, the largest data products, data spend by
     agency. ONE partial for the Overview's Data band AND the Data page, which
     leads with it (2026-09-23). Needs $dataBlocks
     (ProcurementController::_dataBookBlocks). The JS half is `data-book-js`,
     which needs `slice-pies-js`.
     ⚠ The CONTENT half only: the lens's two halves overlap by design.
     ============================================================ --}}
@php
    $db = $dataBlocks ?? null;
    // ⚠ Defined here when the including page has not, so the partial carries
    // its own dependencies. Same formatter as the Overview's.
    if (!isset($fmtM)) {
        $fmtM = \App\Custom\Money::short(...);
    }
    // `orgProfile` takes an id AND a decorative slug; Str::slug is correct here
    // because the id carries identity. ⚠ NULL id -> plain text: an agency the
    // alias seed cannot resolve would otherwise deep-link to the wrong profile.
    // ⚠ Its Digital Services tab when in scope, else its profile (\App\Custom\DigitalServicesScope::orgHref).
    $dbOrgHref = function ($id, $name) {
        return \App\Custom\DigitalServicesScope::orgHref($id, $name ?? '');
    };
    // ⭐ What the three views measure (App\Custom\FamilyRank): FY paid, both routes,
    // once loaded; committed while the payment scan is cold. Each note says which.
    $dbPaid = $db && !empty($db['paid']);
    $dbBasisNote = $dbPaid
        ? 'By what the City paid in FY' . ($db['fy'] ?? '') . ', own contracts plus orders under master agreements. '
            // How old the order money is (audit M9 follow-up, test_master_sources.py).
            . \App\Custom\MasterFigures::ordersAsOf($db['as_of'] ?? [])
        : 'By committed value; master agreements count $0 until payments load.';
@endphp
            @if($db)
            @if(empty($bookBare))<div class="row g-4">@endif
                <div class="{{ $bookCol ?? (empty($agencySlice) ? 'col-lg-4' : 'col-lg-6') }}">
                    <div class="db-chart-card h-100">
                        {{-- On the agency tab this sits beside Products' own "Value by kind". --}}
                        <div class="db-chart-head"><span class="db-chart-title">{{ empty($agencySlice) ? 'Value by kind' : 'Data by kind' }}</span></div>
                        <div class="db-chart-body" style="height: 260px;"><canvas id="ovKindChart"></canvas></div>
                        <div class="ds-seglinks">
                            @foreach(\App\Custom\SliceLinks::links($db['kind'], 'research.digital-reform.product-capability', 'cap') as $l)
                                @if($l['href'])<a href="{{ $l['href'] }}" data-c="{{ $l['color'] }}"><i class="ds-sw"></i>{{ $l['label'] }}</a>@else<span data-c="{{ $l['color'] }}"><i class="ds-sw"></i>{{ $l['label'] }}</span>@endif
                            @endforeach
                        </div>
                        {{-- ⚠⚠ THE BIGGEST WEDGE IS AN ABSTENTION, AND THE NOTE SAYS SO.
                             "Function not identified" is the largest slice here by a
                             distance, so a reader who does not look at the legend would
                             take this chart as a breakdown of known kinds. It wears the
                             neutral AND states its share; a chart whose dominant wedge
                             means "we do not know" has to admit that in words. --}}
                        @php
                            // ⚠ From the helper, over the UNFOLDED rows (H12): never summed
                            // here from the pie's `values`, where an abstention ranked past
                            // fifth is already inside "N others".
                            // Same measure as the pie, whichever `_slices` was given.
                            $kindTot = (float) ($db['kind']['total'] ?? 0);
                            $kindUnk = (float) ($db['kind']['grey_value'] ?? 0);
                        @endphp
                        <p class="ds-chart-note">
                            What sort of data it is. {{ $dbBasisNote }}
                            @if($kindTot > 0 && $kindUnk > 0)
                                {{ number_format(100 * $kindUnk / $kindTot, 0) }}% of it
                                carries no identified kind.
                            @endif
                        </p>
                    </div>
                </div>
                {{-- ⚠ Not in an agency slice: its tables list every data family, so the
                     ranked list repeats them; and one agency is one slice in the agency
                     chart. Only the kind pie remains there. --}}
                @if(empty($agencySlice))
                <div class="{{ $bookCol ?? (empty($agencySlice) ? 'col-lg-4' : 'col-lg-6') }}">
                    <div class="db-chart-card h-100">
                        <div class="db-chart-head"><span class="db-chart-title">Largest data products</span></div>
                        <div class="ds-rank">
                            @foreach($db['products'] as $f)
                                <a class="ds-rank-row" @if ($famHref = \App\Custom\FamilyLink::href($f['slug'] ?? '')) href="{{ $famHref }}" @endif>
                                    <span class="ds-rank-name">{{ $f['key'] ?? '' }}</span>
                                    <span class="ds-rank-val">{{ $fmtM(\App\Custom\FamilyRank::figure($f, $dbPaid)) }}</span>
                                </a>
                            @endforeach
                        </div>
                        <p class="ds-chart-note">
                            Top {{ count($db['products']) }} of {{ number_format($db['families']) }}. {{ $dbBasisNote }}
                        </p>
                    </div>
                </div>
                <div class="col-lg-4">
                    <div class="db-chart-card h-100">
                        <div class="db-chart-head"><span class="db-chart-title">{{ $dbPaid ? 'Data spend by agency' : 'Data committed by agency' }}</span></div>
                        <div class="db-chart-body" style="height: 260px;"><canvas id="ovDataAgencyChart"></canvas></div>
                        <div class="ds-seglinks">
                            @foreach($db['agency']['items'] ?? [] as $it)
                                @php $oh = (!$it['grey'] && ($it['slug'] ?? '') !== '') ? $dbOrgHref($it['slug'], $it['label']) : null; @endphp
                                @if($oh)<a href="{{ $oh }}" data-c="{{ $it['color'] }}"><i class="ds-sw"></i>{{ $it['label'] }}</a>@else<span data-c="{{ $it['color'] }}"><i class="ds-sw"></i>{{ $it['label'] }}</span>@endif
                            @endforeach
                        </div>

                        {{-- ⚠ THE CONTENT HALF ONLY. That page's two halves overlap by
                             design, so there is no combined figure to show here and a
                             chart spanning both would be the one sum it exists to refuse. --}}
                        <p class="ds-chart-note">
                            {{ $dbBasisNote }} Bought <em>as</em> data:
                            @if($dbPaid){{ $fmtM($db['paid_total'] ?? 0) }} paid in FY{{ $db['fy'] }};@endif
                            {{ $fmtM($db['value']) }} committed over
                            {{ number_format($db['contracts']) }} contracts.
                        </p>
                    </div>
                </div>
                @endif
            @if(empty($bookBare))</div>@endif
            @else
            <p class="text-muted">The data lens is not available right now.</p>
            @endif
