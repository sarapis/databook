@extends('layouts.workspace')

@section('content')
{{-- A Workspace section's central page (WorkspaceHub, owner 2026-10-08): a card per
     page in the section, in the menu's order, from the same model as the menu
     (App\Custom\WorkspaceNav). A count that could not be read is null and shows
     nothing, never "0". --}}
<x-db.workspace :section="$hub['key']">
    @if (!empty($hub['trail']))
        {{-- A project's page (its Moderation): the trail every page of a project carries (design review m19). --}}
        <div class="db-eyebrow">@foreach ($hub['trail'] as [$crumb, $href])@if (!$loop->first) / @endif @if ($href)<a href="{{ $href }}">{{ $crumb }}</a>@else{{ $crumb }}@endif @endforeach</div>
    @else
        <div class="db-eyebrow">Workspace</div>
    @endif
    <h1 class="mb-1">{{ $hub['label'] }}</h1>
    <p class="db-ws-hub-intro">{{ $hub['intro'] }}</p>
    @if (!empty($todos))
        {{-- The Admin home's to-dos (WorkspaceHub::admin; moved here off /my, owner 2026-10-08). --}}
        <div class="db-my-card mb-3">
            <h2 class="db-my-card-title">To do</h2>
            <ul class="mb-0 mt-1">
                @foreach ($todos as $t)
                    <li><a href="{{ $t['href'] }}">{{ $t['label'] }}</a></li>
                @endforeach
            </ul>
        </div>
    @endif
    <div class="db-ws-hub-grid">
        @foreach ($hub['children'] as $child)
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
                @if (!empty($child['meta']))
                    <p class="db-ws-hub-meta">{{ $child['meta'] }}</p>
                @endif
            </x-db.card>
        @endforeach
    </div>
</x-db.workspace>
@endsection
