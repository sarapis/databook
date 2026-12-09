@extends('project-site.layout')
@section('ps-content')
<h1>Questions</h1>
<p class="db-page-lead">Every open question, by topic. Each sits beside the passage that raised it; its number never changes.
    Anyone signed in can answer a public question; answers show at once.</p>
@include('project-site._task-notices', ['notices' => $taskNotices ?? null])
{{-- Addressing (decision 45): who each question is waiting on, apart from who may read it. --}}
@php $qUrl = fn (array $q = []) => route('project-site.questions', ['project' => $site['slug']] + $q); @endphp
@if(!empty($waitingOn) || $waitingCount)
    <nav class="ps-q-filter d-flex flex-wrap align-items-center gap-2 mb-3" aria-label="Who the questions are for">
        <span class="ps-muted">Questions for:</span>
        <a href="{{ $qUrl() }}" class="db-btn db-btn-sm {{ $to === '' && $mine === null ? 'db-btn-primary' : 'db-btn-ghost' }}"@if($to === '' && $mine === null) aria-current="page"@endif>All</a>
        @if($waitingCount)
            <a href="{{ $qUrl(['waiting' => 1]) }}" class="db-btn db-btn-sm {{ $mine !== null ? 'db-btn-primary' : 'db-btn-ghost' }}"@if($mine !== null) aria-current="page"@endif>You ({{ $waitingCount }})</a>
        @endif
        @foreach($addressees as $key => $a)
            @if(!empty($waitingOn[$key]))
                <a href="{{ $qUrl(['to' => $key]) }}" class="db-btn db-btn-sm {{ $to === $key ? 'db-btn-primary' : 'db-btn-ghost' }}"@if($to === $key) aria-current="page"@endif title="{{ $a['describes'] ?? '' }}">{{ $a['name'] ?? $key }} ({{ $waitingOn[$key] }})</a>
            @endif
        @endforeach
    </nav>
@endif
@forelse($groups as $group => $qs)
    <h2 class="h5 mt-4">{{ $labels[$group] ?? ucfirst($group) }}</h2>
    @foreach($qs as $q)
        <div class="ps-q" id="q{{ $q['number'] }}">
            <div class="ps-q-head">
                {{-- The number opens the question's own page; the passage it sits beside is its section title. --}}
                <a href="{{ route('project-site.question', ['project' => $site['slug'], 'number' => (int) $q['number']]) }}" class="ps-q-num">Q{{ $q['number'] }}</a>
                <a href="{{ route('project-site.document', ['project' => $site['slug'], 'doc' => $q['doc']]) }}{{ !empty($q['section']) ? '#' . $q['section'] : '' }}" class="ps-muted">{{ $q['section_title'] ?? '' }}</a>
                @if(!empty($q['resolved']))<x-db.badge tone="success">Resolved</x-db.badge>@endif
                @if(!empty($q['to']) && is_array($q['to']))
                    <span class="ps-muted small">For {{ collect($q['to'])->map(fn ($k) => $addressees[$k]['name'] ?? $k)->join(', ') }}</span>
                @endif
                {{-- "Make a task" (docs/SITE-TASKS-PLAN.md): a manager, on a site with tasks on. --}}
                @if($tasksOn && !empty($site['viewer']['manager']))
                    <a href="{{ route('project-site.task.new', ['project' => $site['slug'], 'source' => 'question', 'ref' => 'Q' . $q['number']]) }}" class="ps-muted small ms-auto">Make a task</a>
                @endif
            </div>
            <div class="ps-q-body">{!! $q['body'] !!}</div>
            @if(!empty($q['resolution']['text']))<div class="ps-q-resolution-line small"><strong>Resolved:</strong> {{ $q['resolution']['text'] }}</div>@endif
            @if(!empty($q['why']))<div class="ps-q-why"><strong>Why asked:</strong> {!! $q['why'] !!}</div>@endif
            {{-- The tasks this question led to (docs/SITE-TASKS-PLAN.md PR 5), as this reader may see
                 them: linked signed in, a bare number and status signed out (CONTRIBUTION-LOOP-PLAN §3). --}}
            {{-- …and the tasks waiting on its answer, and the pages they change (QUESTIONS-ANSWER-FLOW-PLAN §2 J1). --}}
            @include('project-site._question-moves', ['site' => $site, 'compact' => true,
                'waiting' => $taskRefs['waiting'][$q['slug'] ?? ''] ?? [], 'tasks' => $taskRefs['questions'][$q['slug'] ?? ''] ?? [],
                'affects' => $taskRefs['affects'][$q['slug'] ?? ''] ?? [], 'linked' => $taskRefs['linked'] ?? false])
            @php $qslug = $q['slug'] ?? \Illuminate\Support\Str::after($q['id'] ?? '', ':'); @endphp
            {{-- Every question this viewer sees takes answers (phase 5): a members-only one is in the
                 list only for members, and its answers reach members only. --}}
            @if(($q['audience'] ?? '') !== 'public')
                <p class="ps-muted small mb-1"><x-db.badge tone="warning">Members only</x-db.badge> Only the project's members see this question and its answers.</p>
            @endif
            @include('project-site._comments', ['site' => $site, 'kind' => 'question', 'target' => $qslug,
                'items' => $answers[$qslug] ?? [], 'back' => \App\Custom\ProjectSites::url($site['slug'], 'questions#q' . $q['number']), 'me' => $me ?? null,
                'taskRefs' => $taskRefs ?? null, 'resolution' => $q['resolution'] ?? null, 'resolved' => !empty($q['resolved'])])
        </div>
    @endforeach
@empty
    <x-db.empty>{{ $to !== '' || $mine !== null ? 'Nothing is waiting here.' : 'No questions yet.' }}</x-db.empty>
@endforelse
@endsection
