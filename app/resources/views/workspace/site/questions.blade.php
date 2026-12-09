@extends('layouts.workspace')

@section('content')
{{-- The site's QUESTIONS (decision 40): one row each, placed in a document's section.
     A retired question keeps its number and is listed under "Retired". --}}
<x-db.workspace :section="$project">
    @include('workspace.site._head')
    @php
        $titles = collect($c['documents'])->mapWithKeys(fn ($d) => [$d['slug'] => $d['title'] ?? $d['slug']]);
        $groups = collect($c['config']['project']['groups'] ?? [])->mapWithKeys(fn ($g) => is_array($g) ? [$g['key'] => $g['label']] : []);
        $show = request('show', 'current');
        $all = collect($c['questions'])->sortBy('number');
        $rows = $show === 'retired' ? $all->where('status', 'retired') : $all->where('status', '!=', 'retired');
        $audience = ['public' => 'Anyone signed in', 'members' => 'Members'];
        $addressees = collect($c['config']['addressees'] ?? []);
        $people = $c['addressee_people'] ?? [];
        $toNames = fn ($q) => collect(preg_split('/[\s,]+/', (string) ($q['to'] ?? '')))->filter()->map(fn ($k) => $addressees[$k]['name'] ?? $k)->join(', ');
    @endphp
    <div class="d-flex flex-wrap align-items-center gap-2 mb-3">
        <a href="{{ route('my.project.site.question.new', ['project' => $project]) }}" class="db-btn db-btn-primary"><x-db.icon name="plus-lg" /> New question</a>
        <span class="ps-muted ms-auto">
            @if ($show === 'retired')<a href="{{ route('my.project.site', ['project' => $project, 'tab' => 'questions']) }}">Current questions</a>
            @else<a href="{{ route('my.project.site', ['project' => $project, 'tab' => 'questions', 'show' => 'retired']) }}">Retired ({{ $all->where('status', 'retired')->count() }})</a>@endif
        </span>
    </div>
    @if ($rows->isEmpty())
        <p class="db-ws-hub-intro">No questions here.</p>
    @else
    <x-db.table-wrap>
        <table class="table db-table">
            {{-- Answers, suggestions (sent · joined · answered) and the tasks waiting on each (QUESTIONS-ANSWER-FLOW-PLAN §2 J5). --}}
            @php $ov = $overview['questions'] ?? []; @endphp
            <thead><tr><th scope="col">#</th><th scope="col">Question</th><th scope="col">Where</th><th scope="col">Who answers</th><th scope="col">Asked of</th>
                @if ($overview)<th scope="col">Answers</th><th scope="col">Suggested</th><th scope="col">Tasks waiting</th>@endif
                <th scope="col">Status</th></tr></thead>
            <tbody>
            @foreach ($rows as $q)
                <tr>
                    <td class="text-nowrap">Q{{ $q['number'] }}</td>
                    <td>
                        @if ($q['status'] === 'retired')
                            <code>{{ $q['slug'] }}</code>
                        @else
                            <a href="{{ route('my.project.site.question', ['project' => $project, 'slug' => $q['slug']]) }}" class="fw-semibold">{{ \Illuminate\Support\Str::limit(strip_tags($q['body_md'] ?? ''), 140) }}</a>
                            <div class="ps-muted small">{{ $groups[$q['group']] ?? $q['group'] }}</div>
                        @endif
                    </td>
                    <td>{{ $q['doc_slug'] ? ($titles[$q['doc_slug']] ?? $q['doc_slug']) : '—' }}</td>
                    <td>{{ $audience[$q['audience'] ?? ''] ?? '' }}</td>
                    <td>{{ $toNames($q) ?: '—' }}</td>
                    @if ($overview)
                        @php
                            $o = $ov[$q['slug']] ?? null;
                            $sg = $o['suggestions'] ?? [];
                            $sent = ($sg['sent'] ?? 0) + ($sg['joined'] ?? 0) + ($sg['answered'] ?? 0);
                        @endphp
                        <td class="text-nowrap"><a href="{{ route('project-site.question', ['project' => $project, 'number' => (int) $q['number']]) }}">{{ (int) ($o['answers'] ?? 0) }}</a></td>
                        <td class="text-nowrap small">@if ($sent || !empty($sg)){{ $sent }} sent · {{ ($sg['joined'] ?? 0) + ($sg['answered'] ?? 0) }} joined · {{ $sg['answered'] ?? 0 }} answered @if (!empty($sg['queued']))<br><span class="ps-muted">{{ $sg['queued'] }} waiting for your OK</span>@endif @else — @endif</td>
                        <td class="small">@forelse ($o['waiting_tasks'] ?? [] as $t)<a href="{{ route('project-site.task', ['project' => $project, 'number' => (int) $t['number']]) }}">T{{ (int) $t['number'] }}</a> <span class="ps-muted">{{ $t['status_label'] }}</span>{{ $loop->last ? '' : ', ' }}@empty — @endforelse</td>
                    @endif
                    <td>@include('workspace.site._status', ['s' => $q['status']])@if ($overview && !empty($o['resolution']))<div class="ps-muted small">Resolved: {{ \Illuminate\Support\Str::limit($o['resolution'], 60) }}</div>@endif</td>
                </tr>
            @endforeach
            </tbody>
        </table>
    </x-db.table-wrap>
    @endif

    {{-- Suggestions waiting on a manager (a City address, C4) or held (QUESTIONS-ANSWER-FLOW-PLAN §6): the
         address while it is kept, the note, who suggested; approve or revoke. The reason a held one is held
         is shown here only, never to the person who suggested it. --}}
    @if (!empty($overview['waiting']))
    @php
        $why = ['cap_address_question' => 'already suggested for this question', 'weekly' => 'waits for this week’s email to the address',
                'project_cap' => 'the project reached 30 emails today', 'self' => 'their own address', 'optout' => 'the address asked for no suggestions',
                'stopped' => 'the address stopped this project’s emails', 'send_failed' => 'sending failed three times', 'not_public' => 'the question is no longer public'];
    @endphp
    <section class="mt-4" id="suggestions" aria-labelledby="sugg-h">
        <h2 class="h5" id="sugg-h">Suggestions waiting</h2>
        <x-db.table-wrap>
            <table class="table db-table">
                <thead><tr><th scope="col">Question</th><th scope="col">To</th><th scope="col">From</th><th scope="col">Note</th><th scope="col">State</th><th scope="col"><span class="visually-hidden">Decide</span></th></tr></thead>
                <tbody>
                @foreach ($overview['waiting'] as $w)
                    <tr>
                        <td class="text-nowrap">Q{{ (int) $w['question'] }}</td>
                        <td>{{ $w['email'] ?? '(address cleared)' }}@if (!empty($w['name']))<div class="ps-muted small">{{ $w['name'] }}</div>@endif</td>
                        <td class="small">{{ $w['by'] }}</td>
                        <td class="small">{{ $w['note'] ?? '' }}</td>
                        <td class="small">@if ($w['state'] === 'queued')<x-db.badge tone="warning">A City address: needs your OK</x-db.badge>@else Held: {{ $why[$w['held_reason']] ?? $w['held_reason'] }}@endif</td>
                        <td class="text-nowrap">
                            @if ($w['state'] === 'queued')
                                <form method="post" action="{{ route('my.project.site.recommendation', ['project' => $project, 'id' => (int) $w['id'], 'action' => 'approve']) }}" class="d-inline">@csrf
                                    <button type="submit" class="db-btn db-btn-primary db-btn-sm">Approve</button></form>
                            @endif
                            <form method="post" action="{{ route('my.project.site.recommendation', ['project' => $project, 'id' => (int) $w['id'], 'action' => 'revoke']) }}" class="d-inline">@csrf
                                <button type="submit" class="db-btn db-btn-ghost db-btn-sm">Revoke</button></form>
                        </td>
                    </tr>
                @endforeach
                </tbody>
            </table>
        </x-db.table-wrap>
    </section>
    @endif

    {{-- Held replies to suggestion emails (QUESTIONS-ANSWER-FLOW-PLAN §10.3–10.4): never posted on their own.
         A forwarded one shows the chain: who we wrote to, and who answered from their reply address. --}}
    @if (!empty($overview['replies']))
    @php
        $rwhy = ['forwarded' => 'forwarded: not from the person we wrote to', 'dmarc' => 'the sender could not be verified',
                 'expired' => 'after its 30 days', 'not_public' => 'the question is no longer public', 'limit' => 'over the daily limit',
                 'suspended' => 'the sender is suspended here', 'unknown' => 'not a reply address we sent', 'revoked' => 'the suggestion was withdrawn',
                 'no_person' => 'the account for this address is closed or shared, so it cannot be credited'];
    @endphp
    <section class="mt-4" id="replies" aria-labelledby="replies-h">
        <h2 class="h5" id="replies-h">Replies waiting</h2>
        @foreach ($overview['replies'] as $r)
            <div class="db-card mb-2 p-3">
                {{-- Unverified whatever the reason it is held (review 2026-11-20 L4): approving posts it under `from`. --}}
                @php $unverified = ($r['verified'] ?? true) === false && $r['reason'] !== 'dmarc'; @endphp
                <p class="small ps-muted mb-1">Q{{ (int) ($r['question'] ?? 0) }} · from {{ $r['from'] }}@if (!empty($r['wrote_to']) && $r['wrote_to'] !== $r['from']), on the reply address we sent {{ $r['wrote_to'] }}@endif · {{ $rwhy[$r['reason']] ?? $r['reason'] }}@if ($unverified) · {{ $rwhy['dmarc'] }}@endif</p>
                <p class="mb-2" style="white-space: pre-line">{{ $r['answer'] ?? '(nothing left once the quote was cut)' }}</p>
                {{-- Owner, 2026-11-20 (review L4): not from the person we wrote to AND unverified = decline only (the api refuses too). --}}
                @if (empty($r['approvable']))
                    <p class="small ps-muted mb-2">It cannot be posted: it was not sent by the person we wrote to, and its sender could not be verified. It can only be declined.</p>
                @elseif (!empty($r['answer']) && ($r['question'] ?? null))
                    <form method="post" action="{{ route('my.project.site.reply', ['project' => $project, 'id' => (int) $r['id'], 'action' => 'approve']) }}" class="d-inline">@csrf
                        <button type="submit" class="db-btn db-btn-primary db-btn-sm">Post it as their answer</button></form>
                @endif
                <form method="post" action="{{ route('my.project.site.reply', ['project' => $project, 'id' => (int) $r['id'], 'action' => 'decline']) }}" class="d-inline">@csrf
                    <button type="submit" class="db-btn db-btn-ghost db-btn-sm">Decline</button></form>
            </div>
        @endforeach
    </section>
    @endif

    {{-- Invite to answer (decision 46) stays with the questions: a manager's. Who they wait on,
         and their addresses, are Settings › Questions (a Project admin's). --}}
    @php $invitable = $addressees->filter(fn ($a, $k) => !empty($people[$k]) && ($waitingCount[$k] ?? 0) > 0); @endphp
    @if ($invitable->isNotEmpty() || \App\Custom\WorkspaceProjects::projectAdmin($me ?? null, $project))
    <section class="mt-4" aria-labelledby="invite-h">
        <h2 class="h5" id="invite-h">Invite to answer</h2>
        @if (\App\Custom\WorkspaceProjects::projectAdmin($me ?? null, $project))
            <p class="ps-muted small">Who questions wait on, and their email addresses, are in <a href="{{ route('my.project.site.settings', ['project' => $project]) }}#questions">Settings › Questions</a>.</p>
        @endif
        @if ($invitable->isNotEmpty())
            <p class="ps-muted small">Emails each person listed: someone without an account gets an invitation that names the project
                and the questions waiting (sign-up is their name and the terms, once); someone with one gets a sign-in link to them.
                </p>
            <div class="d-flex flex-wrap gap-2">
                @foreach ($invitable as $k => $a)
                    @php $ask = 'Email ' . count($people[$k]) . ' ' . (count($people[$k]) === 1 ? 'person' : 'people') . ' about the ' . $waitingCount[$k] . ' ' . ($waitingCount[$k] === 1 ? 'question' : 'questions') . ' waiting on ' . ($a['name'] ?? $k) . '?'; @endphp
                    <form method="post" action="{{ route('my.project.site.addressee.invite', ['project' => $project, 'key' => $k]) }}"
                          onsubmit="return confirm({{ \Illuminate\Support\Js::from($ask) }});">
                        @csrf
                        <button type="submit" class="db-btn db-btn-ghost"><x-db.icon name="envelope" /> {{ $a['name'] ?? $k }} ({{ count($people[$k]) }})</button>
                    </form>
                @endforeach
            </div>
        @endif
    </section>
    @endif
</x-db.workspace>
@endsection
