@extends('layouts.workspace')

@section('content')
{{-- Archived chats (docs/SITE-SHELL-AND-CHAT-PLAN.md §6 D, owner 2026-10-21): the
     conversations a person took out of their list. Each still opens, and Unarchive
     puts it back; Delete removes it and its private answers. Titles are the person's
     own words: escaped like any text. --}}
<x-db.workspace section="chat" width="860px">
    <a href="{{ route('ask') }}" class="db-btn db-btn-ghost db-btn-sm mb-2"><i class="bi bi-arrow-left" aria-hidden="true"></i> Chat</a>
    <h1 class="mb-1">Archived chats</h1>
    <p class="db-page-lead">Chats you archived are kept here, out of your list. Asking a question in one brings it back.</p>

    @if (session('askStatus'))
        <div class="db-alert db-alert-success" role="status"><i class="bi bi-check-circle" aria-hidden="true"></i>
            <div class="db-alert-body">{{ session('askStatus') }}</div></div>
    @endif
    @if (session('askError'))
        <div class="db-alert db-alert-danger" role="alert"><i class="bi bi-exclamation-circle" aria-hidden="true"></i>
            <div class="db-alert-body">{{ session('askError') }}</div></div>
    @endif

    @if ($conversations === null)
        <div class="db-ask-notice" role="alert"><p>Your archived chats can't be loaded right now. Try again shortly.</p></div>
    @elseif (count($conversations) === 0)
        <p class="db-chat-empty">No archived chats.</p>
    @else
        <ul class="db-chat-archive">
            @foreach ($conversations as $c)
                <li>
                    <a href="{{ route('ask.conversation', ['conversation' => $c['id']]) }}" title="{{ $c['title'] }}">{{ $c['title'] }}</a>
                    <form method="post" action="{{ route('ask.conversation.unarchive', ['conversation' => $c['id']]) }}">
                        @csrf
                        <button type="submit" class="db-btn db-btn-outline db-btn-sm">Unarchive</button>
                    </form>
                    <form method="post" action="{{ route('ask.conversation.delete', ['conversation' => $c['id']]) }}"
                          data-confirm="{{ \App\Http\Controllers\AskArtifacts::deleteConfirm((int) (($arts['byConversation'] ?? [])[$c['id']] ?? 0)) }}"
                          onsubmit="return confirm(this.dataset.confirm);">
                        @csrf
                        <button type="submit" class="btn btn-link btn-sm db-chat-archive-delete">Delete</button>
                    </form>
                </li>
            @endforeach
        </ul>
    @endif
</x-db.workspace>
@endsection
