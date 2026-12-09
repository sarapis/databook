{{-- An artifact's own chat (design study 2026-11-21, B2b; mockup screen 3's left column).
     The person describes a change; js/ask-artifact-chat.js asks for a ticket NAMING the
     artifact (the api checks it is theirs, and its charge picks the artifact engine, never
     this page) and runs the turn. Each turn says what changed and which version it made.
     A document's turn may look things up and is figure-checked (B4).
     Needs: $artifact, $head, $thread (the api's turns), $threadId, $tableView (a table's). --}}
@php
    $cols = $tableView['columns'] ?? [];
    $num = collect($cols)->first(fn ($c) => in_array($c['format'] ?? '', ['money', 'number'], true));
    $text = collect($cols)->filter(fn ($c) => in_array($c['format'] ?? '', ['text', 'link'], true))->values();
    $isDoc = ($artifact['kind'] ?? '') === 'doc';
    $suggest = $isDoc ? ['Make it shorter', 'Turn it into bullet points', 'Add a one-line summary at the top']
        : array_values(array_filter([
            $num ? 'Sort by ' . $num['label'] . ', highest first' : null,
            $text->count() > 1 ? 'Show only one ' . mb_strtolower($text[1]['label']) : null,
            $num ? 'Make it a column chart' : null,
            count($cols) > 2 ? 'Hide ' . end($cols)['label'] : null,
        ]));
@endphp
<aside class="db-art-chat" aria-label="Change this artifact"
       id="artChat" data-ticket-url="{{ route('ask.ticket') }}" data-run-url="{{ url('/chat/run') }}"
       data-artifact="{{ $artifact['id'] }}" data-thread="{{ $threadId ?? '' }}">
    {{-- The divider (js/db-split.js): drag, or ←/→; double-click for the default width. --}}
    <div class="db-split-handle" aria-label="Resize the chat" data-split-host="#artApp" data-split-pane="#artChat"
         data-split='{"prop": "--db-art-chat-w", "key": "db-art-chat-w", "dir": 1, "min": 300, "room": 520}'></div>
    <h2 class="db-art-chat-title"><i class="bi bi-chat-dots" aria-hidden="true"></i> Change it in words</h2>
    {{-- Above the (empty) thread, so they sit at the top of the column, not down by the composer. --}}
    @if (!$thread && $suggest)
        <div class="db-art-suggest" id="artSuggest">
            <p class="db-art-hint">For example (fills the box; nothing is sent until you press Send):</p>
            @foreach ($suggest as $s)
                <button type="button" class="db-btn db-btn-outline db-btn-sm" data-suggest="{{ $s }}">{{ $s }}</button>
            @endforeach
        </div>
    @endif
    <ol class="db-art-thread" id="artThread" aria-live="polite">
        @foreach ($thread as $t)
            <li class="db-art-turn">
                <p class="db-art-q">{{ $t['question'] }}</p>
                <p class="db-art-a">{{ $t['answer'] ?? '' }}</p>
                @if (!empty($t['artifact_version']))
                    @php $tv = (int) $t['artifact_version']; @endphp
                    <div class="db-art-turn-meta">
                        <a href="{{ route('ask.artifact', $tv === $head ? ['artifact' => $artifact['id']] : ['artifact' => $artifact['id'], 'version' => $tv]) }}">Version {{ $tv }}</a>
                        @if ($tv !== $head)
                            · <form method="post" action="{{ route('ask.artifact.restore', ['artifact' => $artifact['id'], 'n' => $tv]) }}" class="d-inline">
                                @csrf<button type="submit" class="db-art-linkbtn">Restore</button></form>
                        @endif
                    </div>
                @endif
            </li>
        @endforeach
    </ol>
    <p class="db-art-chat-status" id="artChatStatus" role="status" hidden>
        <img src="{{ asset('img/ask-squirrel-128.png') }}" alt="" width="22" height="22" class="db-ask-squirrel is-busy">
        <span id="artChatStep">{{ $isDoc ? 'Changing the text…' : 'Changing the table…' }}</span>
    </p>
    <p class="db-art-chat-error" id="artChatError" role="alert" hidden></p>
    {{-- A8: always in the page, so what a change did is announced after the reload. --}}
    <p class="visually-hidden" id="artChatLive" role="status" aria-live="polite"></p>
    {{-- The chat's own composer (/chat/c/): one rounded box, the round Send inside it. --}}
    <form class="db-ask-form db-art-composer" id="artChatForm">
        <label for="artChatInput" class="visually-hidden">Describe a change</label>
        <div class="db-ask-box">
            <textarea id="artChatInput" rows="2" maxlength="2000" placeholder="{{ $isDoc ? 'Describe a change… e.g. tighten the second paragraph' : 'Describe a change… e.g. only one agency, as a column chart' }}"></textarea>
            <div class="db-ask-form-actions">
                <button type="submit" class="db-ask-send" id="artChatSend" aria-label="Send" title="Send"><i class="bi bi-arrow-up" aria-hidden="true"></i></button>
            </div>
        </div>
    </form>
    <p class="db-art-hint">Each change is one question from today's allowance and a new version.
        {{ $isDoc ? 'A sentence carrying a figure no source returned is removed and listed.' : 'It shows the saved rows another way; it never changes a figure.' }}</p>
</aside>
<script>window.DB_ASK_CSRF = @json(csrf_token());</script>
<script src="{{ asset('js/ask-artifact-chat.js') }}?v={{ filemtime(public_path('js/ask-artifact-chat.js')) }}" defer></script>
