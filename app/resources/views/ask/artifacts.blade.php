@extends('layouts.workspace')

@section('content')
{{-- The chat's saved artifacts (design study 2026-11-21, A4; mockup screen 2): tables and
     answers saved from any chat, newest first. They stay when their chat is deleted. Only
     their owner sees them: sharing is a later step (C2). Titles are the person's own or a
     table's: escaped like any text. --}}
@php
    $kinds = ['' => ['All', $counts['all']], 'table' => ['Tables', $counts['table']], 'doc' => ['Documents', $counts['doc']]];
@endphp
<x-db.workspace section="chat" width="1040px">
    <a href="{{ route('ask') }}" class="db-btn db-btn-ghost db-btn-sm mb-2"><i class="bi bi-arrow-left" aria-hidden="true"></i> Chats</a>
    <div class="db-artlist-head">
        <div>
            <h1 class="mb-1">Artifacts</h1>
            <p class="db-page-lead mb-0">Tables and answers you saved from your chats. Each is private to you until you share it.</p>
        </div>
        @if (!empty($artifacts))
            <div class="db-chat-search db-artlist-search">
                <i class="bi bi-search" aria-hidden="true"></i>
                <label for="artSearch" class="visually-hidden">Search your artifacts</label>
                <input id="artSearch" type="search" placeholder="Search artifacts" autocomplete="off" data-art-search>
            </div>
        @endif
    </div>

    @if (session('askStatus'))
        <div class="db-alert db-alert-success" role="status"><i class="bi bi-check-circle" aria-hidden="true"></i>
            <div class="db-alert-body">{{ session('askStatus') }}</div></div>
    @endif

    @if ($artifacts === null)
        <div class="db-ask-notice" role="alert"><p>Your artifacts can't be loaded right now. Try again shortly.</p></div>
    @else
        @if ($counts['all'] > 0)
            <nav class="db-segmented db-artlist-kinds" aria-label="Show">
                @foreach ($kinds as $k => [$label, $n])
                    <a class="db-segmented-item{{ (string) $kind === $k ? ' is-active' : '' }}" href="{{ route('ask.artifacts', $k === '' ? [] : ['kind' => $k]) }}"@if ((string) $kind === $k) aria-current="page"@endif>{{ $label }} {{ $n }}</a>
                @endforeach
            </nav>
        @endif
        @if (count($artifacts) === 0)
            <div class="db-artlist-empty">
                <i class="bi bi-collection" aria-hidden="true"></i>
                @if ($counts['all'] === 0)
                    <p><strong>Nothing saved yet.</strong> In a chat, press <b>Save</b> on a table, or <b>Save as document</b> under an answer.</p>
                    <a class="db-btn db-btn-primary db-btn-sm" href="{{ route('ask') }}">Go to your chats</a>
                @else
                    <p>None of this kind.</p>
                @endif
            </div>
        @else
            <ul class="db-artlist" data-art-list>
                @foreach ($artifacts as $a)
                    @php
                        $doc = ($a['kind'] ?? '') === 'doc';
                        $v = (int) ($a['head_version'] ?? 1);
                        try {
                            $when = \Illuminate\Support\Carbon::parse((string) ($a['updated_at'] ?? ''))->diffForHumans();
                        } catch (\Exception $e) {
                            $when = '';
                        }
                        $made = $v > 1 ? 'edited ' . $when : 'saved ' . $when;
                        $meta = ($doc ? 'Document' : 'Table') . ' · version ' . $v . ($when !== '' ? ' · ' . $made : '');
                        // Saved from a chat that is gone (a copy was never tied to one: no origin_item).
                        if (!empty($a['origin_item']) && (empty($a['origin_conversation']) || !($a['chat_exists'] ?? true)))
                            $meta .= ' · its chat was deleted';
                    @endphp
                    @php
                        // U2: what its owner has exposed, from its state (never a blanket "Private").
                        $aShare = $a['share'] ?? 'private';
                        $aEmbeds = count($a['embed_origins'] ?? []);
                        $down = ($a['taken_down'] ?? false) === true;
                    @endphp
                    <li class="db-artlist-item" data-title="{{ mb_strtolower((string) $a['title']) }}">
                        @if ($down)
                            {{-- C4: taken down by Databook: said, with the reason, and its owner may delete it. --}}
                            <div class="db-card db-artlist-card is-down">
                                <span class="db-artlist-thumb db-artlist-thumb--{{ $doc ? 'doc' : 'table' }}" aria-hidden="true"><i class="bi bi-{{ $doc ? 'file-earmark-text' : 'table' }}"></i></span>
                                <span class="db-artlist-title">{{ $a['title'] }}</span>
                                <span class="db-artlist-meta">Taken down by Databook{{ !empty($a['taken_down_reason']) ? ': ' . $a['taken_down_reason'] : '' }}. It can't be opened or shared.</span>
                                <span class="db-artlist-badges">
                                    <form method="post" action="{{ route('ask.artifact.delete', ['artifact' => $a['id']]) }}"
                                          data-confirm="Delete “{{ $a['title'] }}” for good? This cannot be undone." onsubmit="return confirm(this.dataset.confirm);">
                                        @csrf
                                        <button type="submit" class="db-btn db-btn-ghost db-btn-sm"><i class="bi bi-trash" aria-hidden="true"></i> Delete</button>
                                    </form>
                                </span>
                            </div>
                        @else
                        <a class="db-card db-artlist-card" href="{{ route('ask.artifact', ['artifact' => $a['id']]) }}">
                            <span class="db-artlist-thumb db-artlist-thumb--{{ $doc ? 'doc' : 'table' }}" aria-hidden="true"><i class="bi bi-{{ $doc ? 'file-earmark-text' : 'table' }}"></i></span>
                            <span class="db-artlist-title">{{ $a['title'] }}</span>
                            <span class="db-artlist-meta">{{ $meta }}</span>
                            <span class="db-artlist-badges">
                                @if ($aShare === 'public')
                                    <span class="db-badge db-badge-warning"><i class="bi bi-globe" aria-hidden="true"></i> Anyone with the link</span>
                                @elseif ($aShare === 'link')
                                    <span class="db-badge db-badge-info"><i class="bi bi-link-45deg" aria-hidden="true"></i> Signed-in users with the link</span>
                                @else
                                    <span class="db-badge db-badge-neutral"><i class="bi bi-lock" aria-hidden="true"></i> Private</span>
                                    @if (!empty($a['link_stopped_at']))
                                        <span class="db-badge db-badge-warning"><i class="bi bi-slash-circle" aria-hidden="true"></i> Link stopped by Databook</span>
                                    @endif
                                @endif
                                @if ($aShare !== 'private' && ($a['share_latest'] ?? false))
                                    <span class="db-badge db-badge-neutral"><i class="bi bi-broadcast" aria-hidden="true"></i> Newest always shown</span>
                                @endif
                                @if ($aEmbeds)
                                    <span class="db-badge db-badge-neutral"><i class="bi bi-window" aria-hidden="true"></i> Embedded on {{ $aEmbeds }} {{ $aEmbeds === 1 ? 'site' : 'sites' }}</span>
                                @endif
                                @if (!empty($a['restricted']))
                                    <span class="db-badge db-badge-navy" title="It holds a project's members-only material, so it can never get a public link."><i class="bi bi-kanban" aria-hidden="true"></i> Project material</span>
                                @endif
                            </span>
                        </a>
                        @endif
                    </li>
                @endforeach
            </ul>
            <p class="db-chat-empty" data-art-none role="status" aria-live="polite"></p>
        @endif
    @endif
</x-db.workspace>
@endsection

@section('scripts')
<script src="{{ asset('js/ask-artifacts.js') }}?v={{ filemtime(public_path('js/ask-artifacts.js')) }}"></script>
@endsection
