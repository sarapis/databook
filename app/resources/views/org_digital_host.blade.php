@extends('layout')

@section('head')
    <meta name="description" content="{{ $snippet }}" />
    @include('procurement.partials.ds-styles')
    <style>
        .wh-host { font-family: var(--db-font-mono, monospace); word-break: break-all; }
        .wh-ev { display: block; color: var(--db-text-muted); font-size: var(--db-text-xs); margin-top: 2px; }
        .wh-checks td:first-child { width: 2rem; }
        .wh-pass { color: var(--db-success, inherit); }
        .wh-fail { color: var(--db-danger, inherit); }
        .wh-na { color: var(--db-text-muted); }
        #wh-comps td, #wh-weak td { vertical-align: top; }
    </style>
@endsection

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
    @if(empty($standalone))
        @include('sub.orgheader', ['active' => $section])
    @endif
{{-- One web-estate host, on its org's Digital tab (owner, 2026-10-01). A host no org
     claims renders this same view on the Digital Services site, `$standalone`, with no
     org header (Organizations::webEstateHost, 2026-11-03). ⚠⚠ PUBLIC FIELDS ONLY: the payload carries no version
     and no raw Server header (modules/webestate.split strips both into the gated
     security table), and this page must not ask for them. A version string on a
     public page is a target list.

     ⚠ The two component tables split on the Explorer's evidence ladder. Only
     runtime, header, form-action and tag-src are evidence that something RUNS;
     a CSP allowing a domain, an inline mention or a shared certificate is not,
     and is listed apart, labelled as such. link-only is never shown. --}}
