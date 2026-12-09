@extends('layouts.workspace')

@section('content')
{{-- A project's Moderation task for its Managers (WorkspaceHub::projectModeration; re-review 2026-12-04, N11): the
     project's own frame, as Manage site and Members have it (workspace/site/_head: the trail Tasks / the project /
     Moderation, and the one tab row with Moderation in it), then a card per moderation queue, counted for this
     project only. --}}
<x-db.workspace :section="$project">
    @include('workspace.site._head')
    <p class="db-ws-hub-intro">{{ $intro }}</p>
    <div class="db-ws-hub-grid">
        @foreach ($queues as $child)
            <x-db.card :hoverable="true" :href="$child['href']" class="db-ws-hub-card">
                <div class="db-ws-hub-card-head">
                    <i class="bi bi-{{ $child['icon'] }}" aria-hidden="true"></i>
                    <span class="db-card-title">{{ $child['label'] }}</span>
                    @if ($child['count'] !== null)
                        <span class="db-ws-hub-count{{ $child['count'] === 0 ? ' is-zero' : '' }}">{{ number_format($child['count']) }}@if ($child['unit']) {{ $child['unit'] }}@endif</span>
                    @endif
                </div>
                @if ($child['blurb'] !== '')
                    <p class="db-ws-hub-blurb">{{ $child['blurb'] }}</p>
                @endif
            </x-db.card>
        @endforeach
    </div>
</x-db.workspace>
@endsection
