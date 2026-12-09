@extends('layout')

@section('menubar')
@include('sub.menubar')
@endsection

@section('head')
	<meta name="robots" content="noindex, nofollow" />
	@include('procurement.partials.ds-styles')
	<style>
		#ds-sec-hosts td { vertical-align: top; }
		#ds-sec-hosts .ds-host { font-family: var(--db-font-mono, monospace); font-size: var(--db-text-sm); }
		#ds-sec-hosts .ds-detail { font-family: var(--db-font-mono, monospace); font-size: var(--db-text-xs, 0.75rem); color: var(--db-text-muted); }
		.ds-table-wrap { overflow-x: auto; }
		.ds-rough { border: 1px dashed var(--db-border); border-radius: var(--db-radius, 6px);
		            padding: var(--db-space-3); color: var(--db-text-muted); }
	</style>
@endsection

@section('content')
{{--
    RESTRICTED: one agency's web-estate security posture. A per-host posture is a
    target list. Who reads it: the note below (owner, 2026-11-24; admins only from
    2026-10-07). Until 2026-10-07 it was /o/{id}-{slug}/digital/security behind an nginx
    password; those paths now 301 here. Never linked for anyone else. The
    public Digital tab shows the same hosts without any of these fields. Every
    figure is the api's (/restricted/web-estate/agency/{id}); none is computed here.
--}}
@php
	$sum = $sec['summary'] ?? [];
	$scan = $sec['scan'] ?? [];
	$kindLabel = ['city-app' => 'City app', 'city-site' => 'City site', 'vendor-tenant' => 'Vendor-hosted'];
	// A header we could not observe (no response) is unknown, never "missing".
	$flag = function ($v) {
		if ($v === true) { return '<span class="db-badge db-badge-success">sent</span>'; }
		if ($v === false) { return '<span class="db-badge db-badge-danger">missing</span>'; }
		return '<span class="db-badge db-badge-neutral">unknown</span>';
	};
	$order = function ($v) {
		return $v === true ? 2 : ($v === false ? 0 : 1);
	};
@endphp

{{-- Databook Ops › Security analysis (owner, 2026-11-24; docs/WORKSPACE-REGROUP-PLAN.md §4):
     Ops Managers / Project admins and admins only (project-member:ops,manager; the api checks
     the same, routers/web_estate_security.py). Never public, never cached. /admin/security* 301 here. --}}
