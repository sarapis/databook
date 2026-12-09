@extends('layouts.workspace')

@section('content')
{{-- /my/feedback (docs/ASK-FEEDBACK-PLAN.md F2): the person's ratings of Ask Databook answers and
     artifacts, what came of each, and Withdraw (the rating and its copy of the answer are deleted).
     Every value is escaped: it is text they wrote, or a question they asked. Needs: $feedback
     (AskFeedback::fetchMine, null when unreadable), $reasons. --}}
@php
    $statusWords = ['new' => ['Waiting for a reviewer', 'db-badge-neutral'], 'triaged' => ['Read by a reviewer', 'db-badge-info'],
                    'in_theme' => ['Grouped with others like it', 'db-badge-info'], 'dismissed' => ['Read; no change planned', 'db-badge-neutral']];
@endphp
<x-db.workspace section="contributions" width="960px">
    {{-- A Workspace page has no eyebrow; its H1 is its name (the chrome rule, design review 2026-12-03 m2/m18). --}}
    <h1 class="db-my-welcome">My feedback</h1>
    <p class="db-page-lead">Your ratings of Ask Databook answers and artifacts. Each one shared that answer with
        Databook's reviewers, who read every rating. Deleting a chat keeps its ratings; Withdraw deletes one.</p>

    @if (session('status'))
        <div class="db-alert db-alert-success" role="status"><div class="db-alert-body">{{ session('status') }}</div></div>
    @elseif (session('error'))
        <div class="db-alert db-alert-danger" role="alert"><div class="db-alert-body">{{ session('error') }}</div></div>
    @endif

    @if ($feedback === null)
        <div class="db-ask-notice" role="alert"><p>Your feedback can't be loaded right now. Try again shortly.</p></div>
    @elseif (!$feedback)
        <x-db.empty icon="hand-thumbs-up" title="You haven't rated anything yet" class="db-card">
            Under any answer in <a href="{{ route('ask') }}">Ask Databook</a>, press <i class="bi bi-hand-thumbs-up" aria-hidden="true"></i><span class="visually-hidden">thumbs up</span>
            or <i class="bi bi-hand-thumbs-down" aria-hidden="true"></i><span class="visually-hidden">thumbs down</span>. Your ratings and what came of them show here.
        </x-db.empty>
    @else
        <ul class="list-unstyled db-feedback-list">
            @foreach ($feedback as $f)
                @php
                    [$st, $cls] = $statusWords[$f['status'] ?? 'new'] ?? $statusWords['new'];
                    $where = ($f['kind'] ?? '') === 'artifact'
                        ? ['Artifact, version ' . (int) ($f['artifact_version'] ?? 0), route('ask.artifact', ['artifact' => $f['artifact_id']])]
                        : ['Answer ' . (int) ($f['turn'] ?? 0) . ' in a chat', route('ask.conversation', ['conversation' => $f['conversation_id']])];
                @endphp
                <li class="db-card p-3 mb-2">
                    <div class="d-flex flex-wrap gap-2 align-items-baseline">
                        <i class="bi {{ ($f['rating'] ?? '') === 'up' ? 'bi-hand-thumbs-up' : 'bi-hand-thumbs-down' }}" role="img" aria-label="{{ ($f['rating'] ?? '') === 'up' ? 'Thumbs up' : 'Thumbs down' }}"></i>
                        <strong>{{ $f['about'] ?? '' }}</strong>
                        <span class="db-badge {{ $cls }}">{{ $st }}</span>
                    </div>
                    <div class="small text-muted mt-1">
                        <a href="{{ $where[1] }}">{{ $where[0] }}</a> · {{ \App\Custom\SharedPage::date($f['updated_at'] ?? null) }}
                        @if (!empty($f['reason_words'])) · {{ implode(', ', $f['reason_words']) }}@endif
                    </div>
                    @if (!empty($f['comment']))<p class="mb-1 mt-2">{{ $f['comment'] }}</p>@endif
                    <form method="post" action="{{ route('my.feedback.withdraw', ['id' => (int) $f['id']]) }}" class="mt-2"
                          data-confirm="Withdraw this rating? It and its copy of the answer are deleted." onsubmit="return confirm(this.dataset.confirm);">
                        @csrf
                        <button type="submit" class="db-btn db-btn-ghost db-btn-sm">Withdraw</button>
                    </form>
                </li>
            @endforeach
        </ul>
    @endif
</x-db.workspace>
@endsection
