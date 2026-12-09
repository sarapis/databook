@extends('layouts.workspace')

@section('content')
{{-- History (docs/MANAGE-SITE-REDESIGN-PLAN.md §2): every save on the site, newest first, by
     whom and why; or one item's, from its editor. Restoring brings back an item's content
     (title, text) and leaves its status as it is; a page's or question's newest revision is
     what it is now, so it has nothing to restore. --}}
<x-db.workspace :section="$project" width="1080px">
    @include('workspace.site._head')
    @php
        $kinds = ['document' => 'Page', 'question' => 'Question', 'page' => 'Menu', 'content' => 'Settings'];
        $seen = [];
        $filters = ['all' => 'All'] + collect($kinds)->mapWithKeys(fn ($l, $k) => [$k => $l === 'Page' ? 'Pages' : ($l === 'Question' ? 'Questions' : $l)])->all();
        $here = $kind ?? 'all';
    @endphp
    <h2 class="h4">History{{ $key ? ': ' . ($revisions[0]['label'] ?? $key) : '' }}</h2>
    @if ($key)
        <p class="ps-muted"><a href="{{ route('my.project.site.history', ['project' => $project]) }}">Every change on the site</a></p>
    @else
        <nav class="db-list-filters" aria-label="What changed">
            @foreach ($filters as $k => $l)
                @unless ($loop->first)<span class="db-list-filters-sep" aria-hidden="true">|</span>@endunless
                <a href="{{ route('my.project.site.history', ['project' => $project] + ($k === 'all' ? [] : ['kind' => $k])) }}"@if ($here === $k) aria-current="true" class="is-active"@endif>{{ $l }}</a>
            @endforeach
        </nav>
    @endif
    @if (!$revisions)
        <p class="db-ws-hub-intro">No changes{{ $before ? ' before these' : '' }}.</p>
    @else
    <x-db.table-wrap>
        <table class="table db-table">
            <thead><tr><th scope="col">When</th><th scope="col">What</th><th scope="col">Change</th><th scope="col">Who</th><th scope="col"></th></tr></thead>
            <tbody>
            @foreach ($revisions as $r)
                @php
                    $id = $r['kind'] . ':' . $r['key'];
                    // The first revision of an item on the first page is what it is now.
                    $current = !$before && !isset($seen[$id]);
                    $seen[$id] = true;
                @endphp
                <tr>
                    <td class="text-nowrap" title="{{ substr($r['at'], 0, 16) }}">{{ \Illuminate\Support\Carbon::parse($r['at'])->diffForHumans() }}</td>
                    <td><span class="ps-muted small">{{ $kinds[$r['kind']] ?? $r['kind'] }}</span>
                        @if ($r['href'])<a href="{{ $r['href'] }}">{{ $r['label'] }}</a>@else{{ $r['label'] }}@endif</td>
                    <td>{{ $r['reason'] ?? '' }}</td>
                    <td>{{ $r['by_name'] ?? '' }}</td>
                    <td class="text-end">
                        @if ($current)<span class="ps-muted small">current</span>
                        @elseif (in_array($r['kind'], ['document', 'question', 'page'], true))
                        <form method="post" action="{{ route('my.project.site.restore', ['project' => $project, 'id' => $r['id']]) }}">
                            @csrf
                            <input type="hidden" name="kind" value="{{ $kind }}"><input type="hidden" name="key" value="{{ $key }}">
                            <button type="submit" class="db-btn db-btn-ghost db-btn-sm" onclick="return confirm('Bring back this revision\'s content? The status stays as it is now.');">Restore</button>
                        </form>
                        @endif
                    </td>
                </tr>
            @endforeach
            </tbody>
        </table>
    </x-db.table-wrap>
    @if ($older)
        <a href="{{ route('my.project.site.history', ['project' => $project] + array_filter(['kind' => $kind, 'key' => $key]) + ['before' => $older]) }}" class="db-btn db-btn-ghost db-btn-sm">Older changes</a>
    @endif
    @endif
</x-db.workspace>
@endsection