<div class="container py-4">

		<a href="{{ route('maintenance.security') }}" class="db-btn db-btn-ghost db-btn-sm mb-2"><i class="bi bi-arrow-left"></i> Security analysis</a>
		<div class="db-eyebrow">Databook Ops &middot; Security analysis</div>
		<h1 class="mb-1">{{ $dispName }}</h1>
		<p class="text-muted mb-3">Web security posture &middot; <a href="{{ $tabUrl }}">its public Digital tab</a></p>
		<div class="db-alert db-alert-warning mb-3" role="note">
			<i class="bi bi-lock"></i>
			<div class="db-alert-body">
				<strong>Restricted.</strong> This page lists which of this agency&rsquo;s hosts are missing
				standard protective headers and what server software they disclose. Do not share it
				publicly. The public view is the <a href="{{ $tabUrl }}#web-estate">Web estate</a> section of
				the Digital Services tab.
			</div>
		</div>
		<p class="db-page-lead">
			From an independent passive audit by Sarapis
			@if (!empty($scan['scanned']))(scanned {{ $scan['scanned'] }})@endif.
			Each check is one ordinary public request per host. &ldquo;Missing&rdquo; counts only hosts that answered.
		</p>

		@if (!$sec)
			<div class="db-alert db-alert-danger" role="alert">
				<i class="bi bi-exclamation-triangle"></i>
				<div class="db-alert-body">The security data could not be loaded (api status {{ (int) $apiStatus }}).</div>
			</div>
		@elseif (($sum['hosts'] ?? 0) === 0)
			<p class="ds-rough">No hosts in the audit are attributed to this agency.</p>
		@else
			<section class="ds-band">
				<div class="db-stat-grid">
					<div class="db-stat">
						<div class="db-stat-label">Hosts answering</div>
						<div class="db-stat-value">{{ number_format($sum['answered']) }}</div>
						<div class="db-stat-sub">of {{ number_format($sum['hosts']) }} attributed</div>
					</div>
					<div class="db-stat">
						<div class="db-stat-label">No Content-Security-Policy</div>
						<div class="db-stat-value">{{ number_format($sum['no_csp']) }}</div>
						<div class="db-stat-sub">of {{ number_format($sum['answered']) }} answering</div>
					</div>
					<div class="db-stat">
						<div class="db-stat-label">No HSTS</div>
						<div class="db-stat-value">{{ number_format($sum['no_hsts']) }}</div>
						<div class="db-stat-sub">of {{ number_format($sum['answered']) }} answering</div>
					</div>
					<div class="db-stat">
						<div class="db-stat-label">No X-Frame-Options</div>
						<div class="db-stat-value">{{ number_format($sum['no_xfo']) }}</div>
						<div class="db-stat-sub">of {{ number_format($sum['answered']) }} answering</div>
					</div>
					<div class="db-stat">
						<div class="db-stat-label">No security.txt</div>
						<div class="db-stat-value">{{ number_format($sum['no_security_txt']) }}</div>
						<div class="db-stat-sub">no vulnerability-reporting route</div>
					</div>
					<div class="db-stat">
						<div class="db-stat-label">Disclose server software</div>
						<div class="db-stat-value">{{ number_format($sum['discloses_server']) }}</div>
						<div class="db-stat-sub">{{ number_format($sum['discloses_version']) }} with a version</div>
					</div>
				</div>
			</section>

			<h4 class="db-section-title">Hosts</h4>
			<div class="ds-table-wrap" id="ds-sec-hosts">
				<table class="db-table db-dt" data-db-page="25">
					<thead><tr>
						<th>Host</th><th>Kind</th><th class="db-num">HTTP</th>
						<th>CSP</th><th>HSTS</th><th>X-Frame-Options</th><th>security.txt</th>
						<th>Server software disclosed</th>
					</tr></thead>
					<tbody>
					@foreach ($sec['hosts'] as $h)
						<tr>
							<td class="ds-host">{{ $h['host'] }}</td>
							<td>{{ $kindLabel[$h['host_kind']] ?? $h['host_kind'] }}</td>
							<td class="db-num" data-order="{{ (int) ($h['http_status'] ?? 0) }}">{{ $h['http_status'] ?: '—' }}</td>
							<td data-order="{{ $order($h['has_csp']) }}">{!! $flag($h['has_csp']) !!}</td>
							<td data-order="{{ $order($h['has_hsts']) }}">{!! $flag($h['has_hsts']) !!}</td>
							<td data-order="{{ $order($h['has_xfo']) }}">{!! $flag($h['has_xfo']) !!}</td>
							<td data-order="{{ $order($h['has_security_txt']) }}">{!! $flag($h['has_security_txt']) !!}</td>
							<td>
								@if (!empty($h['header_details']))
									@foreach ($h['header_details'] as $d)<div class="ds-detail">{{ $d }}</div>@endforeach
								@elseif (!empty($h['server']) || !empty($h['powered_by']))
									<div class="ds-detail">{{ trim(($h['server'] ?? '') . ' ' . ($h['powered_by'] ?? '')) }}</div>
								@else
									—
								@endif
								@if (!empty($h['versions']))
									<div class="ds-detail">versions: {{ implode(', ', $h['versions']) }}</div>
								@endif
							</td>
						</tr>
					@endforeach
					</tbody>
				</table>
			</div>
		@endif
</div>
@endsection
