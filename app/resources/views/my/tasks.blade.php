@extends('layouts.workspace')

@section('content')
{{-- /my/tasks, "Tasks" (docs/TASKS-PLAN.md §3; App\Http\Controllers\MyTasks): everything waiting on the person,
     each row through its source's own read. Board 2 (design review 2026-12-03, M10): a left rail (Show with its
     counts, Kinds, Project, then Your projects and Find more projects) beside a list of cards, each the task's own
     words and a line saying why it is yours; sorted longest waiting first. On a phone, Show is one select above
     the list and the rest of the rail follows it. "Questions referred to you" is what My Questions was. --}}
@php
    $tasksUrl = fn (array $q) => route('my.tasks', array_filter(array_merge(
        ['show' => $show, 'project' => $only ?: null, 'kind' => $kind ?: null, 'sort' => $sort !== 'waiting' ? $sort : null], $q)));
    $isList = $show !== 'referred' && $show !== 'sent';
@endphp
<x-db.workspace section="tasks" width="1120px">
    <h1 class="db-my-welcome">Tasks</h1>
    {{-- On a phone the rail's Show is this one select (re-review N9: seven tabs ran to ~974px behind a fade, Done and
         the referral lists off-screen), every list and its count in view at once. --}}
    <form method="get" action="{{ route('my.tasks') }}" class="db-tasks-showpick mb-3">
        @if ($only !== '')<input type="hidden" name="project" value="{{ $only }}">@endif
        <label for="tk-show" class="db-tasks-rail-title mb-0">Show</label>
        <select id="tk-show" name="show" class="form-select" onchange="this.form.submit()">
            @foreach (\App\Http\Controllers\MyTasks::SHOWS as $k => $l)
                <option value="{{ $k }}" @selected($show === $k)>{{ $l }}@if (is_int($counts[$k] ?? null)) ({{ number_format($counts[$k]) }})@endif</option>
            @endforeach
        </select>
        <noscript><button type="submit" class="db-btn db-btn-ghost db-btn-sm">Show</button></noscript>
    </form>

    <div class="db-tasks-layout">
        <aside class="db-tasks-rail" aria-label="Your tasks">
            <nav class="db-tasks-rail-show" aria-label="Show">
                <h2 class="db-tasks-rail-title">Show</h2>
                <ul class="db-tasks-rail-list">
                    @foreach (\App\Http\Controllers\MyTasks::SHOWS as $k => $l)
                        <li><a href="{{ route('my.tasks', array_filter(['show' => $k, 'project' => $only ?: null])) }}" class="{{ $show === $k ? 'is-current' : '' }}"@if ($show === $k) aria-current="true"@endif>{{ $k === 'open' ? 'Open to anyone' : $l }}@if (is_int($counts[$k] ?? null))<span class="db-tasks-rail-n">{{ number_format($counts[$k]) }}</span>@endif</a></li>
                    @endforeach
                </ul>
            </nav>
            @if ($isList && $kinds)
                <nav aria-label="Kinds">
                    <h2 class="db-tasks-rail-title">Kinds</h2>
                    <ul class="db-tasks-rail-list">
                        <li><a href="{{ $tasksUrl(['kind' => null]) }}" class="{{ $kind === '' ? 'is-current' : '' }}"@if ($kind === '') aria-current="true"@endif>Every kind</a></li>
                        @foreach ($kinds as $k => [$l, $n])
                            <li><a href="{{ $tasksUrl(['kind' => $k]) }}" class="{{ $kind === $k ? 'is-current' : '' }}"@if ($kind === $k) aria-current="true"@endif>{{ $l }}<span class="db-tasks-rail-n">{{ number_format($n) }}</span></a></li>
                        @endforeach
                    </ul>
                </nav>
            @endif
            @if ($isList && count($labels) > 1)
                <nav aria-label="Project">
                    <h2 class="db-tasks-rail-title">Project</h2>
                    <ul class="db-tasks-rail-list">
                        <li><a href="{{ $tasksUrl(['project' => null]) }}" class="{{ $only === '' ? 'is-current' : '' }}"@if ($only === '') aria-current="true"@endif>Every project</a></li>
                        @foreach ($labels as $slug => $label)
                            <li><a href="{{ $tasksUrl(['project' => $slug]) }}" class="{{ $only === $slug ? 'is-current' : '' }}"@if ($only === $slug) aria-current="true"@endif>{{ $label }}</a></li>
                        @endforeach
                    </ul>
                </nav>
            @endif

            {{-- Your projects (was /my/projects's cards): the person's role as the access model names it (Project admin,
                 Manager or Member; MyTasks::role), and the Managers' pages. --}}
            <section aria-labelledby="projects">
                <h2 class="db-tasks-rail-title" id="projects">Your projects</h2>
                @if ($projects)
                    <ul class="db-tasks-projects">
                        @foreach ($projects as $p)
                            @php
                                $mgr = $me && \App\Custom\WorkspaceProjects::manager($me, $p['slug']);
                                $role = \App\Http\Controllers\MyTasks::role($me, $p['slug']);
                            @endphp
                            <li>
                                <a class="db-tasks-project-name" href="{{ $p['href'] }}">{{ $p['label'] }}</a>
                                @if ($role)<x-db.badge tone="neutral">{{ $role }}</x-db.badge>@endif
                                @if (!empty($p['meta']))<span class="db-ws-hub-meta d-block">{{ $p['meta'] }}</span>@endif
                                @if ($mgr)
                                    <span class="db-tasks-project-links">
                                        <a href="{{ route('my.project.site.home', ['project' => $p['slug']]) }}">Manage site</a> ·
                                        <a href="{{ route('my.project.members', ['project' => $p['slug']]) }}">Members</a> ·
                                        <a href="{{ route('my.project.moderation', ['project' => $p['slug']]) }}">Moderation</a>
                                    </span>
                                @endif
                            </li>
                        @endforeach
                    </ul>
                @else
                    <p class="db-my-muted small">You are not part of a project yet.</p>
                @endif
                <p class="small mt-2 mb-0"><a href="{{ route('sites') }}">Find more projects</a></p>
            </section>
        </aside>

        <div class="db-tasks-main">
            @if (!$isList)
                @include('my._referred', ['questions' => $questions, 'referrals' => $referrals, 'part' => $show])
            @else
                @if ($unread)
                    <p class="db-my-muted small">Some of your tasks could not be loaded just now. Please try again shortly.</p>
                @elseif ($show === 'done' && ($doneUnread ?? false))
                    <p class="db-my-muted small">Your site tasks closed as done could not be loaded just now. Please try again shortly.</p>
                @endif
                @if ($rows)
                    <form method="get" action="{{ route('my.tasks') }}" class="db-tasks-sortbar">
                        <span class="db-my-muted small">{{ number_format(count($rows)) }} {{ count($rows) === 1 ? 'task' : 'tasks' }}</span>
                        @foreach (['show' => $show, 'project' => $only, 'kind' => $kind] as $hk => $hv)
                            @if ($hv !== '')<input type="hidden" name="{{ $hk }}" value="{{ $hv }}">@endif
                        @endforeach
                        <label for="tk-sort" class="small ms-auto">Sort</label>
                        <select id="tk-sort" name="sort" class="form-select form-select-sm w-auto" onchange="this.form.submit()">
                            @foreach (\App\Http\Controllers\MyTasks::SORTS as $sk => $sl)<option value="{{ $sk }}" @selected($sort === $sk)>{{ $sl }}</option>@endforeach
                        </select>
                        <noscript><button type="submit" class="db-btn db-btn-ghost db-btn-sm">Sort</button></noscript>
                    </form>
                    <ul class="db-tasks-cards">
                        @foreach ($rows as $r)
                            <li class="db-tasks-card">
                                <div class="db-tasks-card-body">
                                    <span class="db-tasks-card-kind">{{ $r['kind'] }} · {{ $r['site'] }}</span>
                                    <a class="db-tasks-card-title" href="{{ $r['href'] }}">{{ $r['label'] }}</a>
                                    <span class="db-tasks-card-why">{{ $r['why'] }}</span>
                                </div>
                                <a class="db-btn db-btn-ghost db-btn-sm db-tasks-card-action" href="{{ $r['href'] }}">{{ $r['action'] }}</a>
                            </li>
                        @endforeach
                    </ul>
                    @if ($show === 'done')
                        <p class="db-my-muted small">Done lists the questions referred to you that you answered, turned down or that were resolved, and your site tasks closed as done in the last 30 days.</p>
                    @endif
                @elseif (!$unread)
                    @if ($show === 'progress')
                        <p class="mb-2">Nothing you're working on is in progress{{ $only ? ' in ' . ($labels[$only] ?? $only) : '' }}.</p>
                        <p class="db-my-muted small">A site task shows here once it is In Progress or in Review.</p>
                    @elseif ($show === 'done')
                        <p class="mb-2">Nothing done yet{{ $only ? ' in ' . ($labels[$only] ?? $only) : '' }}.</p>
                        <p class="db-my-muted small">A question referred to you shows here once you answer it or it is resolved.</p>
                    @else
                        {{-- Empty: how something gets here (WORKSPACE-PLAN §5, the three cards). --}}
                        <p class="mb-2">{{ $show === 'open' ? 'No work queue has anything waiting' : 'Nothing is waiting on you' }}{{ $only ? ' in ' . ($labels[$only] ?? $only) : '' }}.</p>
                        <div class="db-ws-hub-grid mb-2">
                            <x-db.card :hoverable="true" :href="route('sites')" class="db-ws-hub-card">
                                <span class="db-card-title">Join a project</span>
                                <p class="db-ws-hub-blurb">Its open tasks and work queues show here.</p>
                            </x-db.card>
                            <x-db.card :hoverable="true" :href="route('sites')" class="db-ws-hub-card">
                                <span class="db-card-title">Answer a project's questions</span>
                                <p class="db-ws-hub-blurb">Every project site asks the public questions it needs answered.</p>
                            </x-db.card>
                            <x-db.card :hoverable="true" :href="route('my.about')" class="db-ws-hub-card">
                                <span class="db-card-title">Tell us what you know</span>
                                <p class="db-ws-hub-blurb">On About Me, so a project can ask you the right questions.</p>
                            </x-db.card>
                        </div>
                        <p class="db-my-muted small mb-4">When someone refers a question to you, it shows here too.</p>
                    @endif
                @endif
            @endif
        </div>
    </div>
</x-db.workspace>
@endsection