@php
    $ok = (bool) ($d['available'] ?? false);
    $h = $d['host'] ?? [];
    $org = $d['org'] ?? null;
    $scan = $d['scan'] ?? [];
    $siblings = $d['siblings'] ?? [];
    $comps = $d['components'] ?? [];
    $pageKindLabel = \App\Custom\WebEstateLabels::PAGE_KIND;
    $pageKindNote = [
        'rendered' => 'An anonymous visitor gets a full page, so the page-level checks below apply.',
        'thin' => 'The page that loads is nearly empty: usually an app that builds itself with JavaScript. Page-level checks do not apply.',
        'spa-shell' => 'The page is a shell an app fills in with JavaScript. Page-level checks do not apply.',
        'login-wall' => 'An anonymous visitor gets a sign-in screen.',
        'redirect' => 'The host sends visitors somewhere else.',
        'error' => 'The host answered with an error page.',
        'blocked' => 'The host refused the automated request.',
        'no-response' => 'The host did not answer a public request. That does not mean it is retired: a system on the City’s internal network looks the same from outside.',
    ];
    $kindLabel = \App\Custom\WebEstateLabels::HOST_KIND;
    $compKindLabel = \App\Custom\WebEstateLabels::COMPONENT_KIND;
    $viaLabel = [
        'certificate-transparency' => 'Certificate Transparency logs',
        'open-data-plan' => 'the City’s Open Data plan',
        'org-registry' => 'the OTI organization registry',
        'open-data-plan+org-registry' => 'the Open Data plan and the OTI organization registry',
        'reviewed-addition' => 'a reviewed addition to the audit',
    ];
    // Strongest first; the words, badges and the publishable four have ONE owner.
    $evidence = \App\Custom\WebEstateLabels::EVIDENCE;
    $strong = \App\Custom\WebEstateLabels::PUBLISHED;
    $rank = array_flip(array_keys($evidence));
    // One row per component, at its STRONGEST evidence; the rest are listed in it.
    $by = [];
    foreach ($comps as $c) {
        $ev = $c['evidence'] ?? '';
        if (!isset($evidence[$ev])) {
            continue;   // link-only, or a grade this page does not know
        }
        $n = $c['component'];
        $by[$n] = $by[$n] ?? ['component' => $n, 'kind' => $c['component_kind'] ?? null, 'evs' => [], 'spdx' => null, 'details' => []];
        $by[$n]['evs'][] = $ev;
        $by[$n]['spdx'] = $by[$n]['spdx'] ?: ($c['spdx'] ?? null);
        if (!empty($c['detail']) && $c['detail'] !== 'asset path') {
            $by[$n]['details'][] = $c['detail'];
        }
    }
    foreach ($by as &$row) {
        usort($row['evs'], fn ($a, $b) => $rank[$a] <=> $rank[$b]);
        $row['evs'] = array_values(array_unique($row['evs']));
        $row['best'] = $row['evs'][0];
        $row['details'] = array_values(array_unique($row['details']));
    }
    unset($row);
    $observed = array_values(array_filter($by, fn ($r) => in_array($r['best'], $strong, true)));
    $weak = array_values(array_filter($by, fn ($r) => !in_array($r['best'], $strong, true)));
    $byRank = fn ($a, $b) => [$rank[$a['best']], $a['component']] <=> [$rank[$b['best']], $b['component']];
    usort($observed, $byRank);
    usort($weak, $byRank);

    $rendered = ($h['page_kind'] ?? null) === 'rendered';
    // [label, criterion, pass?] — null pass means the check could not be made.
    $checks = [
        ['Skip link', 'WCAG 2.4.1', $rendered ? (bool) ($h['has_skiplink'] ?? false) : null],
        ['A page heading (<h1>)', 'WCAG 1.3.1', $rendered ? ((int) ($h['h1_count'] ?? 0)) > 0 : null],
        ['Page language set (<html lang>)', 'WCAG 3.1.1', $rendered ? !empty($h['html_lang']) : null],
        ['Every image has alt text', 'WCAG 1.1.1', $rendered ? ((int) ($h['imgs_no_alt'] ?? 0)) === 0 : null],
        ['Mobile viewport', '—', $rendered ? (bool) ($h['has_viewport'] ?? false) : null],
        // Measured on every answering host, not only full pages.
        ['Links an accessibility statement', 'Local Law 26 of 2016', isset($h['has_a11y_link']) ? (bool) $h['has_a11y_link'] : null],
    ];
    $failed = count(array_filter($checks, fn ($c) => $c[2] === false));
    $made = count(array_filter($checks, fn ($c) => $c[2] !== null));
    $orgId = (int) $id;
    $orgName = $d['org']['name'] ?? ($org['name'] ?? '');
    $tabHref = $tabUrl . '#web-estate';
    $backHref = $backHref ?? $tabHref;
    $backLabel = $backLabel ?? 'Web estate';
    $title = trim((string) ($h['title'] ?? ''));
    $siteName = trim((string) ($h['name'] ?? ''));
    $titleNote = ($h['name_source'] ?? null) === 'browser' ? ', so the name above is the one a real browser saw' : '';
    $state = $pageKindLabel[$h['page_kind'] ?? ''] ?? ($h['page_kind'] ?? 'Unknown');
@endphp

