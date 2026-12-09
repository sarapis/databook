@extends('layouts.workspace')
{{-- The tab names the page as the Workspace does (design review 2026-12-03, m3; TabTitle adds the site). --}}
@php $pagetitle = 'Contributions'; @endphp

@section('content')
{{-- /my/contributions — everything this person sent and where each stands, on ONE page
     (owner, 2026-10-30): the problems they reported with a page (any signed-in person;
     #reports, the old /my/reports), their answers and comments on project sites, and, for
     a volunteer, their notes on contracts and answers to data tasks (docs/VOLUNTEER-
     ANNOTATION-PLAN.md §5.4: only they see their pending items). Every value renders
     escaped: it is text they wrote, or a reviewer's note. --}}
@php
    $statusLabels = [
        'pending'    => ['Waiting for a reviewer', 'db-badge-neutral'],
        'accepted'   => ['Published', 'db-badge-success'],
        'rejected'   => ['Not accepted', 'db-badge-warning'],
        'dismissed'  => ['Not accepted', 'db-badge-warning'],
        'superseded' => ['Replaced by your newer one', 'db-badge-neutral'],
        'counted'    => ['Counted', 'db-badge-info'],
        'voided'     => ['Not counted', 'db-badge-warning'],
    ];
    $rows = [];
    foreach (($contributions ?? []) as $c) {
        $v = is_array($c['value'] ?? null) ? $c['value'] : [];
        $what = match ($c['field']) {
            'successor'    => 'Replaced by ' . ($v['contract_id'] ?? '?'),
            'current_contract' => !empty($v['new_purchase']) ? 'A new purchase: replaces no contract' : 'Replaces ' . ($v['contract_id'] ?? '?'),
            'category'     => (($v['tech_relevant'] ?? true) === false)
                ? (($c['target_kind'] ?? 'contract') === 'solicitation' ? 'Not a technology purchase' : 'Not a digital contract')
                : 'Category: ' . ($v['function_category'] ?? '?'),
            'build_vs_buy' => 'Build-vs-buy: ' . ucfirst($v['opinion'] ?? '?'),
            default        => 'Note',
        };
        // What it is about: a contract (its page) or an upcoming solicitation (its brief).
        $isSol = ($c['target_kind'] ?? 'contract') === 'solicitation';
        $on = (string) ($isSol ? ($c['epin'] ?? '') : ($c['contract_id'] ?? ''));
        $onHref = $on === '' ? null : ($isSol ? route('review.opportunity', ['kind' => 'upcoming', 'id' => $on])
                                              : '/procurement/contract/' . rawurlencode($on));
        // An Opportunities entry (step 4): a short review, or context written as a role.
        if (($c['target_kind'] ?? '') === 'opportunity') {
            [$oKind, $oId] = array_pad(explode(':', (string) ($c['target_id'] ?? ''), 2), 2, '');
            $on = $oId;
            $onHref = \App\Custom\OpportunityPage::valid($oKind, $oId) ? \App\Custom\OpportunityPage::href($oKind, $oId) : null;
            $what = !empty($v['role']) ? 'Context, written as ' . ($v['role'] === 'agency' ? 'agency staff (unofficial)' : $v['role']) : 'A short review';
        }
        // A trusted volunteer's correction or note was published at once (owner,
        // 2026-10-08): say so, and what a spot check found, if one looked.
        $statusLabel = $statusLabels[$c['status']] ?? [$c['status'], 'db-badge-neutral'];
        if (!empty($c['trusted']) && $c['status'] === 'accepted')
            $statusLabel = ['Published (trusted)', 'db-badge-success'];
        $check = ['passed' => 'spot check passed', 'failed' => 'spot check: overturned'][$c['check_result'] ?? ''] ?? null;
        $rows[] = $c + ['on' => $on, 'on_href' => $onHref, 'on_label' => $isSol ? 'Solicitation ' : '', 'what' => $what, 'status_label' => $statusLabel, 'check' => $check,
                        'sent' => \App\Custom\DateText::date((string) ($c['created_at'] ?? '')) ?? ''];
    }
@endphp
<x-db.workspace section="contributions" width="960px">
        {{-- The Workspace row's name for it, and no eyebrow (design review 2026-12-03, m1/m2). --}}
        <h1 class="db-my-welcome">Contributions</h1>
        <p class="db-page-lead">What you sent, and where each one stands. Only you see the ones still waiting.</p>
        {{-- All of it in counts (re-review 2026-12-04, N8): the Feed's rail prints the same line. --}}
        @if (!empty($totals))<p class="mb-0"><strong>{{ implode(' · ', $totals) }}</strong></p>@endif

        {{-- Nothing sent yet, and every list read (none failed): the ContributionsEmpty board (design
             review 2026-12-03, M12): one message and the four ways to contribute, never four "None yet" boxes. --}}
        @php
            $nothingYet = $reports === [] && $siteComments === []
                && (!$volunteer || ($contributions === [] && $answers === []));
            $ways = [
                ['Tell us how to improve a page', 'Every page ends with “How can we improve this page?”. Report something wrong or suggest something better.', 'How it works', route('help')],
                ['Answer a question on a project site', 'Projects publish questions they want help with. Your answer and any comments on it show here.', 'Browse open questions', route('my.tasks', ['show' => 'open'])],
                ['Add to a contract entry', 'On an opportunity or contract, choose “Add to this entry” to add a note or a correction.', 'See opportunities', route('review.opportunities')],
                ['Answer in a project’s work queue', 'Members of a project answer its queues: checking a match, a figure or a classification.', 'See the projects', route('sites')],
            ];
        @endphp
        @if ($nothingYet)
        <div id="reports" class="db-card mt-4"><div class="db-card-body">
            <h2 class="mb-1" style="font-size: var(--db-text-xl);">You haven&rsquo;t sent anything yet</h2>
            <p class="text-muted mb-0">When you suggest a fix, answer a question or add a note, it shows here with where it stands:
                waiting, accepted, or sent back with a note. Only you can see this list.</p>
        </div></div>
        <h2 class="mt-4 mb-2" style="font-size: var(--db-text-lg);">Four ways to contribute</h2>
        <div class="row g-3">
            @foreach ($ways as [$wTitle, $wText, $wLink, $wHref])
                <div class="col-sm-6">
                    <div class="db-card h-100"><div class="db-card-body">
                        <div class="db-card-title">{{ $wTitle }}</div>
                        <p class="text-muted mb-2">{{ $wText }}</p>
                        <a href="{{ $wHref }}">{{ $wLink }} <i class="bi bi-arrow-right" aria-hidden="true"></i></a>
                    </div></div>
                </div>
            @endforeach
        </div>
        <p class="text-muted mt-3 mb-0">Turn on public credit in <a href="{{ route('my.about') }}">About Me</a> if you want your name
            shown on what is accepted. It is off unless you choose it.</p>
        @else
        {{-- Problems reported with a page ("Report a problem with this page", routers/page_reports.py
             `mine`): private, only this person and the reviewers see them. --}}
        @php
            $reportBadge = [
                'pending' => 'db-badge-neutral', 'fixed' => 'db-badge-success', 'not-a-problem' => 'db-badge-warning',
                'spam' => 'db-badge-neutral', 'kept' => 'db-badge-info', 'not-useful' => 'db-badge-neutral',
            ];
        @endphp
        <h2 id="reports" class="mt-4 mb-1" style="font-size: var(--db-text-xl);">Your suggestions and reports</h2>
        <p class="db-my-muted mb-0">From &ldquo;How can we improve this page?&rdquo; at the foot of every page. Private: only you and
            the reviewers for that part of Databook see them. We email you when one is fixed.</p>
        @if ($reports === null)
            <div class="db-alert db-alert-warning mt-2" role="alert"><i class="bi bi-exclamation-triangle" aria-hidden="true"></i> Your reports could not be loaded just now. Please try again shortly.</div>
        @elseif (!$reports)
            <div class="db-card mt-2"><div class="db-card-body"><p class="mb-0 text-muted">None yet. When something on a page looks wrong or could be better, choose &ldquo;How can we improve this page?&rdquo; at its foot.</p></div></div>
        @else
            <div class="table-responsive mt-2">
                <table class="db-table">
                    <thead><tr><th>Sent</th><th>Page and what it is about</th><th>Your report</th><th>Status</th></tr></thead>
                    <tbody>
                    @foreach ($reports as $r)
                        <tr>
                            <td class="text-nowrap">{{ \App\Custom\DateText::date((string) $r['submitted_at']) }}</td>
                            <td><a href="{{ str_starts_with((string) $r['page_path'], '/') ? $r['page_path'] : '/' }}" class="db-mono">{{ $r['page_path'] }}</a>
                                <div class="small text-muted">{{ $r['about'] }}</div></td>
                            <td>@if ($r['category_label'])<div class="small text-muted">{{ $r['category_label'] }}</div>@endif
                                <div style="white-space: pre-line;">{{ $r['message'] }}</div></td>
                            <td><span class="db-badge {{ $reportBadge[$r['status']] ?? 'db-badge-neutral' }}">{{ $r['status_label'] }}</span>
                                @if ($r['decision_note'])<div class="small text-muted">{{ $r['decision_note'] }}</div>@endif
                                <div class="small text-muted">{{ $r['project_label'] }}</div></td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </div>
        @endif

        {{-- Answers and comments on project sites: shown at once; a reviewer may hide one. --}}
        <h2 class="mt-5 mb-1" style="font-size: var(--db-text-xl);">Your answers and comments on projects</h2>
        @if ($siteComments === null)
            <div class="db-alert db-alert-warning mt-2" role="alert"><i class="bi bi-exclamation-triangle" aria-hidden="true"></i> These could not be loaded just now. Please try again shortly.</div>
        @elseif (!$siteComments)
            <div class="db-card mt-2"><div class="db-card-body"><p class="mb-0 text-muted">None yet. Answer a question on a project&rsquo;s Questions page.</p></div></div>
        @else
            <div class="table-responsive mt-2">
                <table class="db-table">
                    <thead><tr><th>Sent</th><th>On</th><th>What you wrote</th><th>Status</th><th>Led to</th></tr></thead>
                    <tbody>
                    @foreach ($siteComments as $sc)
                        @php
                            $scQ = $sc['target_kind'] === 'question' ? (int) ($sc['question_number'] ?? 0) : 0;
                            $scHref = $sc['target_kind'] === 'question'
                                ? ($scQ > 0 ? route('project-site.question', ['project' => $sc['project'], 'number' => $scQ])
                                            : route('project-site.questions', ['project' => $sc['project']]))
                                : route('project-site.document', ['project' => $sc['project'], 'doc' => $sc['target_id']]) . '#comments';
                        @endphp
                        <tr>
                            <td class="text-nowrap">{{ \App\Custom\DateText::date((string) $sc['created_at']) }}</td>
                            <td><a href="{{ $scHref }}">{{ $sc['project'] }}{{ $scQ > 0 ? ' · Q' . $scQ : '' }}</a> &middot; {{ $sc['target_kind'] === 'question' ? 'answer' : 'comment' }}</td>
                            <td><div class="small" style="white-space: pre-line;">{{ $sc['body'] }}</div></td>
                            <td>@if ($sc['status'] === 'hidden')<span class="db-badge db-badge-warning">Hidden by a reviewer</span>@elseif ($sc['status'] === 'team')<span class="db-badge db-badge-info">Sent privately to the project team</span>@else<span class="db-badge db-badge-success">Published</span>@endif</td>
                            {{-- The tasks this answer led to, as the api's one read rule lets this person see them
                                 (docs/CONTRIBUTION-LOOP-PLAN.md §4). --}}
                            <td class="small">
                                @forelse (is_array($sc['led_to'] ?? null) ? $sc['led_to'] : [] as $t)
                                    <div class="text-nowrap"><a href="{{ route('project-site.task', ['project' => $t['project'], 'number' => (int) $t['number']]) }}" title="{{ $t['title'] ?? '' }}">T{{ (int) $t['number'] }}</a>
                                        <span class="text-muted">{{ $t['status_label'] ?? '' }}</span></div>
                                @empty
                                    <span class="text-muted">&mdash;</span>
                                @endforelse
                            </td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </div>
        @endif
        {{-- A volunteer's own work (workspace:volunteer's rule, RequireWorkspaceRole::holds): the api
             serves these lists only to a volunteer, so nobody else is shown an error for them. --}}
        @if ($volunteer)
        <h2 class="mt-5 mb-1" style="font-size: var(--db-text-xl);">Your notes and corrections on contracts</h2>
        <p class="db-my-muted mb-0">Contribute from any entry in <a href="{{ route('review.opportunities') }}">Opportunities</a>, with its
            "Add to this entry".</p>
        @if ($contributions === null)
            <div class="db-alert db-alert-warning mt-3" role="alert"><i class="bi bi-exclamation-triangle" aria-hidden="true"></i> Your contributions could not be loaded just now. Please try again shortly.</div>
        @elseif (!$rows)
            <div class="db-card mt-3"><div class="db-card-body"><p class="mb-0 text-muted">Nothing yet. Open any entry in <a href="{{ route('review.opportunities') }}">Opportunities</a> and choose &ldquo;Add to this entry&rdquo;.</p></div></div>
        @else
            <div class="table-responsive mt-3">
                <table class="db-table">
                    <thead><tr><th>Sent</th><th>On</th><th>Contribution</th><th>Status</th></tr></thead>
                    <tbody>
                    @foreach ($rows as $r)
                        <tr>
                            <td class="text-nowrap">{{ $r['sent'] }}</td>
                            <td class="db-mono">{{ $r['on_label'] }}@if ($r['on_href'])<a href="{{ $r['on_href'] }}">{{ $r['on'] }}</a>@else&mdash;@endif</td>
                            <td>{{ $r['what'] }}
                                @if ($r['body'])<div class="text-muted small" style="white-space: pre-line;">{{ $r['body'] }}</div>@endif
                                @if ($r['source_url'])<x-db.volunteer-source :href="$r['source_url']" />@endif
                            </td>
                            <td><span class="db-badge {{ $r['status_label'][1] }}">{{ $r['status_label'][0] }}</span>
                                @if ($r['check'])<div class="small text-muted">{{ $r['check'] }}</div>@endif
                            </td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </div>
        @endif

        {{-- Answers to data tasks (docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.2-3.4). --}}
        @php
            $answerLabels = [
                'pending'  => ['Waiting for a moderator', 'db-badge-neutral'],
                'accepted' => ['Accepted', 'db-badge-success'],
                'rejected' => ['Not accepted', 'db-badge-warning'],
                'counted'  => ['Counted (trusted)', 'db-badge-success'],
            ];
            $checkLabels = ['passed' => 'spot check passed', 'failed' => 'spot check: overturned'];
        @endphp
        <h2 class="mt-5 mb-1" style="font-size: var(--db-text-xl);">Your answers in work queues</h2>
        @if ($answers === null)
            <div class="db-alert db-alert-warning mt-2" role="alert"><i class="bi bi-exclamation-triangle" aria-hidden="true"></i> Your answers could not be loaded just now. Please try again shortly.</div>
        @elseif (!$answers)
            <div class="db-card mt-2"><div class="db-card-body"><p class="mb-0 text-muted">No answers yet. Your work queues are under <a href="{{ route('my.tasks', ['show' => 'open']) }}">Tasks</a>.</p></div></div>
        @else
            <div class="table-responsive mt-2">
                <table class="db-table">
                    <thead><tr><th>Sent</th><th>Work queue</th><th>Your answer</th><th>Status</th></tr></thead>
                    <tbody>
                    @foreach ($answers as $a)
                        @php
                            $al = $answerLabels[$a['status']] ?? [$a['status'], 'db-badge-neutral'];
                            $ck = $checkLabels[$a['check_result'] ?? ''] ?? null;
                        @endphp
                        <tr>
                            <td class="text-nowrap">{{ \App\Custom\DateText::date((string) $a['created_at']) }}</td>
                            <td><span class="db-mono">{{ $a['queue'] }}</span> &middot; {{ $a['item_id'] }}</td>
                            <td>{{ $a['verb'] }}@if (($a['value'] ?? null) !== null) &rarr; {{ $a['value'] }}@endif
                                @if ($a['note'])<div class="text-muted small">{{ $a['note'] }}</div>@endif
                            </td>
                            <td><span class="db-badge {{ $al[1] }}">{{ $al[0] }}</span>
                                @if ($ck)<div class="small text-muted">{{ $ck }}</div>@endif
                            </td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </div>
        @endif

        @endif
        @endif
</x-db.workspace>
@endsection
