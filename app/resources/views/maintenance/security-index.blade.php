@extends('layout')

@section('menubar')
@include('sub.menubar')
@endsection

@section('head')
	<meta name="robots" content="noindex, nofollow" />
@endsection

@section('content')
{{-- RESTRICTED: every agency's web security posture, in counts. A per-host posture is a
     target list: never linked for anyone the note below does not name.
     Every figure is the api's (/restricted/web-estate/agencies). --}}
{{-- Databook Ops › Security analysis (owner, 2026-11-24; docs/WORKSPACE-REGROUP-PLAN.md §4):
     Ops Managers / Project admins and admins only (project-member:ops,manager; the api checks
     the same, routers/web_estate_security.py). Never public, never cached. /admin/security* 301 here. --}}
<div class="container py-4">
        <div class="db-eyebrow">Databook Ops</div>
        <h1 class="mb-1">Security analysis</h1>
        <div class="db-alert db-alert-warning mb-3" role="note">
            <i class="bi bi-lock"></i>
            <div class="db-alert-body">
                <strong>Restricted.</strong> Which City hosts are missing standard protective headers and what
                server software they disclose. Do not share it publicly.
            </div>
        </div>
        @if ($data === null)
            <div class="db-alert db-alert-danger" role="alert">
                <i class="bi bi-exclamation-triangle"></i>
                <div class="db-alert-body">The security data could not be loaded (api status {{ (int) $apiStatus }}).</div>
            </div>
        @elseif (!$data)
            <p class="text-muted">No hosts in the audit are attributed to an agency yet.</p>
        @else
            <p class="db-page-lead">
                From an independent passive audit by Sarapis
                @if (!empty($scan['scanned']))(scanned {{ $scan['scanned'] }})@endif.
                &ldquo;Missing&rdquo; counts only hosts that answered.
            </p>
            <div class="table-responsive">
                <table class="db-table db-dt" data-db-page="50">
                    <thead><tr>
                        <th>Agency</th><th class="db-num">Hosts</th><th class="db-num">Answering</th>
                        <th class="db-num">No CSP</th><th class="db-num">No HSTS</th><th class="db-num">No X-Frame-Options</th>
                        <th class="db-num">No security.txt</th><th class="db-num">Disclose software</th>
                    </tr></thead>
                    <tbody>
                    @foreach ($data as $a)
                        <tr>
                            <td><a href="{{ route('maintenance.security.show', ['id' => $a['org_id']]) }}">{{ $a['org_name'] ?: ('Organization ' . $a['org_id']) }}</a></td>
                            <td class="db-num">{{ number_format($a['hosts']) }}</td>
                            <td class="db-num">{{ number_format($a['answered']) }}</td>
                            <td class="db-num">{{ number_format($a['no_csp']) }}</td>
                            <td class="db-num">{{ number_format($a['no_hsts']) }}</td>
                            <td class="db-num">{{ number_format($a['no_xfo']) }}</td>
                            <td class="db-num">{{ number_format($a['no_security_txt']) }}</td>
                            <td class="db-num">{{ number_format($a['discloses_server']) }}</td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </div>
        @endif
</div>
@endsection
