@extends('layout')

@section('head')
	<meta name="description" content="{{ $snippet }}" />
	@include('procurement.partials.ds-styles')
	<style>
		.ds-rough { border: 1px dashed var(--db-border); border-radius: var(--db-radius, 6px);
		            padding: var(--db-space-3); color: var(--db-text-muted); }
		.ds-kv { display: flex; flex-wrap: wrap; gap: var(--db-space-1); }
		#ds-estate-hosts td, #ds-estate-comps td { vertical-align: top; }
		#ds-estate-hosts .ds-host { font-family: var(--db-font-mono, monospace); font-size: var(--db-text-sm); }
		.ds-table-wrap { overflow-x: auto; }
		/* In-page nav, sticky under the site chrome: the house offset (.db-toc). */
		.ds-jump { position: sticky; top: calc(var(--db-header-h) + var(--db-submenu-h)); z-index: 5; display: flex; flex-wrap: wrap; gap: var(--db-space-3);
		           margin: var(--db-space-3) 0 0; padding: var(--db-space-2) 0; background: var(--db-bg);
		           border-bottom: 1px solid var(--db-border); font-size: var(--db-text-sm); }
		.ds-jump a { color: var(--db-text-muted); text-decoration: none; font-weight: 600; }
		.ds-jump a:hover { color: var(--db-link, inherit); text-decoration: underline; }
		a.ds-stat-link { color: inherit; text-decoration: none; }
		a.ds-stat-link:hover { border-color: var(--db-border-strong, var(--db-border)); }
		/* The html element's scroll-padding clears the chrome; this clears the nav. */
		[id^="s-"], #web-estate { scroll-margin-top: 3rem; }
		/* A subsection inside a band: indented under a rule, so it reads as part of it. */
		.ds-sub { margin: var(--db-space-4) 0 var(--db-space-2); padding: var(--db-space-2) 0 var(--db-space-2) var(--db-space-3);
		          border-left: 3px solid var(--db-border); }
	</style>
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
	@include('sub.orgheader', ['active' => $section])

{{--
    Digital Services agency overview: one organisation's slice of every Digital
    Services page. Decided with the owner (2026-09-24): a summary band, then the
    section pages' OWN bands sliced to this org (Contracts with the Renewal Review
    Queue as a subsection, Products & data, Agreements, Vendors), each followed by
    a table of every item it covers, then the Web estate. Every figure comes from
    the section's endpoint asked with `org=` (ProcurementController::agencyBands);
    nothing here computes one. The security analysis is NOT published here.
--}}
@php
	$sum = $estate['summary'] ?? [];
	$kinds = $sum['by_kind'] ?? [];
	$pages = $sum['by_page_kind'] ?? [];
	$a11y = $sum['a11y'] ?? [];
	$scan = $estate['scan'] ?? [];
	$pageKindLabel = \App\Custom\WebEstateLabels::PAGE_KIND;
	$kindLabel = \App\Custom\WebEstateLabels::HOST_KIND;
	$first = $spellings[0] ?? null;
	// ⚠ Term dates are MM/DD/YYYY TEXT: sorted as text they sort by month.
	$dOrder = fn ($d) => \App\Custom\DateText::order($d);
	$cHref = function ($r) {
		$k = $r['ctr_id'] ?? $r['contract_id'] ?? null;
		return $k ? route('procurement.contract', ['id' => $k]) : null;
	};
	$vHref = function ($r) {
		return !empty($r['vendor_id']) ? route('procurement.vendor', ['id' => $r['vendor_id']]) : null;
	};
	$fmtM = \App\Custom\Money::short(...);
@endphp

