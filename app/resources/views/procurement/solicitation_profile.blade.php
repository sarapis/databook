@extends('layout')

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
<div class="inner_container">
    <div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">

        {{-- Profile header --}}
        <div class="db-profile-header">
            <div class="db-profile-header-top">
                <div class="db-profile-logo"><i class="bi bi-megaphone" style="font-size: 2rem; color: var(--db-gray-500);"></i></div>
                <div class="db-profile-main">
                    <div class="db-profile-kicker">
                        <span class="db-type-label">Solicitation</span>
                        @if($solicitation['rfx_status'] ?? false)
                        <span class="db-badge {{ $solicitation['rfx_status'] == 'Released' ? 'db-badge-success' : 'db-badge-neutral' }}"><span class="db-dot"></span>{{ $solicitation['rfx_status'] }}</span>
                        @endif
                    </div>
                    <h1 class="db-profile-title">{{ $solicitation['epin'] ?? 'Solicitation' }}</h1>
                    <p class="db-profile-subtitle">{{ $solicitation['procurement_name'] ?? '' }}</p>
                </div>
            </div>
        </div>

        {{-- Key highlights --}}
        <div class="db-stat-grid mt-3 mb-4">
            <div class="db-stat">
                <div class="db-stat-label">Resulting Contracts</div>
                <div class="db-stat-value">{{ $stats['contract_count'] ?? 0 }}</div>
            </div>
            <div class="db-stat is-accent">
                <div class="db-stat-label">Committed @include('procurement.partials.source_badge', ['source' => 'mocs'])</div>
                <div class="db-stat-value" title="${{ number_format($stats['total_awarded'] ?? 0) }}">{{ \App\Custom\Money::short($stats['total_awarded'] ?? 0) }}</div>
                @if ((float) ($stats['total_ceiling'] ?? 0) > 0)
                <div class="db-stat-sub" title="{{ \App\Custom\AuthorizedLimit::DEFINITION }}">+ ${{ number_format($stats['total_ceiling']) }} registered amount, not added</div>
                @endif
            </div>
            <div class="db-stat">
                <div class="db-stat-label">Due Date</div>
                <div class="db-stat-value" style="font-size: var(--db-text-lg);">{{ \App\Custom\DateText::date($solicitation['due_date'] ?? null) ?? 'TBD' }}</div>
            </div>
        </div>

        <div class="row">
            {{-- Contents sidebar --}}
            @php
                $toc = [['details', 'Details'], ['id' => 'contracts', 'label' => 'Resulting Contracts', 'badge' => count($contracts)]];
                if (count($relatedNotices ?? []) > 0) $toc[] = ['id' => 'notices', 'label' => 'City Record Notices', 'badge' => count($relatedNotices)];
            @endphp
            <div class="col-md-3">
                <x-db.toc :items="$toc" />
            </div>

            {{-- Main content --}}
            <div class="col-md-9">
                <div id="details" class="db-anchor mb-5">
                    <h4 class="mb-3">Solicitation Details</h4>
                    <div class="db-card"><div class="db-card-body">
                        <dl class="db-meta-list">
                            <dt>Agency</dt>
                            <dd>{{ $solicitation['agency'] ?? 'N/A' }}</dd>
                            <dt>Status</dt>
                            <dd>{{ $solicitation['rfx_status'] ?? 'N/A' }}</dd>
                            <dt>Release Date</dt>
                            <dd>{{ \App\Custom\DateText::date($solicitation['release_date'] ?? null) ?? 'N/A' }}</dd>
                            <dt>Due Date</dt>
                            <dd>{{ \App\Custom\DateText::date($solicitation['due_date'] ?? null) ?? 'TBD' }}</dd>
                            <dt>Industry</dt>
                            <dd>{{ $solicitation['industry'] ?? 'N/A' }}</dd>
                            <dt>Procurement Method</dt>
                            <dd>{{ $solicitation['procurement_method'] ?? 'N/A' }}</dd>
                            <dt>Main Commodity</dt>
                            <dd>{{ $solicitation['main_commodity'] ?? 'N/A' }}</dd>
                        </dl>
                    </div></div>
                </div>

                <div id="contracts" class="db-anchor mb-5">
                    <div class="d-flex align-items-center mb-3" style="gap: var(--db-space-15);">
                        <h4 class="mb-0">Resulting Contracts</h4>
                        <span class="db-badge db-badge-neutral">{{ count($contracts) }}</span>
                    </div>
                    @if(count($contracts) > 0)
                    <div class="db-table-wrap">
                        <div class="table-responsive">
                            <table class="db-table">
                                <thead>
                                    <tr>
                                        <th>Contract ID</th>
                                        <th>Title</th>
                                        <th>Vendor</th>
                                        <th class="db-num">Value @include('procurement.partials.source_badge', ['source' => 'mocs'])</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    @foreach($contracts as $c)
                                    <tr>
                                        @php [$amtText, $amtNote] = \App\Custom\ContractAmount::cell($c, fn ($v) => '$' . number_format($v)); @endphp
                                        <td><a href="{{ route('procurement.contract', ['id' => $c['ctr_id']]) }}" class="fw-semibold">{{ $c['contract_id'] ?? 'In approval' }}</a></td>
                                        <td class="text-muted">{{ $c['contract_title'] ?? '' }}</td>
                                        <td>{{ $c['vendor_name'] ?? 'N/A' }}</td>
                                        <td class="db-num fw-semibold">@if ($amtText === 'Not registered')<span class="text-muted fw-normal">{{ $amtText }}</span>@else{{ $amtText }}@endif
                                            @if (($c['amount_kind'] ?? '') === 'ceiling')<div class="small text-muted fw-normal" title="{{ \App\Custom\AuthorizedLimit::DEFINITION }}">registered amount, not spend</div>@elseif ($amtNote !== '')<div class="small text-muted fw-normal">{{ $amtNote }}</div>@endif</td>
                                    </tr>
                                    @endforeach
                                </tbody>
                            </table>
                        </div>
                    </div>
                    @else
                    <div class="db-empty"><div class="db-empty-title">No linked contracts</div><div class="db-empty-text">No registered contract has been awarded from this solicitation yet.</div></div>
                    @endif
                </div>

                @include('procurement.partials.related_notices')
            </div>
        </div>

    </div>
</div>
@endsection
