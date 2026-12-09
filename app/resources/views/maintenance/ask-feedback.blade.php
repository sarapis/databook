@extends('layout')

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
{{-- Improve Databook AI › What people tell us about Ask Databook (docs/ASK-FEEDBACK-PLAN.md F5). Every
     figure is the api's (routers/ask_feedback.summary): counts by week, the count always beside the
     share, the reasons people gave, and the themes an admin ACCEPTED. Never a comment, a question, a
     name, or a theme that is still a model's draft. Nothing here is counted by the view. --}}
<div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">
    <div class="db-eyebrow">Improve Databook AI</div>
    <h1 class="mb-1">What people tell us about Ask Databook</h1>
    <p class="db-page-lead">People who use <a href="{{ route('ask') }}">Ask Databook</a> can rate any answer 👍 or 👎,
        say what went wrong, and add a comment. Databook's admins read every rating. Each week the ratings are
        grouped into themes; the ones the project's Managers accept become tasks on this site. Shown here: counts only.
        No comment, question or name is ever published.</p>

    @if (!$available)
        <x-db.alert tone="warning">The ratings could not be read just now. Try again in a few minutes.</x-db.alert>
    @elseif (($total['ratings'] ?? 0) === 0)
        <x-db.empty icon="hand-thumbs-up" title="No ratings yet">The first ratings will be counted here.</x-db.empty>
    @else
        <x-db.stat-grid>
            <x-db.stat label="Ratings" :sub="'in the last ' . $weeksShown . ' weeks'" accent>{{ number_format($total['ratings']) }}</x-db.stat>
            <x-db.stat label="Found useful" :sub="($total['share_words'] ?? '—') . ' of ' . number_format($total['ratings'])">{{ number_format($total['up'] ?? 0) }}</x-db.stat>
        </x-db.stat-grid>

        <h2 class="h4 mt-4">By week</h2>
        <x-db.table-wrap>
            <table class="table db-table">
                <thead><tr><th scope="col">Week of</th><th scope="col" class="text-end">Ratings</th><th scope="col" class="text-end">👍 Found useful</th></tr></thead>
                <tbody>
                @foreach ($weeks as $w)
                    <tr><td class="db-mono">{{ $w['week'] }}</td><td class="text-end">{{ number_format($w['ratings']) }}</td>
                        <td class="text-end">{{ number_format($w['up']) }} ({{ $w['share_words'] ?? '—' }})</td></tr>
                @endforeach
                </tbody>
            </table>
        </x-db.table-wrap>

        <h2 class="h4 mt-4">What went wrong, when someone said</h2>
        @if (!$reasons)
            <p>No 👎 has named a reason yet.</p>
        @else
            <ul>
                @foreach ($reasons as $r)<li>{{ $r['label'] }}: {{ number_format($r['n']) }}</li>@endforeach
            </ul>
        @endif

        <h2 class="h4 mt-4">Themes that became tasks</h2>
        @if (!$themes)
            <p>No theme has been accepted yet.</p>
        @else
            <ul>
                @foreach ($themes as $t)
                    <li>{{ $t['title'] }}@if ($t['accepted']) <span class="db-meta">· accepted {{ $t['accepted'] }}</span>@endif
                        @if (!empty($t['tasks']))
                            · @foreach ($t['tasks'] as $n)<a href="{{ route('project-site.task', ['project' => \App\Custom\ProjectSites::AI, 'number' => (int) $n]) }}">task #{{ (int) $n }}</a>@if (!$loop->last), @endif @endforeach
                        @endif
                    </li>
                @endforeach
            </ul>
        @endif
    @endif
</div>
@endsection
