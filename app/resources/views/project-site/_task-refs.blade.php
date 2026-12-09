{{-- Task numbers with their status: "T5 Idea · T7 Open" (docs/CONTRIBUTION-LOOP-PLAN.md §3).
     Included with: site, refs (SiteTasks::refs entries), linked. Signed in each number links its
     task; signed out it is plain text, with no title or link (owner, 2026-11-02). --}}
@foreach($refs as $t)@if($linked)<a href="{{ route('project-site.task', ['project' => $site['slug'], 'number' => (int) $t['number']]) }}" @if(!empty($t['title']))title="{{ $t['title'] }}"@endif>{{ 'T' . (int) $t['number'] }}</a>@else<span class="ps-task-num">{{ 'T' . (int) $t['number'] }}</span>@endif <span class="ps-muted">{{ $t['status_label'] ?? '' }}</span>@if(!$loop->last) · @endif @endforeach
