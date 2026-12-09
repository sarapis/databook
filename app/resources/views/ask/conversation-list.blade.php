{{-- A person's saved conversations, newest first, under Today / Yesterday /
     Previous 7 days / Older (Ask::groupByDay); archived ones are not here (/chat/archived).
     Drawn twice by ask/show: beside the conversation (each with its menu,
     ask/chat-menu), and in the phone drawer. js/ask.js adds a new conversation
     to every list marked data-conv-list. Titles are the person's own first
     question: escaped like any text. --}}
<div class="db-chat-groups db-chat-groups--{{ $variant }}" data-conv-list>
    @forelse ($groups as $g)
        <div class="db-chat-group" data-group="{{ $g['label'] }}">
            <div class="db-chat-group-label">{{ $g['label'] }}</div>
            <ul>
                @foreach ($g['items'] as $c)
                    @php $on = $c['id'] === $current; @endphp
                    <li class="db-chat-row{{ $on ? ' is-active' : '' }}" data-title="{{ mb_strtolower($c['title']) }}"><a class="db-chat-item{{ $on ? ' is-active' : '' }}" href="{{ route('ask.conversation', ['conversation' => $c['id']]) }}"@if ($on) aria-current="page"@endif title="{{ $c['title'] }}">{{ $c['title'] }}</a>
                        {{-- The menu beside the list only: the phone drawer keeps plain links. --}}
                        @if ($variant === 'aside')
                            @include('ask.chat-menu', ['cid' => $c['id'], 'ctitle' => $c['title'], 'where' => 'list',
                                     'cproject' => null, 'projects' => $projects ?? [], 'arts' => $arts ?? null])
                        @endif
                    </li>
                @endforeach
            </ul>
        </div>
    @empty
        @if (empty($byProject))
            <p class="db-chat-empty" data-empty>Your conversations appear here.</p>
        @endif
    @endforelse
</div>
{{-- Chats filed under a project (§8 F, owner 2026-10-21): one group per project, its
     chats under it, newest first; the group holding the open chat starts open. --}}
@if (!empty($byProject))
    <div class="db-chat-projects db-chat-groups--{{ $variant }}">
        <div class="db-chat-group-label">Projects</div>
        @foreach ($byProject as $pg)
            @php $hasCurrent = collect($pg['items'])->contains(fn ($c) => $c['id'] === $current); @endphp
            <details class="db-chat-proj"@if ($hasCurrent) open @endif>
                <summary class="db-chat-proj-head"><i class="bi bi-kanban" aria-hidden="true"></i>
                    <span class="db-chat-proj-name">{{ $pg['name'] }}</span><span class="db-chat-proj-n">{{ count($pg['items']) }}</span></summary>
                <ul>
                    @if (isset(($projects ?? [])[$pg['slug']]))
                        <li><a class="db-chat-item db-chat-newin" href="{{ route('ask', ['project' => $pg['slug']]) }}">+ New chat in this project</a></li>
                    @endif
                    @foreach ($pg['items'] as $c)
                        @php $on = $c['id'] === $current; @endphp
                        <li class="db-chat-row{{ $on ? ' is-active' : '' }}" data-title="{{ mb_strtolower($c['title']) }}"><a class="db-chat-item{{ $on ? ' is-active' : '' }}" href="{{ route('ask.conversation', ['conversation' => $c['id']]) }}"@if ($on) aria-current="page"@endif title="{{ $c['title'] }}">{{ $c['title'] }}</a>
                            @if ($variant === 'aside')
                                @include('ask.chat-menu', ['cid' => $c['id'], 'ctitle' => $c['title'], 'where' => 'list',
                                         'cproject' => $pg['slug'], 'projects' => $projects ?? [], 'arts' => $arts ?? null])
                            @endif
                        </li>
                    @endforeach
                </ul>
            </details>
        @endforeach
    </div>
@endif
