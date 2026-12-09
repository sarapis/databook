@extends('layouts.workspace')

@section('content')
{{-- One project's YOUR WORK (WorkspaceHub::project, owner 2026-10-08; split from its site's
     management 2026-10-28, docs/ONE-MENU-PLAN.md §3): its tasks in a table with their status,
     filtered by status; the default view is Active. The
     rows come from App\Custom\WorkspaceNav, the same model as the menu. A count that
     could not be read is null and shows nothing, never "0". --}}
@php
    $tabs = ['active' => 'Active', 'done' => 'Done', 'all' => 'All'];
    $statusLabel = \App\Custom\WorkspaceNav::STATUSES;
@endphp
<x-db.workspace :section="$project['key']">
    {{-- One heading for every page of a project (design review 2026-12-03, m10/m19): the trail, then the project's
         name; Manage site, Members and Moderation say the same. --}}
    <div class="db-eyebrow"><a href="{{ route('my.tasks') }}">Tasks</a> / {{ $project['label'] }} / Your work</div>
    <h1 class="mb-1">{{ $project['label'] }}</h1>
    <p class="db-ws-hub-intro">{{ $project['intro'] }}</p>

    @if ($siteUrl || ($canEditSite ?? false))
        <p class="d-flex flex-wrap gap-2 mb-3">
            @if ($siteUrl)<a href="{{ $siteUrl }}" class="db-btn db-btn-ghost db-btn-sm"><x-db.icon name="window" /> View site</a>@endif
            {{-- Its managers manage the site apart (Manage site, ProjectSiteAdmin; docs/ONE-MENU-PLAN.md §3). --}}
            @if ($canEditSite ?? false)<a href="{{ route('my.project.site.home', ['project' => $project['slug']]) }}" class="db-btn db-btn-ghost db-btn-sm"><x-db.icon name="pencil-square" /> Manage site</a>@endif
        </p>
    @endif

    @if (session('siteNotice'))
        <x-db.alert tone="success" class="mb-3">{{ session('siteNotice') }}</x-db.alert>
    @endif
    @if (session('siteError'))
        <x-db.alert tone="danger" class="mb-3">{{ session('siteError') }}</x-db.alert>
    @endif

    @if (isset($join) && !$join['member'])
        {{-- Becoming a Member (docs/ACCESS-MODEL-PLAN.md D7): the project's own policy decides how. --}}
        <div class="db-card mb-3" style="max-width: 44rem;">
            @if ($join['pending'])
                <p class="mb-0"><strong>Your request to join is waiting</strong> for one of this project's Managers.</p>
            @elseif ($join['policy'] === 'invite')
                <p class="mb-0"><strong>This project takes new members by invitation.</strong> Anyone signed in may still
                    contribute where it is open, and follow its updates.</p>
            @else
                <p class="mb-2"><strong>Work on this project's tasks.</strong> Members work its tasks, closed ones too.
                    @if ($join['policy'] === 'request') A Manager of the project approves each request. @endif</p>
                <form method="post" action="{{ route('my.project.join', ['project' => $project['slug']]) }}">
                    @csrf
                    @if ($join['policy'] === 'request')
                        <label class="form-label small fw-semibold" for="join-note">A note for its Managers <span class="text-muted fw-normal">(optional)</span></label>
                        <textarea class="form-control mb-2" id="join-note" name="note" rows="2" maxlength="1000"></textarea>
                    @endif
                    <div class="form-check mb-2">
                        <input class="form-check-input" type="checkbox" name="release" value="1" id="join-release" required>
                        <label class="form-check-label small" for="join-release">I accept the
                            <a href="{{ route('my.volunteer') }}">contributor release</a>.</label>
                    </div>
                    <button type="submit" class="db-btn db-btn-primary db-btn-sm">{{ $join['policy'] === 'open' ? 'Join as a member' : 'Ask to join' }}</button>
                </form>
            @endif
        </div>
    @endif

    @if (!empty($project['site_only']))
        {{-- A project listed for its site alone (WorkspaceNav::projects): no task is open
             to this person, so there is nothing to filter. --}}
        <p class="db-ws-hub-intro">No work queues in this project are open to you. Its work happens on its site: read it, answer its questions and comment there.</p>
    @else
    {{-- The same tabs as Tasks' (design review m10), not a second style of pill. --}}
    <x-db.tabs :scroll="true" class="mb-3" aria-label="Filter work queues by status">
        @foreach ($tabs as $key => $label)
            <x-db.tab :href="route('my.project', ['project' => $project['slug']] + ($key === 'active' ? [] : ['status' => $key]))" :active="$status === $key" :aria-current="$status === $key ? 'page' : null">{{ $label }} <span class="db-tab-count">{{ number_format($counts[$key]) }}</span></x-db.tab>
        @endforeach
    </x-db.tabs>

    @if (!$rows)
        <p class="db-ws-hub-intro">No {{ strtolower($tabs[$status]) }} work queues in this project.</p>
    @else
        <x-db.table-wrap>
            <table class="table db-table db-ws-task-table">
                <thead><tr><th scope="col">Work queue</th><th scope="col">Status</th><th scope="col" class="text-end">Waiting</th><th scope="col">What it is for</th></tr></thead>
                <tbody>
                    @foreach ($rows as $t)
                        <tr>
                            <td><a href="{{ $t['href'] }}" class="fw-semibold">{{ $t['label'] }}</a></td>
                            <td><span class="db-ws-status is-{{ $t['status'] }}">{{ $statusLabel[$t['status']] }}</span></td>
                            {{-- A queue with no count of waiting items (its work is runs or reviews, not items) says
                                 so, never a blank cell and never "0" (design review m10). --}}
                            <td class="text-end">@if ($t['count'] !== null){{ number_format($t['count']) }}@else<span class="db-my-muted" title="Not counted: open it to see its work">—</span>@endif</td>
                            <td>{{ $t['blurb'] }}</td>
                        </tr>
                    @endforeach
                </tbody>
            </table>
        </x-db.table-wrap>
        @if (collect($rows)->contains(fn ($t) => $t['count'] === null))
            <p class="db-my-muted small">— A queue with no count of waiting items: open it to see its work.</p>
        @endif
    @endif
    @endif
</x-db.workspace>
@endsection