<div class="inner_container">
	<div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">

		<h2 class="mb-1">Digital</h2>
		@if ($estateOnly)
		{{-- ⚠ An ESTATE-ONLY tab (owner, 2026-10-01): this org has web-estate hosts
		     but no technology contracts in the section's scope, so it gets the Web
		     estate band alone and none of the bands' payloads are fetched. --}}
		<p class="db-page-lead">
			The public websites and web applications attributed to this organization. It has no
			technology contracts in the Digital Services analysis.
		</p>
		@else
		<p class="db-page-lead">
			What this agency buys in technology, what it runs, and what is up for renewal: its
			slice of every Digital Services page, in one place.
		</p>
		@include('sub.analysis-tag')

		{{-- Sticky section nav: the page is five sections long. --}}
		<nav class="ds-jump" aria-label="On this page">
			<a href="#s-contracts">Contracts</a><a href="#s-products">Products &amp; data</a><a href="#s-agreements">Agreements</a><a href="#s-vendors">Vendors</a><a href="#web-estate">Web estate</a>@if (!empty($estate['components']))<a href="#s-software">Software and services</a>@endif
		</nav>

		@php
			// The queue's size (any kind), and the sentence's count + money from ONE set (audit H7).
			$qCount = (int) ($expiring['summary']['count'] ?? 0);
			$qSplit = \App\Custom\CommittedCount::split($expiring['summary'] ?? []);
			$qMastersPhrase = ($qSplit && $qSplit['masters'] > 0)
				? ', as do ' . number_format($qSplit['masters']) . ' master ' . ($qSplit['masters'] === 1 ? 'agreement' : 'agreements')
				: '';
		@endphp
		{{-- ── Summary band ─────────────────────────────────────────────── --}}
		<section class="ds-band">
			<div class="db-stat-grid">
				<a class="db-stat ds-stat-link" href="#s-contracts">
					{{-- ⚠ Committed money: `active_total` summed master CEILINGS in (#294),
					     and the Agencies index row mirrors this tile, so both read the
					     committed key. Its counts are the SAME set, ordinary contracts
					     (audit H7, 2026-10-20): the masters' figure is not in the money. --}}
					<div class="db-stat-label">Active tech contracts, committed</div>
					<div class="db-stat-value">{{ $fmtM($stats['committed_active_total'] ?? 0) }}</div>
					<div class="db-stat-sub">{{ number_format($stats['committed_active_count'] ?? 0) }} of {{ number_format($stats['committed_count'] ?? 0) }} contracts</div>
				</a>
				<a class="db-stat ds-stat-link" href="#s-queue">
					<div class="db-stat-label">Expiring before 2030</div>
					{{-- The value is the queue's size, every kind (#261); the money beside it
					     names the set it covers (audit H7). --}}
					<div class="db-stat-value">{{ number_format($qCount) }}</div>
					<div class="db-stat-sub">@if($qSplit){{ $fmtM($qSplit['committed']) }} committed on {{ number_format($qSplit['count']) }} of them @endif in the Renewal Review Queue</div>
				</a>
				<a class="db-stat ds-stat-link" href="#s-products">
					<div class="db-stat-label">Publishers</div>
					<div class="db-stat-value">{{ number_format($familyCount ?? 0) }}</div>
					<div class="db-stat-sub">bought by this agency</div>
				</a>
				<a class="db-stat ds-stat-link" href="#s-vendors">
					<div class="db-stat-label">Vendors</div>
					<div class="db-stat-value">{{ number_format($vendTotal ?? 0) }}</div>
					<div class="db-stat-sub">hold its technology contracts</div>
				</a>
				<a class="db-stat ds-stat-link" href="#web-estate">
					<div class="db-stat-label">Web hosts</div>
					<div class="db-stat-value">{{ number_format($sum['hosts'] ?? 0) }}</div>
					<div class="db-stat-sub">{{ number_format($sum['rendered'] ?? 0) }} rendered a page publicly</div>
				</a>
				<a class="db-stat ds-stat-link" href="#web-estate">
					<div class="db-stat-label">Software seen running</div>
					<div class="db-stat-value">{{ number_format($sum['components'] ?? 0) }}</div>
					<div class="db-stat-sub">distinct components on its hosts</div>
				</a>
			</div>
		</section>

		{{-- ── The section pages' own bands, sliced to this agency ─────────
		     ⚠ Each partial is the band its page leads with, built by the same
		     public builder over the same endpoint asked with `org=`. Legend and
		     slice links inside the partials still open the CITYWIDE pages. --}}
		<section class="ds-band" id="s-contracts">
			<div class="ds-band-head">
				<div>
					<h3 class="ds-band-title">Contracts</h3>
					<p class="ds-band-lead">
						{{-- ⚠⚠ COMMITTED, never `total` (which adds master ceilings in —
						     #294). The ceiling is its own clause, and the clause is removed
						     entirely when there is none. --}}
						{{-- ⚠ Each count is the set its money covers (audit H7): ordinary
						     contracts beside committed money, masters beside their own figure. --}}
						{{ number_format($stats['committed_count'] ?? 0) }} technology contracts with {{ $fmtM($stats['committed_total'] ?? 0) }} committed,
						{{ number_format($stats['committed_active_count'] ?? 0) }} of them active ({{ $fmtM($stats['committed_active_total'] ?? 0) }} committed).
						@if(($stats['ceiling_total'] ?? 0) > 0)
							A further {{ number_format($stats['master_count'] ?? 0) }} master agreements carry
							{{ $fmtM($stats['ceiling_total']) }} in registered amounts &mdash; not money agreed to be paid, so not added.
						@endif
					</p>
					@if(($stats['ceiling_total'] ?? 0) > 0)
					@include('sub.registered-amount-note')
					@endif
				</div>
				@if ($first)
					<a class="db-btn db-btn-primary ds-band-cta" href="{{ route('research.digital-reform.contracts', ['contract_agency' => $first]) }}">This agency&rsquo;s contracts <i class="bi bi-arrow-right"></i></a>
				@endif
			</div>
			@include('procurement.partials.contracts-book', ['agencySlice' => true, 'agencyFirst' => $first])

			{{-- The Renewal Review Queue is a SUBSECTION of Contracts: the same
			     contracts, the ones that end before 2030. --}}
			<div class="ds-sub" id="s-queue">
				<div class="ds-band-head mb-0">
					<div>
						<h4 class="db-section-title mb-1">Renewal Review Queue</h4>
						<p class="ds-band-lead">
							@if ($qSplit)
								<strong>{{ number_format($qSplit['count']) }}</strong> of these contracts ({{ $fmtM($qSplit['committed']) }} committed) expire before 2030{{ $qMastersPhrase }}; &ldquo;Expiring before 2030, by year&rdquo; at the top of this section shows when.
							@else
								None of this agency&rsquo;s contracts is in the queue.
							@endif
						</p>
					</div>
					{{-- The queue is in the Workspace: offered only to someone signed in. --}}
					@if ($first && $qCount > 0 && \App\Custom\RenewalQueue::available())
						<a class="db-btn db-btn-secondary ds-band-cta" href="{{ \App\Custom\RenewalQueue::href(['expiring_agency' => $first]) }}">Open its queue <i class="bi bi-arrow-right"></i></a>
					@endif
				</div>
			</div>

			<h4 class="db-section-title mt-4">Every contract ({{ number_format(count($allContracts)) }})</h4>
			<div class="ds-table-wrap">
				<table class="db-table db-dt" id="ds-t-contracts" data-db-page="5">
					<thead><tr><th>Contract</th><th>Vendor</th><th>Kind</th><th>Method</th><th>Start</th><th>End</th><th class="db-num">Amount</th></tr></thead>
					<tbody>
					@foreach ($allContracts as $r)
						<tr>
							<td>@if ($h = $cHref($r))<a href="{{ $h }}">{{ $r['contract_title'] ?: $r['contract_id'] }}</a>@else{{ $r['contract_title'] ?: $r['contract_id'] }}@endif
								<div class="db-text-muted" style="font-size: var(--db-text-xs);">{{ $r['contract_id'] }}@if (!empty($r['is_license'])) &middot; licence @endif</div></td>
							<td>@if ($h = $vHref($r))<a href="{{ $h }}">{{ $r['vendor_name'] }}</a>@else{{ $r['vendor_name'] }}@endif</td>
							<td>{{ $r['segment'] ?? '' }}</td>
							<td>{{ $r['procurement_method'] ?? '' }}</td>
							<td data-order="{{ $dOrder($r['start_date'] ?? '') }}">{{ \App\Custom\DateText::date($r['start_date'] ?? null) ?? '' }}</td>
							<td data-order="{{ $dOrder($r['end_date'] ?? '') }}">{{ \App\Custom\DateText::date($r['end_date'] ?? null) ?? '' }}</td>
							@php [$amtText, $amtNote, $amtSort] = \App\Custom\ContractAmount::cell($r, $fmtM); @endphp
							<td class="db-num" data-order="{{ $amtSort }}">@if ($amtText === 'Not registered')<span class="db-text-muted">{{ $amtText }}</span>@else{{ $amtText }}@endif @if ($amtNote !== '')<div class="db-text-muted" style="font-size: var(--db-text-xs);">{{ $amtNote }}</div>@endif</td>
						</tr>
					@endforeach
					</tbody>
				</table>
			</div>
		</section>

		<section class="ds-band" id="s-products">
			<div class="ds-band-head">
				<div>
					<h3 class="ds-band-title">Products &amp; data</h3>
					<p class="ds-band-lead">The software, subscriptions and data under this agency&rsquo;s contracts, grouped by publisher, the company that makes each product.
					Data bought and tools for data overlap, so they are never added.</p>
				</div>
				<div class="d-flex gap-2 flex-wrap">
					<a class="db-btn db-btn-secondary ds-band-cta" href="{{ route('research.digital-reform.products') }}">All products <i class="bi bi-arrow-right"></i></a>
					<a class="db-btn db-btn-secondary ds-band-cta" href="{{ route('research.digital-reform.data') }}">The data lens <i class="bi bi-arrow-right"></i></a>
				</div>
			</div>
			{{-- ⚠ Both books render BARE into one row: Products' function / kind /
			     route pies and the Data band's kind pie, a quarter each. --}}
			<div class="row g-4">
				@include('procurement.partials.products-book', ['prodMiddle' => 'kind', 'bookBare' => true, 'bookCol' => 'col-xl-3 col-md-6', 'bookOrg' => $id])
				@include('procurement.partials.data-book', ['agencySlice' => true, 'bookBare' => true, 'bookCol' => 'col-xl-3 col-md-6'])
			</div>

			<h4 class="db-section-title mt-4">Every publisher ({{ number_format(count($allFamilies)) }})</h4>
			<div class="ds-table-wrap">
				<table class="db-table db-dt" id="ds-t-families" data-db-page="5">
					<thead><tr><th>Publisher</th><th>Function</th><th class="db-num">Products</th><th class="db-num">Contracts</th><th class="db-num" title="{{ \App\Custom\AuthorizedLimit::PAID_COLUMN_NOTE }}">Paid</th><th class="db-num" title="{{ \App\Custom\AuthorizedLimit::DEFINITION }}">Committed</th><th class="db-num">Expiring before 2030</th></tr></thead>
					<tbody>
					@foreach ($allFamilies as $f)
						<tr>
							<td>@if (!empty($f['slug']))<a @if ($famHref = \App\Custom\FamilyLink::href($f['slug'])) href="{{ $famHref }}" @endif>{{ $f['key'] }}</a>@else{{ $f['key'] }}@endif</td>
							<td>{{ $f['capability_label'] ?? '' }}</td>
							<td class="db-num">{{ number_format((int) ($f['product_count'] ?? 0)) }}</td>
							<td class="db-num">{{ number_format((int) ($f['contracts'] ?? 0)) }}</td>
							@php $fPaid = \App\Custom\AuthorizedLimit::paidCell($fmtM, $f); $fLim = \App\Custom\AuthorizedLimit::limitText($fmtM, $f['authorized_limit'] ?? 0, $f['masters'] ?? 0); @endphp
							<td class="db-num{{ $fPaid['state'] === 'loading' ? ' text-muted small' : '' }}" data-order="{{ $fPaid['order'] }}"@if(!$fPaid['flag']) title="{{ $fPaid['title'] }}"@endif>{{ $fPaid['text'] }}{!! \App\Custom\AuthorizedLimit::flagIcon($fPaid) !!}<div class="small text-muted">{{ \App\Custom\AuthorizedLimit::plainNote($fPaid) ?? '' }}</div></td>
							<td class="db-num" data-order="{{ (float) ($f['value'] ?? 0) }}">{{ $fmtM($f['value'] ?? 0) }}@if($fLim)<div class="small text-muted">+ {{ $fLim }}</div>@endif</td>
							{{-- Committed money only, sorted on it; a master's registered amount is its own line (App\Custom\AuthorizedLimit). --}}
							@php $fx = \App\Custom\AuthorizedLimit::parts($fmtM, $f); @endphp
							<td class="db-num" data-order="{{ (float) ($f['expiring_committed'] ?? 0) }}">@if($fx['committed']){{ $fx['committed'] }}@if($fx['ceiling'])<div class="small text-muted">+ {{ $fx['ceiling'] }}</div>@endif @elseif($fx['ceiling'])<span class="small text-muted">{{ $fx['ceiling'] }}</span>@else — @endif</td>
						</tr>
					@endforeach
					</tbody>
				</table>
			</div>

			<div class="row g-4 mt-1">
				<div class="col-lg-7">
			<h4 class="db-section-title mt-3">Data bought ({{ number_format(count($dataFamilies)) }} publishers)</h4>
			<div class="ds-table-wrap">
				<table class="db-table db-dt" id="ds-t-data" data-db-page="5">
					<thead><tr><th>Publisher</th><th>Function</th><th class="db-num">Contracts</th><th class="db-num">Committed</th></tr></thead>
					<tbody>
					{{-- ⚠ The slug is the family's SERVED slug, looked up by key in the same
					     org-scoped licences payload: Str::slug of the name is not the site's
					     slug ("SANS/GIAC" is not "sansgiac") and linked to a 404. --}}
					@php $slugOf = collect($allFamilies)->pluck('slug', 'key'); @endphp
					@foreach ($dataFamilies as $f)
						@php $fslug = $slugOf[$f['key'] ?? ''] ?? null; @endphp
						<tr>
							<td>@if ($fslug)<a @if ($famHref = \App\Custom\FamilyLink::href($fslug)) href="{{ $famHref }}" @endif>{{ $f['key'] }}</a>@else{{ $f['key'] }}@endif</td>
							<td>{{ $f['capability_label'] ?? '' }}</td>
							<td class="db-num">{{ number_format((int) ($f['contracts'] ?? 0)) }}</td>
							<td class="db-num" data-order="{{ (float) ($f['value'] ?? 0) }}">{{ $fmtM($f['value'] ?? 0) }}</td>
						</tr>
					@endforeach
					</tbody>
				</table>
			</div>
				</div>
				<div class="col-lg-5">
			@if (count($dataTools))
				<h4 class="db-section-title mt-3">Tools for working with data</h4>
				<table class="db-table">
					<thead><tr><th>Function</th><th class="db-num">Contracts</th><th class="db-num">Committed</th></tr></thead>
					<tbody>
					@foreach ($dataTools as $t)
						<tr>
							<td><a href="{{ route('research.digital-reform.product-capability', ['cap' => $t['key']]) }}">{{ $t['label'] ?? $t['key'] }}</a></td>
							<td class="db-num">{{ number_format((int) ($t['tool_contracts'] ?? $t['contracts'] ?? 0)) }}</td>
							<td class="db-num">{{ $fmtM($t['tool_value'] ?? $t['value'] ?? 0) }}</td>
						</tr>
					@endforeach
					</tbody>
				</table>
			@endif
				</div>
			</div>
			@if ($callCenters && count($callCenters['contracts'] ?? []) > 0)
				<p class="ds-band-lead mt-3">
					<strong>Call centers:</strong> {{ number_format(count($callCenters['contracts'] ?? [])) }} of this agency&rsquo;s contracts are in the call-center lens.
					<a href="{{ route('research.digital-reform.call-centers') }}">The call-center lens</a>
				</p>
			@endif
		</section>

		<section class="ds-band" id="s-agreements">
			<div class="ds-band-head">
				<div>
					<h3 class="ds-band-title">Agreements</h3>
					<p class="ds-band-lead">
						Master agreements this agency <strong>registered</strong>. Other agencies buy against them
						under their own purchase orders, so this is not what this agency spends through them.
						Each figure is an <strong>registered amount</strong>, never added to the totals above.
					</p>
				</div>
				<a class="db-btn db-btn-secondary ds-band-cta" href="{{ route('research.digital-reform.agreements') }}">All agreements <i class="bi bi-arrow-right"></i></a>
			</div>
			{{-- ⚠ `active` is always an array ({count: 0, ceiling: 0}), so it cannot
			     be the test: an agency with no masters would draw an empty chart. --}}
			@if (($agrBlocks['count'] ?? 0) > 0)
				@include('procurement.partials.agreements-book', ['agencySlice' => true])

				<h4 class="db-section-title mt-4">Every agreement it registered ({{ number_format(count($allMasters)) }})</h4>
				<div class="ds-table-wrap">
					<table class="db-table db-dt" id="ds-t-agreements" data-db-page="5">
						<thead><tr><th>Agreement</th><th>Vendor</th><th>Start</th><th>End</th><th>Status</th><th class="db-num">Registered amount</th></tr></thead>
						<tbody>
						@foreach ($allMasters as $r)
							<tr>
								<td>@if ($h = $cHref($r))<a href="{{ $h }}">{{ $r['title'] ?: $r['contract_id'] }}</a>@else{{ $r['title'] ?: $r['contract_id'] }}@endif</td>
								<td>@if ($h = $vHref($r))<a href="{{ $h }}">{{ $r['vendor_name'] }}</a>@else{{ $r['vendor_name'] }}@endif</td>
								<td data-order="{{ $dOrder($r['start_date'] ?? '') }}">{{ \App\Custom\DateText::date($r['start_date'] ?? null) ?? '' }}</td>
								<td data-order="{{ $dOrder($r['end_date'] ?? '') }}">{{ \App\Custom\DateText::date($r['end_date'] ?? null) ?? '' }}</td>
								<td>{{ !empty($r['active']) ? 'Active' : 'Ended' }}</td>
								<td class="db-num" data-order="{{ (float) ($r['ceiling'] ?? 0) }}">{{ $fmtM($r['ceiling'] ?? 0) }}</td>
							</tr>
						@endforeach
						</tbody>
					</table>
				</div>
			@else
				<p class="ds-rough">This agency registered no master agreements in the section&rsquo;s scope.</p>
			@endif
		</section>

		<section class="ds-band" id="s-vendors">
			<div class="ds-band-head">
				<div>
					<h3 class="ds-band-title">Vendors</h3>
					<p class="ds-band-lead">{{ number_format($vendTotal ?? 0) }} vendors hold this agency&rsquo;s technology contracts.</p>
				</div>
				<a class="db-btn db-btn-secondary ds-band-cta" href="{{ route('research.digital-reform.vendors') }}">All vendors <i class="bi bi-arrow-right"></i></a>
			</div>
			<div class="row g-4">
				@include('procurement.partials.vendors-book', ['agencySlice' => true, 'bookBare' => true, 'bookCol' => 'col-lg-4'])
				<div class="col-lg-8">
			<h4 class="db-section-title">Every vendor ({{ number_format(count($allVendors)) }})</h4>
			<div class="ds-table-wrap">
				<table class="db-table db-dt" id="ds-t-vendors" data-db-page="5">
					<thead><tr><th>Vendor</th><th>Sells</th><th class="db-num">Contracts</th><th class="db-num">Committed</th></tr></thead>
					<tbody>
					@foreach ($allVendors as $v)
						<tr>
							<td>@if ($h = $vHref($v))<a href="{{ $h }}">{{ $v['vendor_name'] }}</a>@else<a href="{{ url('/procurement/vendors') }}?q={{ urlencode($v['vendor_name']) }}">{{ $v['vendor_name'] }}</a>@endif</td>
							<td>{{ is_array($v['sells'] ?? null) ? implode(', ', array_slice(array_map(fn ($x) => is_array($x) ? ($x['label'] ?? $x['key'] ?? '') : $x, $v['sells']), 0, 3)) : ($v['sells'] ?? '') }}</td>
							<td class="db-num">{{ number_format((int) ($v['contract_count'] ?? 0)) }}</td>
							<td class="db-num" data-order="{{ (float) ($v['total_awarded'] ?? 0) }}">{{ $fmtM($v['total_awarded'] ?? 0) }}@if ((float) ($v['total_ceiling'] ?? 0) > 0)<div class="db-text-muted" title="{{ \App\Custom\AuthorizedLimit::DEFINITION }}">+ {{ $fmtM($v['total_ceiling']) }} registered amount</div>@endif</td>
						</tr>
					@endforeach
					</tbody>
				</table>
			</div>
				</div>
			</div>
		</section>

		@endif

		{{-- ── Web estate ───────────────────────────────────────────────── --}}
		<section class="ds-band" id="web-estate">
			<div class="ds-band-head">
				<div>
					<h3 class="ds-band-title">Web estate</h3>
					<p class="ds-band-lead">
						The public websites and web applications attributed to this organization, from an
						independent passive audit by Sarapis
						@if (!empty($scan['scanned']))(scanned {{ $scan['scanned'] }})@endif.
						Every check is an ordinary public request; nothing here shows a site passes, only that it fails.
					</p>
				</div>
				{{-- The security analysis is not published: a per-host security posture is a
				     target list. An admin goes straight to it in the Workspace (owner,
				     2026-10-07); everyone else asks through the site's contact form. --}}
				@if (\App\Custom\SecurityLink::forAdmin($id))
					<a class="db-btn db-btn-secondary ds-band-cta" href="{{ \App\Custom\SecurityLink::forAdmin($id) }}">
						<i class="bi bi-lock"></i> Security Analysis
					</a>
				@else
					<a class="db-btn db-btn-secondary ds-band-cta" href="{{ \App\Custom\SiteLinks::CONTACT_URL }}" target="_blank" rel="nofollow noopener">
						<i class="bi bi-lock"></i> Security Analysis
					</a>
				@endif
			</div>

			{{-- The org's OWN website leads the band (owner, 2026-11-03), from the org record via
			     the api (webestate.org_website). Most agencies' site is a section of www.nyc.gov,
			     never a host of its own in the scan, so without it an agency like ACS showed nothing. --}}
			@php $site = $estate['website'] ?? null; @endphp
			@if ($estate && $site)
				<div class="db-card mb-3" id="ds-estate-website"><div class="db-card-body">
					<div class="db-card-title"><i class="bi bi-globe"></i> Website</div>
					<p class="mb-1"><a class="ds-host" href="{{ $site['url'] }}" rel="nofollow noopener external" target="_blank">{{ preg_replace('#^https://#', '', $site['url']) }} <i class="bi bi-box-arrow-up-right"></i></a></p>
					<p class="ds-band-lead mb-0">
						@if (!empty($site['estate']))
							@if ($site['shared'])A section of NYC.gov, the City&rsquo;s shared website, which the audit scans as one site:@else In the audit:@endif
							<a href="{{ \App\Custom\DigitalServicesScope::estateHref($site['estate']) }}">what {{ $site['host'] }} runs</a>.
						@elseif ($site['shared'])
							A section of NYC.gov, the City&rsquo;s shared website. The audit has not scanned NYC.gov yet.
						@else
							Not in the audit yet.
						@endif
					</p>
				</div></div>
			@endif

			@if (!$estate)
				<div class="db-alert db-alert-warning" role="alert">
					<i class="bi bi-exclamation-triangle"></i>
					<div class="db-alert-body">The web estate is not loaded here yet.</div>
				</div>
			@elseif (($sum['hosts'] ?? 0) === 0)
				<p class="ds-rough">No hosts in the audit are attributed to this organization.</p>
			@else
				<div class="ds-kv mb-3">
					@foreach ($pages as $pk => $n)
						<span class="db-badge db-badge-neutral">{{ $pageKindLabel[$pk] ?? $pk }}: {{ $n }}</span>
					@endforeach
				</div>

				<p class="ds-band-lead mb-3"><strong>Not publicly reachable does not mean retired:</strong> a
				system that exists only on the City&rsquo;s internal network looks identical from outside.</p>

				<h4 class="db-section-title">Hosts</h4>
				<p class="ds-band-lead mb-2">Each host has its own page. <a href="{{ route('research.digital-reform.web-estate') }}">All City sites</a></p>
				<div class="ds-table-wrap" id="ds-estate-hosts">
					<table class="db-table db-dt" data-db-page="5">
						<thead><tr><th>Host</th><th>Kind</th><th>State</th><th>Title</th></tr></thead>
						<tbody>
						@foreach ($estate['hosts'] as $h)
							<tr>
								<td class="ds-host"><a href="{{ \App\Custom\DigitalServicesScope::hostUrl($id, $org['name'], $h['host']) }}">{{ $h['host'] }}</a>
									<a href="https://{{ $h['host'] }}" rel="nofollow noopener external" target="_blank" aria-label="Visit {{ $h['host'] }}"><i class="bi bi-box-arrow-up-right"></i></a></td>
								<td>{{ $kindLabel[$h['host_kind']] ?? $h['host_kind'] }}</td>
								<td>{{ $pageKindLabel[$h['page_kind']] ?? $h['page_kind'] }}</td>
								<td>{{ $h['title'] ?: '—' }}</td>
							</tr>
						@endforeach
						</tbody>
					</table>
				</div>

				<div class="row g-4 mt-1">
				<div class="col-lg-7">
				<h4 class="db-section-title" id="s-software">Software and services seen running</h4>
				{{-- ⚠ One row per component at its STRONGEST grade; only the four
				     publishable grades count as running, and Hosts counts only the
				     hosts where it was seen running (routers/oce.py). --}}
				@if (empty($estate['components']))
					<p class="ds-rough">Nothing was seen running on this organization&rsquo;s hosts on evidence strong enough to publish.</p>
				@else
					{{-- `data-db-searchable`: the Kind filter below works however few rows there are. --}}
					<div class="ds-table-wrap" id="ds-estate-comps">
						<table class="db-table db-dt" id="ds-t-software" data-db-page="5" data-db-searchable>
							<thead><tr><th>Component</th><th>Kind</th><th>Strongest evidence</th><th class="db-num">Hosts</th></tr></thead>
							<tbody>
							@foreach ($estate['components'] as $c)
								@php $ev = \App\Custom\WebEstateLabels::evidence($c['evidence']); @endphp
								<tr>
									<td>{{ $c['component'] }}</td>
									<td>{{ \App\Custom\WebEstateLabels::componentKind($c['component_kind']) }}</td>
									<td data-order="{{ array_search($c['evidence'], array_keys(\App\Custom\WebEstateLabels::EVIDENCE)) }}"><span class="db-badge {{ $ev[2] }}" title="{{ $ev[1] }}">{{ $ev[0] }}</span></td>
									<td class="db-num" data-order="{{ $c['hosts'] }}">{{ $c['hosts'] }}</td>
								</tr>
							@endforeach
							</tbody>
						</table>
					</div>
				@endif
				@if (!empty($estate['components_weak']))
					<h4 class="db-section-title mt-3">Allowed or mentioned, not seen running</h4>
					<p class="ds-band-lead">A security policy that <em>allows</em> a domain, or a name in a script, says
						a site was set up to use something &mdash; not that it does.</p>
					<div class="ds-table-wrap" id="ds-estate-weak">
						<table class="db-table db-dt" data-db-page="5">
							<thead><tr><th>Component</th><th>Kind</th><th>Signal</th><th class="db-num">Hosts</th></tr></thead>
							<tbody>
							@foreach ($estate['components_weak'] as $c)
								@php $ev = \App\Custom\WebEstateLabels::evidence($c['evidence']); @endphp
								<tr>
									<td>{{ $c['component'] }}</td>
									<td>{{ \App\Custom\WebEstateLabels::componentKind($c['component_kind']) }}</td>
									<td><span class="db-badge {{ $ev[2] }}" title="{{ $ev[1] }}">{{ $ev[0] }}</span></td>
									<td class="db-num" data-order="{{ $c['hosts'] }}">{{ $c['hosts'] }}</td>
								</tr>
							@endforeach
							</tbody>
						</table>
					</div>
				@endif

				</div>
				<div class="col-lg-5">
				<h4 class="db-section-title">Accessibility checks</h4>
				@if (($a11y['rendered'] ?? 0) === 0)
					<p class="ds-rough">None of this organization&rsquo;s hosts rendered a full page to an anonymous visitor, so no page-level check applies.
					{{ $a11y['no_a11y_statement'] ?? 0 }} of {{ $sum['hosts'] }} link no accessibility statement.</p>
				@else
					<table class="db-table">
						<thead><tr><th>Failure</th><th>Criterion</th><th class="db-num">Pages</th></tr></thead>
						<tbody>
							<tr><td>No skip link</td><td>WCAG 2.4.1</td><td class="db-num">{{ $a11y['no_skip_link'] }} / {{ $a11y['rendered'] }}</td></tr>
							<tr><td>No &lt;h1&gt;</td><td>WCAG 1.3.1</td><td class="db-num">{{ $a11y['no_h1'] }} / {{ $a11y['rendered'] }}</td></tr>
							<tr><td>Missing &lt;html lang&gt;</td><td>WCAG 3.1.1</td><td class="db-num">{{ $a11y['no_lang'] }} / {{ $a11y['rendered'] }}</td></tr>
							<tr><td>Images without alt</td><td>WCAG 1.1.1</td><td class="db-num">{{ $a11y['imgs_no_alt'] }} / {{ $a11y['rendered'] }}</td></tr>
							<tr><td>No viewport (not mobile-ready)</td><td>&mdash;</td><td class="db-num">{{ $a11y['no_viewport'] }} / {{ $a11y['rendered'] }}</td></tr>
							<tr><td>No accessibility statement linked</td><td>Local Law 12</td><td class="db-num">{{ $a11y['no_a11y_statement'] }} / {{ $sum['hosts'] }}</td></tr>
						</tbody>
					</table>
				@endif
				</div>
				</div>
			@endif
		</section>
	</div>
</div>
@endsection

@section('scripts')
@include('sub.chartjs')
<script>
document.addEventListener('DOMContentLoaded', function() {
    DBChart.apply(Chart);
    const currencyFmt = (val) => '$' + val.toLocaleString(undefined, { maximumFractionDigits: 0 });
    const chartData = @json($charts ?? []);
    {{-- The Overview's sequence: the start-year chart before the pie factory,
         and legends painted after the last pie. --}}
    @if (!$estateOnly)
    @include('procurement.partials.contracts-book-js', ['agencySlice' => true])
    @include('procurement.partials.slice-pies-js')
    @include('procurement.partials.products-book-js', ['prodMiddle' => 'kind'])
    @include('procurement.partials.data-book-js')
    @include('procurement.partials.vendors-book-js')
    @include('procurement.partials.agreements-book-js')
    paintLegends();
    @endif
});
{{-- A Kind filter on "Software and services seen running" (owner, 2026-11-04: "so the user
     can filter to open source"). Built by the one filter builder, DBTable.columnFilters,
     after db-tables.js has made the table (its ready handler is registered first). Open
     source is TWO kinds (WebEstateLabels: library and platform), so it gets one choice of
     its own that matches both; the column searches by substring. --}}
$(function () {
    var t = document.getElementById('ds-t-software');
    if (!t || !window.DBTable || !$.fn.DataTable.isDataTable(t)) return;
    var kind = DBTable.columnFilters($(t).DataTable(), {columns: [1], labels: {1: 'Kind'}, ids: {1: 'filter-software-kind'}})[1];
    if (kind.find('option[value^="Open-source"]').length)
        kind.find('option').first().after($('<option value="Open-source"></option>').text('Open source (library or platform)'));
});
</script>
@endsection
