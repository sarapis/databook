@extends('layout')

@section('head')
<style>
    /* Contracts worth a closer look (2026-10-19). Page-specific glue only. */
    .rp-score { font-weight: var(--db-weight-bold); font-variant-numeric: tabular-nums; }
    .rp-why { margin: 0; padding-left: 1.1em; }
    .rp-why li { line-height: 1.45; margin-bottom: 4px; }
    .rp-label { font-weight: var(--db-weight-semibold); }
    .rp-table td { vertical-align: top; }
    .rp-contract { min-width: 220px; max-width: 360px; }
    .rp-context { border-left: 3px solid var(--db-border-strong); padding-left: 8px; }
    .rp-method { max-width: 860px; }
    .rp-method p, .rp-method li { line-height: 1.6; }
</style>
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- CONTRACTS WORTH A CLOSER LOOK (owner, 2026-10-19; the Procurement Integrity project).
     PUBLIC. A rating of where more attention could go, from the City's own procurement
     records. It points to things worth reviewing and never calls or implies wrongdoing:
     test_review_priority.py bans accusatory words here. Every figure and sentence is the
     api's (/oce/review-priority); the rules are api/modules/reviewpriority.py. --}}
<div class="inner_container">
    <div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">

        <div class="db-eyebrow">Procurement</div>
        <h1>Contracts worth a closer look</h1>
        <div class="db-page-lead mb-3">
            City contracts rated by where more attention could go, from the City's own procurement records,
            recomputed every week. A high rating means a pattern worth a reviewer's time: a purchase made without
            competition that grew, purchases that may be one need, an emergency contract that ran long, a service extended year after year
            without competition. It is not a
            finding about anyone, and many rated contracts have ordinary explanations, given beside each pattern below.
            <x-db.provenance-mark tier="derived">
                <dl>
                    <dt>Source</dt><dd>PASSPort contract registrations, every amendment, as published by the City.</dd>
                    <dt>Rating</dt><dd>Calculated by Databook from those records. <a href="#method">How the rating works</a>.</dd>
                    @if ($data && !empty($data['computed_at']))<dt>Computed</dt><dd>{{ substr($data['computed_at'], 0, 10) }} (rules {{ $data['rules_version'] }})</dd>@endif
                </dl>
            </x-db.provenance-mark>
        </div>

        @if ($data === null)
            <div class="db-alert db-alert-info" role="status">
                <i class="bi bi-info-circle"></i>
                <div class="db-alert-body">The ratings are not available right now. Please try again later.</div>
            </div>
        @else
            <form method="get" class="d-flex flex-wrap gap-2 align-items-end mb-3" role="search">
                <div>
                    <label for="rpIndicator" class="form-label small mb-1">Pattern</label>
                    <select id="rpIndicator" name="indicator" class="form-select form-select-sm">
                        <option value="">Every pattern</option>
                        @foreach (($method['indicators'] ?? []) as $ind)
                            <option value="{{ $ind['key'] }}" @selected($indicator === $ind['key'])>{{ $ind['label'] }}</option>
                        @endforeach
                    </select>
                </div>
                <div>
                    <label for="rpAgency" class="form-label small mb-1">Agency</label>
                    <select id="rpAgency" name="agency_id" class="form-select form-select-sm">
                        <option value="">Every agency</option>
                        @foreach (($data['agencies'] ?? []) as $a)
                            <option value="{{ $a['agency_id'] }}" @selected($agency === (string) $a['agency_id'])>{{ $a['agency'] }} ({{ $a['n'] }})</option>
                        @endforeach
                    </select>
                </div>
                <button type="submit" class="btn btn-sm btn-primary">Show</button>
            </form>

            <p class="text-muted small">
                {{ number_format($data['total']) }} contracts shown of {{ number_format($data['considered'] ?? 0) }} considered
                (M/WBE small purchases, emergency contracts and negotiated acquisition extensions registered in PASSPort). Every other contract is rated 0.
            </p>

            <div class="table-responsive">
                <table class="db-table rp-table">
                    <thead><tr>
                        <th class="db-num">Rating</th><th>Contract</th><th>Why it is listed</th>
                    </tr></thead>
                    <tbody>
                    @foreach ($data['items'] as $it)
                        <tr>
                            <td class="db-num rp-score">{{ $it['score'] }}</td>
                            <td class="rp-contract"><a href="{{ route('procurement.contract', ['id' => $it['contract_id']]) }}">{{ $it['contract_id'] }}</a>
                                <div>{{ $it['contract_title'] }}</div>
                                <div class="small text-muted">{{ $it['agency'] }} &middot; {{ $it['vendor_name'] }} &middot; ${{ number_format((float) $it['value']) }}</div></td>
                            <td><ul class="rp-why">
                                @foreach ($it['flags'] as $f)
                                    <li><span class="rp-label">{{ $f['label'] }}.</span> {{ $f['reason'] }}</li>
                                @endforeach
                            </ul>
                            @foreach (($it['context'] ?? []) as $c)
                                <div class="rp-context small mt-2"><span class="rp-label">Context added ({{ $c['role'] }}):</span> {{ $c['body'] }}
                                    @if (!empty($c['source_url']))<a href="{{ $c['source_url'] }}" rel="nofollow noopener" target="_blank">source</a>@endif</div>
                            @endforeach
                            @if (!empty($it['mentions']))
                                <div class="small mt-2"><span class="rp-label">Discussed in:</span>
                                    @foreach ($it['mentions'] as $m)
                                        <a href="{{ $m['url'] }}" rel="noopener" target="_blank">{{ $m['kind'] === 'city_record' ? 'City Record notice' : $m['title'] }}</a> <span class="text-muted">({{ $m['kind_label'] }}, {{ \App\Custom\DateText::date($m['date']) }})</span>@if (!$loop->last); @endif
                                    @endforeach
                                </div>
                            @endif
                            <a class="small" href="{{ route('procurement.review-priority.context', ['id' => $it['contract_id']]) }}">Add context</a></td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </div>

            @php
                $rpPages = max(1, (int) ceil(($data['total'] ?? 0) / max(1, (int) ($data['per_page'] ?? 50))));
                $rpQs = array_filter(['indicator' => $indicator, 'agency_id' => $agency], fn ($v) => $v !== '');
            @endphp
            @if ($rpPages > 1)
                <nav aria-label="Pages" class="d-flex gap-2 align-items-center my-3">
                    @if ($page > 1)<a class="btn btn-sm btn-outline-secondary" href="{{ route('procurement.review-priority', $rpQs + ['page' => $page - 1]) }}">Previous</a>@endif
                    <span class="small text-muted">Page {{ $page }} of {{ $rpPages }}</span>
                    @if ($page < $rpPages)<a class="btn btn-sm btn-outline-secondary" href="{{ route('procurement.review-priority', $rpQs + ['page' => $page + 1]) }}">Next</a>@endif
                </nav>
            @endif
        @endif

        @if ($method)
            <section class="rp-method mt-5" id="method">
                <h2>How the rating works</h2>
                <p>Each pattern below that fits a contract adds points: its <strong>weight</strong> times its
                    <strong>severity</strong> (1 to 3, from the pattern's own rule), multiplied by a dollar factor so a large
                    contract ranks above a small one without crowding out the rest
                    (factor = {{ $method['dollar_factor'] }}). On the 0&ndash;100 scale, {{ $method['scale'] }}; higher totals are shown as 100.</p>
                <p>Weights come from checking samples of each pattern by hand: how often a sampled contract was worth a
                    reviewer's time once errors in the data were set aside. A pattern only counts here once it has been checked.</p>
                @foreach ($method['indicators'] as $ind)
                    <h3 class="h5 mt-4">{{ $ind['label'] }} <span class="text-muted small">(weight {{ $ind['weight'] }})</span></h3>
                    <p>{{ $ind['rule'] }}</p>
                    <p><strong>Common explanations:</strong> {{ $ind['explanations'] }}</p>
                    <p class="text-muted small"><strong>Checked by hand:</strong> {{ $ind['checked'] }}</p>
                @endforeach
                <h3 class="h5 mt-4">Adding context</h3>
                <p>Anyone signed in can add context to a listed contract: the vendor, the agency, a researcher, anyone who
                    knows why it looks the way it does. A reviewer reads every submission before it is shown, with the role
                    the person writes as and no name.</p>
                <h3 class="h5 mt-4">Reports and coverage</h3>
                <p>Where the Comptroller, the Department of Investigation, the City Record or the press has discussed a
                    listed contract, the list links it. A report is linked to a contract only if it prints the contract's
                    number, if a person matched it on facts the report gives (vendor, agency, amount, dates), or if it covers
                    a whole class of contracts this one belongs to. A vendor's name alone never links anything.</p>
                <h3 class="h5 mt-4">What the rating cannot see</h3>
                <p>The City publishes who won each contract, not who bid, so patterns that need the bids (a single bidder,
                    bids that take turns) cannot be rated. Prices, invoices and the reasons agencies record for an exception
                    are not public either. A contract rated 0 has simply not fit any pattern here.</p>
            </section>
        @endif
    </div>
</div>
@endsection
