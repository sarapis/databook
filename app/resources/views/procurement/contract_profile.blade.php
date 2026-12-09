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
                <div class="db-profile-logo"><i class="bi bi-file-text" style="font-size: 2rem; color: var(--db-gray-500);"></i></div>
                <div class="db-profile-main">
                    <div class="db-profile-kicker">
                        <span class="db-type-label">Contract</span>
                        @if($contract['status'] ?? false)
                        <span class="db-badge db-badge-neutral"><span class="db-dot"></span>{{ $contract['status'] }}</span>
                        @endif
                    </div>
                    <h1 class="db-profile-title" @if (!empty($contract['contract_id'])) data-db-item="contract:{{ $contract['contract_id'] }}" @endif>
                        {{ !empty($contract['contract_id']) ? $contract['contract_id'] : ($contract['contract_title'] ?? 'Contract') }}
                        @if(empty($contract['contract_id']))
                        <span class="db-badge db-badge-warning">No Contract ID Yet</span>
                        @endif
                    </h1>
                    @if(!empty($contract['contract_id']) && !empty($contract['contract_title']))
                    <p class="db-profile-subtitle">{{ $contract['contract_title'] }}</p>
                    @endif
                    {{-- Follow this contract (FOLLOWING-PLAN §6): registered contracts only; one in
                         approval has no contract id to follow yet. --}}
                    @if(!empty($contract['contract_id']))
                        <x-db.follow kind="contract" :target="(string) $contract['contract_id']" class="db-follow-inline"
                            :feed="route('feed.contract', ['id' => $contract['contract_id']])" />
                    @endif
                </div>
            </div>
        </div>

        {{-- Key highlights: registered award vs actual spending --}}
        @php
            $pctUsed = $contract['pct_used'] ?? null;
            // MOCS end-of-period performance ratings for this contract (27.7% of
            // contracts have at least one). Adverse ratings are surfaced in the
            // TOC badge so a Poor rating is visible without scrolling.
            $evals = $evaluations ?? [];
            $evalAdverse = count(array_filter($evals, function ($e) {
                return in_array($e['rating'] ?? '', ['Poor', 'Unsatisfactory'], true);
            }));
            $evalRatingClass = [
                'Excellent'      => 'db-badge-success',
                'Good'           => 'db-badge-success',
                'Satisfactory'   => 'db-badge-neutral',
                'Poor'           => 'db-badge-warning',
                'Unsatisfactory' => 'db-badge-danger',
            ];
            // Blade will not compile an @if glued to a word char — precompute.
            $evalAsOfLabel = ($evaluationsAsOf ?? '')
                ? 'MOCS · as of ' . \App\Custom\DateText::date($evaluationsAsOf) : 'MOCS';
        @endphp
        <div class="db-stat-grid mt-3 mb-4">
            <div class="db-stat is-accent">
                <div class="db-stat-label">Award amount @include('procurement.partials.source_badge', ['source' => 'mocs'])</div>
                {{-- null = no award on PASSPort's record for this contract: never "$0" --}}
                @if(($contract['award_amount'] ?? null) === null)
                <div class="db-stat-value text-muted">Not recorded in PASSPort</div>
                @if(($contract['value_source'] ?? null) === 'not_in_passport')
                <div class="db-stat-sub">PASSPort's file holds only this contract's later changes, and Checkbook has no record of it either. Spent to date is what the City has paid.</div>
                @endif
                @if(($contract['pending_amount'] ?? null) !== null)
                {{-- A pending amendment that moves no money (a term or scope change) is not "$0",
                     and a negative one reduces the figure (measured 2026-10-07: 305 and 35 contracts). --}}
                @php
                    $pend = (float) $contract['pending_amount'];
                    $pendText = $pend == 0
                        ? 'An amendment is awaiting registration; it changes no amount.'
                        : ($pend < 0
                            ? 'An amendment awaiting registration reduces it by $' . number_format(-$pend) . '; not counted until PASSPort registers it.'
                            : 'An amendment awaiting registration carries $' . number_format($pend) . '; not counted until PASSPort registers it.');
                @endphp
                <div class="db-stat-sub">{{ $pendText }}</div>
                @endif
                @else
                <div class="db-stat-value" title="${{ number_format($contract['award_amount']) }}">{{ \App\Custom\Money::short($contract['award_amount']) }}</div>
                @endif
            </div>
            <div class="db-stat">
                <div class="db-stat-label">Spent to date @include('procurement.partials.source_badge', ['source' => 'checkbook'])</div>
                {{-- null = the api's spend map is still loading after a restart: never "$0" --}}
                @if(($contract['spent_to_date'] ?? null) === null)
                <div class="db-stat-value">—</div>
                <div class="db-stat-sub">Payments are loading — reload in a minute</div>
                @else
                <div class="db-stat-value" title="${{ number_format($contract['spent_to_date']) }}">{{ \App\Custom\Money::short($contract['spent_to_date']) }}</div>
                <div class="db-stat-sub">{{ number_format($contract['payment_count'] ?? 0) }} payments</div>
                @endif
            </div>
            <div class="db-stat">
                <div class="db-stat-label">Utilization</div>
                <div class="db-stat-value">{{ $pctUsed !== null ? $pctUsed . '%' : '—' }}</div>
                @if($pctUsed !== null)
                <div class="db-stat-sub" style="margin-top: var(--db-space-1);">
                    <div style="height: 6px; background: var(--db-gray-200); border-radius: var(--db-radius-pill); overflow: hidden;">
                        <div style="height: 100%; width: {{ min($pctUsed, 100) }}%; background: {{ $pctUsed > 100 ? 'var(--db-warning)' : 'var(--db-primary)' }};"></div>
                    </div>
                </div>
                @endif
            </div>
            <div class="db-stat">
                <div class="db-stat-label">Contract term</div>
                <div class="db-stat-value" style="font-size: var(--db-text-md);">{{ \App\Custom\DateText::date($contract['start_date'] ?? null) ?? 'N/A' }} → {{ \App\Custom\DateText::date($contract['end_date'] ?? null) ?? 'no registered term' }}</div>
                @php $ta = $contract['term_amended'] ?? []; @endphp
                @if(!empty($ta['original_end_date']))
                <div class="db-stat-sub">
                    <span class="db-badge db-badge-warning">Amended term</span>
                    {{ $ta['direction'] === 'extended' ? 'Extended' : 'Shortened' }} by an amendment registered {{ \App\Custom\DateText::date($ta['registration_date'] ?? null) ?? 'on an unknown date' }}; originally ended {{ \App\Custom\DateText::date($ta['original_end_date']) }}.
                </div>
                @endif
                @if(!empty($ta['pending_end_date']))
                <div class="db-stat-sub">
                    <span class="db-badge db-badge-neutral">Amendment pending</span>
                    An amendment not yet registered would change the end to {{ \App\Custom\DateText::date($ta['pending_end_date']) }}.
                </div>
                @endif
                @php
                    // The payment WINDOW vs the contract TERM. Both dates were already
                    // computed by the spend join and thrown away by this template.
                    $pFirst = $contract['first_payment'] ?? null; $pLast = $contract['last_payment'] ?? null;
                @endphp
                @if($pFirst || $pLast)
                <div class="db-stat-sub">paid {{ substr($pFirst ?? '', 0, 10) ?: '?' }} → {{ substr($pLast ?? '', 0, 10) ?: '?' }}</div>
                @endif
            </div>
            @php
                // Award growth: `current_amount` is the registered-to-date value and can
                // exceed the original award (modifications/renewals). It was fetched on
                // every request and never shown.
                // NOTE: show it whenever it differs from the award — INCLUDING when
                // award_amount is 0, which happens in the real data (e.g. ctr 5604825:
                // award $0, current $113k, $651k actually paid). Gating on award > 0
                // would hide the only value the record actually has. The % comparison
                // is what needs a non-zero award, not the tile.
                $awardAmt = (float) ($contract['award_amount'] ?? 0);
                $currAmt  = (float) ($contract['current_amount'] ?? 0);
                $showCurr = $currAmt > 0 && abs($currAmt - $awardAmt) > 0.5;
                // PASSPort's file has no base row for this contract: the figure is
                // Checkbook's registered value (data_scheduler._checkbook_value_without_base_row).
                $currFromCheckbook = ($contract['value_source'] ?? null) === 'checkbook';
            @endphp
            @if($showCurr)
            <div class="db-stat">
                <div class="db-stat-label">Current value @include('procurement.partials.source_badge', ['source' => $currFromCheckbook ? 'checkbook' : 'mocs'])</div>
                <div class="db-stat-value" title="${{ number_format($currAmt) }}">{{ \App\Custom\Money::short($currAmt) }}</div>
                @if($currFromCheckbook)
                <div class="db-stat-sub">Checkbook's registered value: PASSPort's file holds only this contract's later changes</div>
                @elseif($awardAmt > 0)
                <div class="db-stat-sub">{{ $currAmt > $awardAmt ? '+' : '' }}{{ number_format(($currAmt - $awardAmt) / $awardAmt * 100, 1) }}% vs original award</div>
                @else
                <div class="db-stat-sub">registered value (no original award on record)</div>
                @endif
            </div>
            @endif
        </div>

        <div class="row">
            {{-- Contents sidebar --}}
            @php
                $toc = [['details', 'Details']];
                if (!empty($spendTimeline['labels']) || count($spendVendors ?? [])) $toc[] = ['spending', 'Spending'];
                if (count($evaluations ?? [])) $toc[] = ['id' => 'section-ratings', 'label' => 'Performance Rating', 'badge' => count($evaluations), 'tone' => $evalAdverse ? 'danger' : 'neutral'];
                if ($community) $toc[] = ['community-review', 'Community review'];
                if ($vendor) $toc[] = ['vendor', 'Vendor'];
                if ($solicitation) $toc[] = ['solicitation', 'Solicitation'];
                // Review priority (2026-10-19): rated, or discussed in a report, or both. City Record
                // notices are listed in their own section below, so they are not repeated here.
                $reviewMentions = array_values(array_filter($review['mentions'] ?? [], fn ($m) => ($m['kind'] ?? '') !== 'city_record'));
                $reviewShown = $review && (($review['score'] ?? 0) > 0 || $reviewMentions || !empty($review['context']));
                if ($reviewShown) $toc[] = ['id' => 'review', 'label' => ($review['score'] ?? 0) > 0 ? 'Worth a closer look' : 'Reports'];
                $toc[] = ['section-transactions', 'Transactions'];
                if (count($relatedNotices ?? []) > 0) $toc[] = ['id' => 'notices', 'label' => 'City Record Notices', 'badge' => count($relatedNotices)];
            @endphp
            <div class="col-md-3 db-share-col">
                <x-db.toc :items="$toc" />
                {{-- Anyone may share more about this contract; admins read it (owner, 2026-10-21). --}}
                @include('procurement.partials.share-info', ['shareRef' => $shareRef])
            </div>

            {{-- Main content --}}
            <div class="col-md-9 db-share-main">
                @if ($reviewShown)
                    {{-- REVIEW PRIORITY (owner, 2026-10-19): points to what is worth reviewing and never
                         calls or implies wrongdoing (test_review_priority.py scans this partial). --}}
                    @include('procurement.partials.review-panel', ['review' => $review, 'reviewMentions' => $reviewMentions])
                @endif
                <div id="details" class="db-anchor mb-5">
                    <h4 class="mb-3">Contract Details</h4>
                    <div class="db-card"><div class="db-card-body">
                        <dl class="db-meta-list">
                            <dt>Agency</dt>
                            @php
                                // The linked solicitation carries wegov-org-id, so the agency
                                // can point at its canonical org profile instead of being
                                // dead text. Falls back to plain text when unmatched.
                                $agencyOrgId = $solicitation['wegov-org-id'] ?? null;
                                $agencyName  = $contract['agency'] ?? 'N/A';
                            @endphp
                            <dd>
                                @if($agencyOrgId)
                                <a href="{{ route('orgProfile', ['id' => $agencyOrgId, 'orgslug' => \Illuminate\Support\Str::slug($agencyName, '-')]) }}">{{ $agencyName }}</a>
                                @else
                                {{ $agencyName }}
                                @endif
                            </dd>

                            <dt>Vendor</dt>
                            <dd>
                                @if($vendor)
                                <a href="{{ route('procurement.vendor', ['id' => $vendor['PASSPort Supplier-ID']]) }}">{{ $contract['vendor_name'] ?? 'N/A' }}</a>
                                @else
                                {{ $contract['vendor_name'] ?? 'N/A' }}
                                @endif
                            </dd>

                            <dt>Award Amount</dt>
                            <dd class="fw-semibold">{{ ($contract['award_amount'] ?? null) === null ? 'Not recorded in PASSPort' : '$' . number_format($contract['award_amount']) }}</dd>

                            <dt>Status</dt>
                            <dd>{{ $contract['status'] ?? 'N/A' }}</dd>

                            <dt>EPIN</dt>
                            <dd class="is-mono">
                                @if($solicitation && trim((string) ($contract['epin'] ?? '')) !== '')
                                <a href="{{ route('procurement.solicitation', ['epin' => $contract['epin']]) }}">{{ $contract['epin'] ?? 'N/A' }}</a>
                                @else
                                {{ $contract['epin'] ?? 'N/A' }}
                                @endif
                            </dd>

                            <dt>Industry</dt>
                            <dd>{{ $contract['industry'] ?? 'N/A' }}</dd>

                            @if(!empty($contract['expense_category']))
                            <dt>Expense Category @include('procurement.partials.source_badge', ['source' => 'checkbook'])</dt>
                            <dd>{{ $contract['expense_category'] }}</dd>
                            @endif

                            <dt>Award Method</dt>
                            <dd>{{ ($contract['award_method'] ?? '') ?: ($contract['procurement_method'] ?? 'N/A') }}</dd>

                            @if(!empty($contract['purpose']))
                            <dt>Purpose / Scope @include('procurement.partials.source_badge', ['source' => 'checkbook'])</dt>
                            <dd>{{ $contract['purpose'] }}</dd>
                            @endif
                        </dl>
                    </div></div>
                </div>

                @if(!empty($spendTimeline['labels']) || count($spendVendors ?? []))
                <div id="spending" class="db-anchor mb-5">
                    <h4 class="mb-3">Spending</h4>
                    @if(!empty($spendTimeline['labels']))
                    <div class="db-chart-card mb-3">
                        <div class="db-chart-head"><span class="db-chart-title">Payments over time</span></div>
                        <div class="db-chart-body" style="height: 240px;"><canvas id="ctrSpendChart" aria-label="Payments over time"></canvas></div>
                    </div>
                    @endif
                    @if(count($spendVendors ?? []))
                    @php
                        // A sub-vendor row is money the prime reports paying on, out of its own
                        // City payments: shown, never part of paid (api modules/spendgrain).
                        $spendHasSubs = collect($spendVendors)->contains(fn ($v) => ($v['is_sub_vendor'] ?? false) || (($v['sub_vendor'] ?? '') === 'Yes'));
                    @endphp
                    <div class="db-table-wrap">
                        <table class="db-table">
                            <thead><tr><th>Payee</th><th>Role</th><th style="text-align: right;">Paid</th><th style="text-align: right;">Payments</th></tr></thead>
                            <tbody>
                                @foreach($spendVendors as $v)
                                @php $isSub = ($v['is_sub_vendor'] ?? false) || (($v['sub_vendor'] ?? '') === 'Yes'); @endphp
                                <tr>
                                    <td style="font-weight: var(--db-weight-semibold);">{{ $v['payee'] ?? '—' }}</td>
                                    <td>
                                        @if($isSub)<span class="db-badge db-badge-info">Sub-vendor</span>@else<span class="db-badge db-badge-neutral">Prime</span>@endif
                                        @if($isSub && !empty($v['prime_vendor']) && $v['prime_vendor'] !== 'N/A')<span style="color: var(--db-text-muted); font-size: var(--db-text-2xs);">reported by {{ $v['prime_vendor'] }}</span>@endif
                                    </td>
                                    <td style="text-align: right; {{ $isSub ? 'color: var(--db-text-muted);' : 'color: var(--db-primary); font-weight: var(--db-weight-semibold);' }} font-variant-numeric: tabular-nums;">${{ number_format((float) ($v['spent'] ?? 0)) }}</td>
                                    <td style="text-align: right; color: var(--db-text-muted); font-variant-numeric: tabular-nums;">{{ number_format($v['payments'] ?? 0) }}</td>
                                </tr>
                                @endforeach
                            </tbody>
                        </table>
                    </div>
                    @if($spendHasSubs)
                    <p class="mt-2 mb-0" style="color: var(--db-text-muted); font-size: var(--db-text-sm);">Sub-vendor rows are reported paid to sub-vendors by the prime, included in the prime's payments above. They are not added to what the City paid.</p>
                    @endif
                    @endif
                </div>
                @endif

                {{-- MOCS performance rating for THIS contract — the contracting
                     agency's own assessment at the close of an evaluation period.
                     A contract can have several (one per period). --}}
                @if(count($evals))
                <div id="section-ratings" class="db-anchor mb-5">
                    <div class="d-flex align-items-center flex-wrap mb-3" style="gap: var(--db-space-15);">
                        <h4 class="mb-0">Performance Rating</h4>
                        <span class="db-badge db-badge-neutral">{{ $evalAsOfLabel }}</span>
                        @if($evalAdverse)
                        <span class="db-badge db-badge-danger">{{ $evalAdverse }} adverse</span>
                        @endif
                    </div>
                    <div class="db-table-wrap">
                        <div class="table-responsive">
                            <table class="db-table">
                                <thead><tr><th>Evaluated</th><th>Agency</th><th>Period</th><th>Rating</th></tr></thead>
                                <tbody>
                                    @foreach($evals as $e)
                                    @php
                                        $ps = $e['period_start'] ?: '';
                                        $pe = $e['period_end'] ?: '';
                                        $period = trim($ps . (($ps && $pe) ? ' – ' : '') . $pe);
                                    @endphp
                                    <tr>
                                        <td class="text-muted">{{ $e['date'] ?: '—' }}</td>
                                        <td>{{ $e['agency'] ?: '—' }}</td>
                                        <td class="text-muted" style="font-size: var(--db-text-sm);">{{ $period ?: '—' }}</td>
                                        <td><span class="db-badge {{ $evalRatingClass[$e['rating']] ?? 'db-badge-neutral' }}">{{ $e['rating'] ?: '—' }}</span></td>
                                    </tr>
                                    @endforeach
                                </tbody>
                            </table>
                        </div>
                    </div>
                    <p class="text-muted mt-2" style="font-size: var(--db-text-sm);">Assigned by the contracting agency and published by the Mayor's Office of Contract Services.</p>
                </div>
                @endif

                @if($community)
                    @include('procurement.partials.community-review', ['community' => $community, 'contractId' => $contract['contract_id']])
                @endif

                @if($vendor)
                <div id="vendor" class="db-anchor mb-5">
                    <div class="d-flex justify-content-between align-items-center mb-3">
                        <h4 class="mb-0">Vendor Profile</h4>
                        <a href="{{ route('procurement.vendor', ['id' => $vendor['PASSPort Supplier-ID']]) }}" class="db-btn db-btn-outline db-btn-sm">View Full Profile</a>
                    </div>
                    <div class="db-card"><div class="db-card-body">
                        <h5 class="mb-3">{{ $vendor['Vendor Name'] ?? 'Unknown Vendor' }}</h5>
                        <dl class="db-meta-list">
                            <dt>PASSPort ID</dt>
                            <dd class="is-mono">{{ $vendor['PASSPort Supplier-ID'] ?? 'N/A' }}</dd>
                            <dt>Category</dt>
                            <dd>{{ $vendor['Business Category'] ?? 'N/A' }}</dd>
                            <dt>Certifications</dt>
                            <dd>{{ $vendor['Certification Type'] ?? 'None Listed' }}</dd>
                        </dl>
                    </div></div>
                </div>
                @endif

                @if($solicitation)
                <div id="solicitation" class="db-anchor mb-5">
                    <div class="d-flex justify-content-between align-items-center mb-3">
                        <h4 class="mb-0">Linked Solicitation</h4>
                        @if(trim((string) ($solicitation['EPIN'] ?? '')) !== '')<a href="{{ route('procurement.solicitation', ['epin' => $solicitation['EPIN']]) }}" class="db-btn db-btn-outline db-btn-sm">View Solicitation</a>@endif
                    </div>
                    <div class="db-card"><div class="db-card-body">
                        <div class="d-flex justify-content-between align-items-start" style="gap: var(--db-space-2);">
                            <h5 class="mb-3 text-truncate">{{ $solicitation['Procurement Name'] ?? 'Untitled' }}</h5>
                            <span class="db-badge db-badge-neutral">{{ $solicitation['RFx Status'] ?? '' }}</span>
                        </div>
                        <dl class="db-meta-list">
                            <dt>EPIN</dt>
                            <dd class="is-mono">{{ $solicitation['EPIN'] ?? 'N/A' }}</dd>
                            <dt>Method</dt>
                            <dd>{{ $solicitation['Procurement Method'] ?? 'N/A' }}</dd>
                            <dt>Due Date</dt>
                            <dd>{{ $solicitation['Due Date'] ?? 'N/A' }}</dd>
                        </dl>
                    </div></div>
                </div>
                @endif

                @include('procurement.partials.transactions_table', [
                    'txFilterParam' => 'vendor',
                    'txFilterValue' => $contract['vendor_name'] ?? ($vendor['Vendor Name'] ?? ''),
                    // Filtered by vendor, not by this contract — label it honestly.
                    // This contract's own payments are the timeline + payee table above.
                    'txHeading' => 'Recent payments to this vendor',
                    'txNote' => 'All Checkbook payments to ' . ($contract['vendor_name'] ?? 'this vendor')
                        . ' citywide — not limited to this contract. This contract\'s own payments are charted above.',
                ])

                @include('procurement.partials.related_notices')

                {{-- The curated program this contract is part of. Sits ABOVE
                     Related Contracts deliberately: this is a reviewed
                     judgement, and the block below is a prompt to look. --}}
                @php
                    $pg = $program ?? null;
                    $pgMembers = $pg['members'] ?? [];
                    // Precomputed: a Blade directive glued to a word character
                    // is not compiled, and php -l cannot see that.
                    $pgMoney = \App\Custom\Money::short(...);
                @endphp
                @if($pg && count($pgMembers))
                <div id="program" class="db-anchor mb-5">
                    <div class="d-flex align-items-center mb-3" style="gap: var(--db-space-15);">
                        <h4 class="mb-0">Part of the {{ $pg['name'] }} program</h4>
                        <span class="db-badge db-badge-neutral">{{ $pg['contracts'] }}</span>
                    </div>
                    <p class="text-muted small mb-2">
                        <strong>{{ $pg['contracts'] }} contracts, {{ $pg['vendors'] }} vendors,
                        {{ $pg['agencies'] }} {{ $pg['agencies'] == 1 ? 'agency' : 'agencies' }},
                        {{ $pgMoney($pg['value']) }} committed.</strong>
                        @if(($pg['ceiling'] ?? 0) > 0)
                            A further {{ $pgMoney($pg['ceiling']) }} is master-agreement
                            <em>registered amount</em> that agencies may buy against, which is
                            not spend and is not added to the figure above.
                        @endif
                        Membership is reviewed by hand, contract by contract, and is
                        not inferred from a shared end date or a matching title.
                    </p>
                    @if(!empty($pg['note']))
                    <p class="text-muted small mb-2">{{ $pg['note'] }}</p>
                    @endif
                    <div class="db-table-wrap"><div class="table-responsive">
                    <table class="db-table">
                        <thead><tr><th>Contract</th><th>Vendor</th><th>Title</th><th class="text-end">Value</th><th>Ends</th></tr></thead>
                        <tbody>
                        @foreach($pgMembers as $m)
                            <tr>
                                <td>
                                    @if($m['contract_id'] === ($contract['contract_id'] ?? null))
                                        <strong>{{ $m['contract_id'] }}</strong>
                                    @else
                                        <a href="/procurement/contract/{{ $m['ctr_id'] }}">{{ $m['contract_id'] }}</a>
                                    @endif
                                </td>
                                <td>{{ \Illuminate\Support\Str::limit($m['vendor'] ?? '', 28) }}</td>
                                <td>{{ \Illuminate\Support\Str::limit($m['title'] ?? '', 48) }}</td>
                                <td class="text-end">
                                    {{ $pgMoney($m['value'] ?? 0) }}@if(!empty($m['is_master']))<span class="text-muted small"> registered amount</span>@endif
                                </td>
                                <td>{{ \App\Custom\DateText::date($m['end_date'] ?? null) ?? '' }}</td>
                            </tr>
                        @endforeach
                        </tbody>
                    </table>
                    </div></div>
                </div>
                @endif

                {{-- Other contracts worth seeing from here. Two kinds, kept apart. --}}
                @php
                    $rcSame = $relatedContracts['same_vendor'] ?? [];
                    $rcCoterm = $relatedContracts['co_terminating'] ?? [];
                    $rcCap = $relatedContracts['coterm_max_group'] ?? 10;
                    // Precomputed: a Blade directive glued to a word character is
                    // not compiled, and these are echoed escaped.
                    $rcMoney = \App\Custom\Money::short(...);
                @endphp
                @if(count($rcSame) || count($rcCoterm))
                <div id="related-contracts" class="db-anchor mb-5">
                    <div class="d-flex align-items-center mb-3" style="gap: var(--db-space-15);">
                        <h4 class="mb-0">Related Contracts</h4>
                        <span class="db-badge db-badge-neutral">{{ count($rcSame) + count($rcCoterm) }}</span>
                    </div>

                    @if(count($rcSame))
                    <h5 class="mb-1">Same vendor, same agency</h5>
                    <p class="text-muted small mb-2">Other contracts this vendor holds
                        at this agency. Showing up to 25.</p>
                    <div class="db-table-wrap"><div class="table-responsive">
                    <table class="db-table">
                        <thead><tr><th>Contract</th><th>Title</th><th class="text-end">Value</th><th>Ends</th></tr></thead>
                        <tbody>
                        @foreach($rcSame as $r)
                            <tr>
                                <td><a href="/procurement/contract/{{ $r['ctr_id'] }}">{{ $r['contract_id'] ?: $r['ctr_id'] }}</a></td>
                                <td>{{ \Illuminate\Support\Str::limit($r['contract_title'] ?? '', 60) }}</td>
                                <td class="text-end">{{ $rcMoney($r['current_amount'] ?? $r['award_amount'] ?? 0) }}</td>
                                <td>{{ \App\Custom\DateText::date($r['end_date'] ?? null) ?? '' }}</td>
                            </tr>
                        @endforeach
                        </tbody>
                    </table>
                    </div></div>
                    @endif

                    @if(count($rcCoterm))
                    <h5 class="mb-1 mt-4">Ending the same day, same agency</h5>
                    <p class="text-muted small mb-2">
                            <strong>Ends the same day, at the same agency.</strong>
                            Contracts that expire together are often one program — but
                            <strong>a shared end date is not evidence that they are</strong>.
                            Treat this as a prompt to look, not as a finding.
                            Shown only for groups of {{ $rcCap }} or fewer, and never for
                            30 June, the City fiscal-year boundary where hundreds of
                        unrelated contracts expire together.
                    </p>
                    <div class="db-table-wrap"><div class="table-responsive">
                    <table class="db-table">
                        <thead><tr><th>Contract</th><th>Vendor</th><th>Title</th><th class="text-end">Value</th></tr></thead>
                        <tbody>
                        @foreach($rcCoterm as $r)
                            <tr>
                                <td><a href="/procurement/contract/{{ $r['ctr_id'] }}">{{ $r['contract_id'] ?: $r['ctr_id'] }}</a></td>
                                <td>{{ \Illuminate\Support\Str::limit($r['vendor_name'] ?? '', 28) }}</td>
                                <td>{{ \Illuminate\Support\Str::limit($r['contract_title'] ?? '', 48) }}</td>
                                <td class="text-end">{{ $rcMoney($r['current_amount'] ?? $r['award_amount'] ?? 0) }}</td>
                            </tr>
                        @endforeach
                        </tbody>
                    </table>
                    </div></div>
                    @endif
                </div>
                @endif

                <x-db.source-files :sources="$sources ?? []" />

            </div>
        </div>

    </div>
</div>

@if(!empty($spendTimeline['labels']))
@include('sub.chartjs')
<script>
DBChart.apply(Chart);
$(document).ready(function () {
    var tl = @json($spendTimeline);
    var el = document.getElementById('ctrSpendChart');
    if (el && tl.labels && tl.labels.length) {
        new Chart(el.getContext('2d'), {
            type: 'line',
            data: { labels: tl.labels, datasets: [{ data: tl.values, borderColor: DBChart.accent, backgroundColor: DBChart.accentFill, fill: true, tension: 0.3, pointRadius: 0, pointHoverRadius: 4, borderWidth: 2 }] },
            options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } },
                scales: { y: { beginAtZero: true, grid: { color: DBChart.grid }, ticks: { callback: DBChart.money } }, x: { grid: { display: false } } } }
        });
    }
});
</script>
@endif
@endsection
