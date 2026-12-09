{{-- In-site task notices (docs/SITE-TASKS-PLAN.md PR 5; docs/CONTRIBUTION-LOOP-PLAN.md §4;
     SiteTasks::notices): how many open tasks are assigned to this reader, and, from the one
     notice store, each task made from their answers or a question they answered, and each
     Done or Dropped, that they have not opened since. Nothing when tasks are off, signed out,
     or the api could not say. A task's title and note are escaped. Included with: site, notices. --}}
@if(!empty($notices) && (($notices['assigned'] ?? 0) > 0 || !empty($notices['done']) || !empty($notices['made']) || !empty($notices['moved']) || !empty($notices['resolved']) || !empty($notices['suggested'])))
    <div class="ps-task-notices" role="status">
        @if(($notices['assigned'] ?? 0) > 0)
            <p class="mb-1"><x-db.icon name="check2-square" />
                <a href="{{ route('project-site.tasks', ['project' => $site['slug'], 'mine' => 1]) }}">{{ $notices['assigned'] }} {{ \Illuminate\Support\Str::plural('task', $notices['assigned']) }} assigned to you</a></p>
        @endif
        @foreach(($notices['made'] ?? []) as $m)
            <p class="mb-1"><x-db.icon name="plus-square" />
                <a href="{{ route('project-site.task', ['project' => $site['slug'], 'number' => (int) $m['number']]) }}">{{ $m['ref'] }}</a>
                was made {{ ($m['reason'] ?? '') === 'answer' ? 'from your answer' : 'from a question you answered' }}:
                {{ $m['title'] }} <span class="ps-muted">({{ $m['status_label'] ?? '' }}, from {{ $m['from_line'] ?? ($m['source']['label'] ?? 'a question') }})</span></p>
        @endforeach
        {{-- A question a task of theirs waits on moved (QUESTIONS-ANSWER-FLOW-PLAN §4.6): they decide what the task does next. --}}
        @foreach(($notices['moved'] ?? []) as $m)
            <p class="mb-1"><x-db.icon name="arrow-right-circle" />
                <a href="{{ route('project-site.question', ['project' => $site['slug'], 'number' => (int) $m['question']]) }}">Q{{ (int) $m['question'] }}</a>
                {{ ($m['move'] ?? '') === 'resolved' ? 'was resolved' : 'has its first answer' }}:
                <a href="{{ route('project-site.task', ['project' => $site['slug'], 'number' => (int) $m['number']]) }}">{{ $m['ref'] }}</a> waits on it.
                <span class="ps-muted">{{ $m['title'] }} ({{ $m['status_label'] ?? '' }})</span></p>
        @endforeach
        @foreach(($notices['suggested'] ?? []) as $g)
            <p class="mb-1"><x-db.icon name="person-check" />
                Someone you suggested answered <a href="{{ route('project-site.question', ['project' => $site['slug'], 'number' => (int) $g['question']]) }}">Q{{ (int) $g['question'] }}</a>. Thank you.</p>
        @endforeach
        @foreach(($notices['resolved'] ?? []) as $r)
            <p class="mb-1"><x-db.icon name="check2-all" />
                <a href="{{ route('project-site.question', ['project' => $site['slug'], 'number' => (int) $r['question']]) }}">Q{{ (int) $r['question'] }}</a>,
                which you answered, is resolved: {{ \Illuminate\Support\Str::limit($r['text'] ?? '', 200) }}</p>
        @endforeach
        @foreach(($notices['done'] ?? []) as $d)
            <p class="mb-1"><x-db.icon name="check2-circle" />
                <a href="{{ route('project-site.task', ['project' => $site['slug'], 'number' => (int) $d['number']]) }}">{{ $d['ref'] }} is {{ $d['status_label'] }}</a>:
                {{ $d['title'] }}@if(!empty($d['note'])) — {{ \Illuminate\Support\Str::limit($d['note'], 200) }}@endif
                <span class="ps-muted">(from {{ $d['from_line'] ?? ($d['source']['label'] ?? 'a question') }}, which you answered)</span></p>
        @endforeach
    </div>
@endif
