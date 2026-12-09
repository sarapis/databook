@extends('layouts.workspace')

@section('content')
{{-- The Dashboard (docs/MANAGE-SITE-REDESIGN-PLAN.md §2), where Manage site opens: is the site
     live and who can read it, what is half done (drafts), what waits (open questions), and the
     last changes with who made them. It computes nothing the content rows do not hold. --}}
<x-db.workspace :section="$project">
    @include('workspace.site._head')
    @php
        $ps = $site ?? null;
        $proj = $c['config']['project'] ?? [];
        $private = ($proj['read'] ?? 'public') === 'private';
        $drafts = collect($c['documents'] ?? [])->where('status', 'draft')->map(fn ($d) => [
                'title' => $d['title'] ?? $d['slug'], 'at' => $d['updated_at'] ?? '',
                'href' => route('my.project.site.document', ['project' => $project, 'doc' => $d['slug']])])
            ->merge(collect($c['questions'] ?? [])->where('status', 'draft')->map(fn ($q) => [
                'title' => 'Q' . $q['number'] . ' ' . \Illuminate\Support\Str::limit(strip_tags($q['body_md'] ?? ''), 80), 'at' => $q['updated_at'] ?? '',
                'href' => route('my.project.site.question', ['project' => $project, 'slug' => $q['slug']])]))
            ->sortByDesc('at')->values();
        $open = collect($c['questions'] ?? [])->where('status', 'open');
        $kinds = ['document' => 'Page', 'question' => 'Question', 'page' => 'Menu', 'content' => 'Settings'];
        $ago = fn ($at) => $at ? \Illuminate\Support\Carbon::parse($at)->diffForHumans() : '';
    @endphp
    <div class="db-dash-grid">
        <x-db.card class="db-dash-card">
            <div class="db-card-title"><x-db.icon name="window" class="me-2" /> Your site</div>
            @if ($ps)
                <p class="mb-1"><a href="{{ $ps['url'] }}" target="_blank" rel="noopener">{{ preg_replace('#^https?://#', '', $ps['url']) }}</a></p>
                <p class="mb-2 small">
                    @if ($private)<x-db.badge tone="warning">Private: members only</x-db.badge>@else<x-db.badge tone="success">Public: anyone can read it</x-db.badge>@endif
                    <span class="ps-muted">· updated {{ $ago($ps['version']['published_at'] ?? '') }}</span>
                </p>
            @else
                <p class="ps-muted mb-2">Not live yet.</p>
            @endif
            {{-- "View the site" is the head's, once (design review m19); the address above links to it too. --}}
            @if (\App\Custom\WorkspaceProjects::projectAdmin($me ?? null, $project))
                <a href="{{ route('my.project.site.settings', ['project' => $project]) }}" class="db-btn db-btn-ghost db-btn-sm"><x-db.icon name="gear" /> Settings</a>
            @endif
        </x-db.card>

        <x-db.card class="db-dash-card">
            <div class="db-card-title"><x-db.icon name="pencil-square" class="me-2" /> Drafts <span class="ps-muted">{{ $drafts->count() }}</span></div>
            @if ($drafts->isEmpty())
                <p class="ps-muted mb-2">No drafts in progress.</p>
            @else
                <ul class="db-dash-list">
                    @foreach ($drafts->take(5) as $d)
                        <li><a href="{{ $d['href'] }}">{{ $d['title'] }}</a> <span class="ps-muted small">{{ $ago($d['at']) }}</span></li>
                    @endforeach
                </ul>
            @endif
            <a href="{{ route('my.project.site.document.new', ['project' => $project]) }}" class="db-btn db-btn-ghost db-btn-sm"><x-db.icon name="plus-lg" /> New page</a>
        </x-db.card>

        <x-db.card class="db-dash-card">
            <div class="db-card-title"><x-db.icon name="question-circle" class="me-2" /> Questions</div>
            <p class="mb-2"><span class="fs-4 fw-semibold">{{ $open->count() }}</span> open, waiting for answers</p>
            <a href="{{ route('my.project.site', ['project' => $project, 'tab' => 'questions']) }}" class="db-btn db-btn-ghost db-btn-sm">All questions</a>
            <a href="{{ route('my.project.site.question.new', ['project' => $project]) }}" class="db-btn db-btn-ghost db-btn-sm"><x-db.icon name="plus-lg" /> New question</a>
        </x-db.card>
    </div>

    <section class="mt-4" aria-labelledby="recent-h">
        <div class="d-flex align-items-baseline gap-3">
            <h2 class="h5 mb-2" id="recent-h">Recent changes</h2>
            <a href="{{ route('my.project.site.history', ['project' => $project]) }}" class="small">All history</a>
        </div>
        @if (!$recent)
            <p class="ps-muted">Nothing saved yet.</p>
        @else
            <x-db.table-wrap>
                <table class="table db-table">
                    <thead><tr><th scope="col">What</th><th scope="col">Change</th><th scope="col">Who</th><th scope="col">When</th></tr></thead>
                    <tbody>
                    @foreach ($recent as $r)
                        <tr>
                            <td><span class="ps-muted small">{{ $kinds[$r['kind']] ?? $r['kind'] }}</span>
                                @if ($r['href'])<a href="{{ $r['href'] }}">{{ $r['label'] }}</a>@else{{ $r['label'] }}@endif</td>
                            <td>{{ $r['reason'] ?? '' }}</td>
                            <td>{{ $r['by_name'] ?? '' }}</td>
                            <td class="text-nowrap ps-muted" title="{{ substr($r['at'], 0, 16) }}">{{ $ago($r['at']) }}</td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </x-db.table-wrap>
        @endif
    </section>
</x-db.workspace>
@endsection
