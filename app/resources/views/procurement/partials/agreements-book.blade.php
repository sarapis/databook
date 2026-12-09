{{-- ============================================================
     THE AGREEMENTS BOOK — vendors holding the most running headroom, the
     agreements running out soonest, ceiling running in each year. ONE partial
     for the Overview's Agreements band AND the Agreements page, which leads
     with it (2026-09-23). Needs $agrBlocks
     (ProcurementController::_agreementsBookBlocks). The JS half is
     `agreements-book-js`.
     ⚠ Every figure is a CEILING, never spend.
     ============================================================ --}}
@php
    $ab = $agrBlocks ?? null;
    if (!isset($fmtM)) {
        $fmtM = \App\Custom\Money::short(...);
    }
@endphp
            @if($ab)
            @php
                $agrActive = $ab['active'] ?? ['count' => 0, 'ceiling' => 0];
                // Served: a parsed end date before today (audit M3), never count - active.
                $agrEnded  = (int) ($ab['ended'] ?? 0);
                $agrUniverse = number_format((int) ($ab['passport_count'] ?? 0)) . ' in PASSPort, '
                    . number_format((int) ($ab['checkbook_only'] ?? 0)) . ' registered only in Checkbook NYC';
            @endphp
            <div class="row g-4 mb-4">
                <div class="{{ empty($agencySlice) ? 'col-lg-6' : 'col-lg-5' }}">
                    <div class="db-chart-card h-100">
                        <div class="db-chart-head">
                            <span class="db-chart-title">Vendors holding the largest running registered amounts</span>
                        </div>
                        <div class="db-table-wrap">
                            <div class="ds-scroll-x"><table class="db-table">
                                <thead><tr>
                                    <th>Vendor</th><th class="text-end">Agreements</th>
                                    <th class="text-end">Active registered amount</th>
                                </tr></thead>
                                <tbody>
                                @foreach($ab['vendors_active'] ?? [] as $v)
                                    <tr>
                                        {{-- ⚠ Linked only where the name resolved to exactly ONE
                                             supplier id. 48 vendor names hold more than one row,
                                             and a link there sends a reader to an arbitrary one
                                             of two companies. --}}
                                        <td>
                                            @if(!empty($v['vendor_id']))
                                            <a href="{{ route('procurement.vendor', ['id' => $v['vendor_id']]) }}">{{ $v['vendor_name'] ?? '' }}</a>
                                            @else
                                            {{ $v['vendor_name'] ?? '' }}
                                            @endif
                                        </td>
                                        <td class="text-end">{{ number_format($v['agreements'] ?? 0) }}</td>
                                        <td class="text-end">{{ $fmtM($v['ceiling'] ?? 0) }}</td>
                                    </tr>
                                @endforeach
                                </tbody>
                            </table></div>
                        </div>
                        <p class="ds-chart-note">
                            Top {{ count($ab['vendors_active'] ?? []) }} of
                            {{ number_format($ab['vendors_active_n'] ?? 0) }} vendors holding an
                            agreement that is still running. Registered amount, not spend.
                        </p>
                    </div>
                </div>
                {{-- ⚠ On the agency tab its table sorts by end date, so the soonest-ending
                     list repeats it; the year chart takes its place in this row. --}}
                @if(empty($agencySlice))
                <div class="col-lg-6">
                    <div class="db-chart-card h-100">
                        <div class="db-chart-head">
                            <span class="db-chart-title">Running out soonest</span>
                        </div>
                        <div class="db-table-wrap">
                            <div class="ds-scroll-x"><table class="db-table">
                                <thead><tr>
                                    <th>Agreement</th><th class="text-end">Ends</th>
                                    <th class="text-end">Registered amount</th><th class="text-end">Spent to date</th>
                                </tr></thead>
                                <tbody>
                                @foreach($ab['soonest'] ?? [] as $r)
                                    <tr>
                                        <td>
                                            @if(!empty($r['ctr_id']))
                                            <a href="{{ route('procurement.contract', ['id' => $r['ctr_id']]) }}">{{ $r['title'] ?: $r['contract_id'] }}</a>
                                            @else
                                            {{ $r['title'] ?: $r['contract_id'] }}
                                            @endif
                                        </td>
                                        <td class="text-end text-muted">{{ \App\Custom\DateText::date($r['end_date'] ?? null) ?? '' }}</td>
                                        <td class="text-end">{{ $fmtM($r['ceiling'] ?? 0) }}</td>
                                        {{-- ⚠⚠ "Not tracked here", NEVER "$0": a rendered $0 would assert
                                             the City has paid nothing against an agreement it may be
                                             drawing on. Checkbook's spent-to-date first; where Checkbook
                                             has none, the payments traced through its orders, marked so
                                             (audit H9: QIAGEN and Oracle read "not tracked" with
                                             $0.9M and $137.5M traced). --}}
                                        <td class="text-end text-muted">
                                            @if(($r['spent'] ?? null) !== null)
                                                {{ $fmtM($r['spent']) }}
                                            @elseif(($r['paid_orders'] ?? null) !== null)
                                                {{ $fmtM($r['paid_orders']) }} <span class="small">through its orders</span>
                                            @else
                                                Not tracked here
                                            @endif
                                        </td>
                                    </tr>
                                @endforeach
                                </tbody>
                            </table></div>
                        </div>
                        <p class="ds-chart-note">
                            The {{ count($ab['soonest'] ?? []) }} nearest of
                            {{ number_format((int) ($agrActive['count'] ?? 0)) }} still running.
                            {{ number_format($agrEnded) }} of {{ number_format($ab['count'] ?? 0) }}
                            have already ended. Spent to date is Checkbook NYC's figure for the agreement.
                        </p>
                    </div>
                </div>
                @else
                <div class="col-lg-7">
                    @include('procurement.partials.agreements-year-card', ['ab' => $ab, 'fmtM' => $fmtM, 'cardClass' => 'h-100'])
                </div>
                @endif
            </div>

            @if(empty($agencySlice))
            @include('procurement.partials.agreements-year-card', ['ab' => $ab, 'fmtM' => $fmtM])
            @endif
            <p class="ds-chart-note">
                {{ number_format($ab['count'] ?? 0) }} registered technology master agreements ({{ $agrUniverse }}),
                {{ $fmtM($ab['ceiling'] ?? 0) }} of registered amount in total;
                {{ number_format((int) ($agrActive['count'] ?? 0)) }} still running
                ({{ $fmtM($agrActive['ceiling'] ?? 0) }}).
                {{-- Audit M9: the spent and traced figures above are batch figures with dates. --}}
                {{ \App\Custom\MasterFigures::asOf($ab['as_of'] ?? []) }}
            </p>
            @else
            <p class="text-muted">Agreement data is not available right now.</p>
            @endif
