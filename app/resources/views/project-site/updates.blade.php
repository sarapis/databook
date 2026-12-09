@extends('project-site.layout')
@section('ps-content')
{{-- Updates (docs/PROJECT-UPDATES-PLAN.md §7): the project's posts, newest first. --}}
<h1>Updates</h1>
@if (!$posts)
    <p class="ps-muted">No updates yet.</p>
@else
    <ol class="ps-posts">
        @foreach ($posts as $p)
            <li>
                <h2 class="h4 mb-1"><a href="{{ route('project-site.document', ['project' => $site['slug'], 'doc' => $p['slug']]) }}">{{ $p['title'] }}</a></h2>
                @if (!empty($p['date']))<p class="ps-muted small mb-1"><time datetime="{{ $p['date'] }}">{{ \App\Custom\DateText::date($p['date']) }}</time></p>@endif
                @if ($p['lead'])<p class="mb-0">{{ $p['lead'] }}</p>@endif
            </li>
        @endforeach
    </ol>
@endif
@if (!empty($frame['updates']['subscribe']))
    @include('project-site._keep-updated', ['slug' => $site['slug'], 'name' => $site['name']])
@endif
@endsection