<div class="inner_container">
<div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">
    <p class="mb-2" style="font-size: var(--db-text-sm);"><a href="{{ $backHref }}"><i class="bi bi-arrow-left"></i> {{ $backLabel }}</a>
        @if(empty($standalone)) &middot; <a href="{{ route('research.digital-reform.web-estate') }}">All City sites</a>@endif</p>

    @if(!$ok)
        <h2 class="wh-host">{{ $hostName }}</h2>
        <x-db.alert tone="info">The web estate is not available right now.</x-db.alert>
    @else
    <div class="db-profile-kicker mt-2">Web estate host</div>
    <h2 class="wh-host mb-1">{{ $h['host'] }}</h2>
    <p class="db-profile-subtitle mb-2">@if($siteName !== '')@include('procurement.partials.web-estate-site-name', ['h' => $h, 'compact' => false])@else No site name found @endif</p>
    @if($title !== '' && ($h['name_source'] ?? null) !== 'page')
        <p class="text-muted mb-2" style="font-size: var(--db-text-sm);">The scan's own request got a page titled
            “{{ \Illuminate\Support\Str::limit(html_entity_decode($title, ENT_QUOTES | ENT_HTML5), 90) }}”{{ $titleNote }}.</p>
    @endif
    <div class="ds-kv d-flex flex-wrap gap-2 mb-3">
        <span class="db-badge db-badge-navy">{{ $kindLabel[$h['host_kind'] ?? ''] ?? ($h['host_kind'] ?? '—') }}</span>
        <span class="db-badge db-badge-neutral">{{ $state }}</span>
        <a class="db-btn db-btn-secondary db-btn-sm" href="https://{{ $h['host'] }}" rel="nofollow noopener external" target="_blank">
            Visit site <i class="bi bi-box-arrow-up-right"></i></a>
    </div>

    <div class="row g-4">
        <div class="col-lg-8">
            <div class="db-stat-grid mb-3">
                <div class="db-stat is-accent">
                    <div class="db-stat-label">Seen running</div>
                    <div class="db-stat-value">{{ count($observed) }}</div>
                    <div class="db-stat-sub">software and services, on evidence that it loads</div>
                </div>
                <div class="db-stat">
                    <div class="db-stat-label">Allowed or mentioned</div>
                    <div class="db-stat-value">{{ count($weak) }}</div>
                    <div class="db-stat-sub">named, but not seen loading</div>
                </div>
                <div class="db-stat">
                    <div class="db-stat-label">Accessibility checks failed</div>
                    <div class="db-stat-value">{{ $made ? $failed : '—' }}</div>
                    <div class="db-stat-sub">{{ $made ? 'of ' . $made . ' that could be made' : 'none could be made' }}</div>
                </div>
            </div>

            <h2 class="db-section-title">Software and services seen running</h2>
            @if(empty($observed))
                <p class="ds-rough">Nothing was seen running here on evidence strong enough to publish.
                    @if(!$rendered) The host did not return a full page, which limits what a passive scan can see. @endif
                </p>
            @else
                <div class="ds-table-wrap" id="wh-comps">
                    <table class="db-table">
                        <thead><tr><th>Component</th><th>Kind</th><th>Evidence</th></tr></thead>
                        <tbody>
                        @foreach($observed as $r)
                            @php $e = $evidence[$r['best']]; $slug = $slugs[$r['component']] ?? null; @endphp
                            <tr>
                                <td><strong>{{ $r['component'] }}</strong>
                                    @if($slug)
                                        <span class="wh-ev"><a @if ($famHref = \App\Custom\FamilyLink::href($slug)) href="{{ $famHref }}" @endif>City contracts for this publisher</a></span>
                                    @endif
                                    @if($r['spdx'] && str_starts_with((string) $r['kind'], 'oss'))
                                        <span class="wh-ev">Licence named in shipped code: {{ $r['spdx'] }}</span>
                                    @endif
                                </td>
                                <td>{{ $compKindLabel[$r['kind']] ?? ($r['kind'] ?: '—') }}</td>
                                <td><span class="db-badge {{ $e[2] }}">{{ $e[0] }}</span>
                                    <span class="wh-ev">{{ $e[1] }}@if(count($r['evs']) > 1) Also: {{ implode(', ', array_map(fn ($x) => strtolower($evidence[$x][0]), array_slice($r['evs'], 1))) }}.@endif</span>
                                </td>
                            </tr>
                        @endforeach
                        </tbody>
                    </table>
                </div>
            @endif

            @if(!empty($weak))
                <h2 class="db-section-title mt-4">Allowed or mentioned, not seen running</h2>
                <p class="ds-band-lead">Weaker signals. A security policy that <em>allows</em> a domain, or a name in a
                    script, says the site was set up to use something &mdash; not that it does.</p>
                <div class="ds-table-wrap" id="wh-weak">
                    <table class="db-table">
                        <thead><tr><th>Component</th><th>Kind</th><th>Signal</th></tr></thead>
                        <tbody>
                        @foreach($weak as $r)
                            @php $e = $evidence[$r['best']]; @endphp
                            <tr>
                                <td>{{ $r['component'] }}</td>
                                <td>{{ $compKindLabel[$r['kind']] ?? ($r['kind'] ?: '—') }}</td>
                                <td><span class="db-badge {{ $e[2] }}">{{ $e[0] }}</span></td>
                            </tr>
                        @endforeach
                        </tbody>
                    </table>
                </div>
            @endif

            <h2 class="db-section-title mt-4">Accessibility checks</h2>
            <p class="ds-band-lead">{{ $pageKindNote[$h['page_kind'] ?? ''] ?? '' }}
                A passing check here is not a finding that the site is accessible; these are a few automated checks.</p>
            <table class="db-table wh-checks">
                <thead><tr><th></th><th>Check</th><th>Criterion</th></tr></thead>
                <tbody>
                @foreach($checks as [$label, $crit, $pass])
                    <tr>
                        <td>
                            @if($pass === true)<i class="bi bi-check-circle-fill wh-pass" aria-label="Passes"></i>
                            @elseif($pass === false)<i class="bi bi-x-circle-fill wh-fail" aria-label="Fails"></i>
                            @else<i class="bi bi-dash-circle wh-na" aria-label="Not checked"></i>@endif
                        </td>
                        <td class="{{ $pass === null ? 'wh-na' : '' }}">{{ $label }}</td>
                        <td>{{ $crit }}</td>
                    </tr>
                @endforeach
                </tbody>
            </table>
        </div>

        <div class="col-lg-4">
            <div class="db-card mb-3"><div class="db-card-body">
                <dl class="db-meta-list">
                    <dt>Organization</dt>
                    @if($orgId)
                        <dd><a href="{{ route('orgProfile', ['id' => $orgId, 'orgslug' => $orgslug]) }}">{{ $orgName }}</a></dd>
                    @else
                        <dd class="text-muted">Not matched to a City organization</dd>
                    @endif
                    <dt>State</dt><dd>{{ $state }}</dd>
                    <dt>Response</dt><dd class="is-mono">{{ $h['http_status'] ?? '—' }}</dd>
                    <dt>Found through</dt><dd>{{ $viaLabel[$h['discovered_via'] ?? ''] ?? ($h['discovered_via'] ?? '—') }}</dd>
                    <dt>Scanned</dt><dd>{{ $scan['scanned'] ?? '—' }}</dd>
                </dl>
            </div></div>

            <div class="db-card mb-3"><div class="db-card-body">
                <div class="db-card-title"><i class="bi bi-lock"></i> Security analysis</div>
                <p class="text-muted mb-2" style="font-size: var(--db-text-sm);">Headers, server software and versions
                    are not published: per host, they are a list of targets.</p>
                @if ($orgId && \App\Custom\SecurityLink::forAdmin($orgId))
                    <a class="db-btn db-btn-secondary db-btn-sm" href="{{ \App\Custom\SecurityLink::forAdmin($orgId) }}">Open the security analysis</a>
                @else
                    <a class="db-btn db-btn-secondary db-btn-sm" href="{{ \App\Custom\SiteLinks::CONTACT_URL }}" target="_blank" rel="nofollow noopener">Request access</a>
                @endif
            </div></div>

            @if(!empty($siblings))
                <h2 class="db-section-title">Other hosts of this organization</h2>
                <ul class="list-unstyled mb-2" style="font-size: var(--db-text-sm);">
                    @foreach(array_slice($siblings, 0, 12) as $s)
                        <li class="mb-1"><a class="wh-host" href="{{ \App\Custom\DigitalServicesScope::hostUrl($orgId, $orgName, $s['host']) }}">{{ $s['host'] }}</a>
                            @if(!empty($s['name']))<span>&middot; @include('procurement.partials.web-estate-site-name', ['h' => $s, 'compact' => true])</span>@endif
                            <span class="text-muted">&middot; {{ $pageKindLabel[$s['page_kind'] ?? ''] ?? ($s['page_kind'] ?? '') }}</span></li>
                    @endforeach
                </ul>
                @if(count($siblings) > 12)
                    <p class="text-muted mb-1" style="font-size: var(--db-text-sm);">Showing 12 of {{ count($siblings) }}.</p>
                @endif
                <a href="{{ $tabHref }}" style="font-size: var(--db-text-sm);">All {{ count($siblings) + 1 }} hosts of this organization</a>
            @endif
        </div>
    </div>

    <p class="text-muted mt-4" style="font-size: var(--db-text-2xs);">
        From the <a href="https://nyc-web-estate.pages.dev/" rel="noopener" target="_blank">City Web Estate Explorer</a>,
        an independent passive audit by Sarapis: every check is an ordinary public request.
        Absence from this scan is not evidence something is unused.
    </p>
    @endif
</div>
</div>
@endsection
