@extends('layouts.workspace')

@section('content')
{{-- UPDATES (docs/PROJECT-UPDATES-PLAN.md §7; WordPress's Posts): the project's posts, newest
     first, each with whether it was emailed. A post is emailed once, when a Project admin
     publishes it with "Also email it" ticked (App\Custom\ProjectPosts). --}}
<x-db.workspace :section="$project">
    @include('workspace.site._head')
    @php
        $on = \App\Http\Controllers\ProjectSiteAdmin::updatesOn($c);
        $posts = collect($c['documents'] ?? [])->where('kind', 'update')->sortByDesc(fn ($d) => $d['date'] ?? '')->values();
    @endphp
    <p class="db-ws-hub-intro">News from the project, newest first, at
        <a href="{{ route('project-site.updates', ['project' => $project]) }}" target="_blank" rel="noopener">{{ preg_replace('#^https?://#', '', route('project-site.updates', ['project' => $project])) }}</a>.
        @if ($on['email']) A Project admin can send a post to the project's followers when publishing it, once, in their next daily email.
        @else Emailing posts is off (Settings › Updates). @endif</p>
    <div class="d-flex flex-wrap align-items-center gap-3 mb-3">
        <a href="{{ route('my.project.site.document.new', ['project' => $project, 'kind' => 'update']) }}" class="db-btn db-btn-primary"><x-db.icon name="plus-lg" /> Write a post</a>
        @if ($on['subscribe'])<span class="ps-muted"><strong>{{ $counts['subscribed'] }}</strong> {{ \Illuminate\Support\Str::plural('follower', $counts['subscribed']) }}@if ($counts['waiting']) · {{ $counts['waiting'] }} waiting to confirm @endif</span>@endif
    </div>
    @if ($posts->isEmpty())
        <p class="ps-muted">No posts yet.</p>
    @else
    <x-db.table-wrap>
        <table class="table db-table">
            <thead><tr><th scope="col">Title</th><th scope="col">Status</th><th scope="col">Date</th><th scope="col">Emailed</th><th scope="col">Last saved</th></tr></thead>
            <tbody>
            @foreach ($posts as $d)
                @php $s = $sent[$d['slug']] ?? null; @endphp
                <tr>
                    <td><a href="{{ route('my.project.site.document', ['project' => $project, 'doc' => $d['slug']]) }}" class="fw-semibold">{{ $d['title'] ?? $d['slug'] }}</a></td>
                    <td>@include('workspace.site._status', ['s' => $d['status']])</td>
                    <td class="text-nowrap">{{ \App\Custom\DateText::date($d['date'] ?? null) ?? '' }}</td>
                    <td class="small">@if ($s && ($s['status'] ?? '') === 'sending')being emailed now @if (!empty($s['stuck'])) <strong>(stopped part-way: ask a Databook admin)</strong>@endif @elseif ($s && !empty($s['queued']))in the next daily email @elseif ($s && ($s['status'] ?? 'sent') === 'withdrawn')<span class="ps-muted">not sent: no longer public</span> @elseif ($s)to {{ $s['recipients'] }} · {{ \Illuminate\Support\Carbon::parse($s['at'])->diffForHumans() }}@if ($s['failed']) ({{ $s['failed'] }} failed)@endif @else<span class="ps-muted">—</span>@endif</td>
                    <td class="text-nowrap ps-muted small">@include('workspace.site._saved', ['row' => $d])</td>
                </tr>
            @endforeach
            </tbody>
        </table>
    </x-db.table-wrap>
    @endif
</x-db.workspace>
@endsection
