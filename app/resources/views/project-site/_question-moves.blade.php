{{-- What answering a question moves (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §3.3, §4.1–4.2): the tasks
     that wait on its answer, the tasks made from it, and the public Databook pages those tasks will
     change (or changed). Tasks as this reader may see them (_task-refs: linked signed in, a bare
     number and status signed out); a page only if the api allowed it (sitetasks.affects), as a
     plain link any reader may open. Included with: site, waiting, tasks, affects, linked, compact. --}}
@php
    $waiting = $waiting ?? []; $tasks = $tasks ?? []; $affects = $affects ?? [];
    $compact = $compact ?? false;
@endphp
@if($waiting || $tasks || $affects)
    @if($compact)
        @if($waiting)
            <p class="ps-q-tasks small mb-1"><span class="ps-muted">Waiting on its answer:</span>
                @include('project-site._task-refs', ['refs' => $waiting, 'linked' => $linked])</p>
        @endif
        @if($tasks)
            <p class="ps-q-tasks small mb-1"><span class="ps-muted">Tasks from this question:</span>
                @include('project-site._task-refs', ['refs' => $tasks, 'linked' => $linked])</p>
        @endif
        @if($affects)
            <p class="ps-q-affects small mb-1"><span class="ps-muted">Affects:</span>
                @foreach($affects as $p)<a href="{{ $p['url'] }}">{{ $p['label'] }}</a>{{ $loop->last ? '' : ' · ' }}@endforeach</p>
        @endif
    @else
        {{-- One list (owner, 2026-11-16): each task by number, title and status, signed in or out
             (titles on public questions are public); linked to the task for a reader who may open it. --}}
        <section class="ps-q-moves" aria-labelledby="q-moves">
            <h2 class="h6" id="q-moves">Tasks related to this question</h2>
            @php $seen = []; @endphp
            <ul class="ps-q-task-list mb-1">
                @foreach(array_merge($waiting, $tasks) as $t)
                    @continue(isset($seen[(int) $t['number']]))
                    @php $seen[(int) $t['number']] = true; $waits = collect($waiting)->contains(fn ($w) => (int) $w['number'] === (int) $t['number']); @endphp
                    <li>@if($linked)<a href="{{ route('project-site.task', ['project' => $site['slug'], 'number' => (int) $t['number']]) }}">T{{ (int) $t['number'] }}</a>@else<span class="ps-task-num">T{{ (int) $t['number'] }}</span>@endif
                        @if(!empty($t['title'])) · {{ $t['title'] }}@endif
                        <span class="ps-muted">({{ $t['status_label'] ?? '' }}{{ $waits ? ', waiting on an answer' : '' }})</span></li>
                @endforeach
            </ul>
            @if($affects)
                <p class="mb-0"><span class="ps-muted">Affects:</span>
                    @foreach($affects as $p)<a href="{{ $p['url'] }}">{{ $p['label'] }}</a>
                        @if(!empty($p['done'])) <span class="ps-muted">(changed)</span> @endif
                        {{ $loop->last ? '' : ' · ' }}@endforeach</p>
            @endif
            @unless($linked)
                <p class="ps-muted small mb-0 mt-1"><a href="{{ route('identity.signin', ['return' => $back]) }}">Sign in</a> to open each task.</p>
            @endunless
        </section>
    @endif
@endif
