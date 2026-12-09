{{-- One chat's menu (docs/SITE-SHELL-AND-CHAT-PLAN.md §6 D, owner 2026-10-21): the ⋯ on its
     name in the list, and the same menu in the open chat's header. Rename (in place),
     Archive (out of the list, kept: /chat/archived) and Delete (the chat and its private
     answers, as the privacy note says), and Move to project (§8 F: No project, or one of
     the person's projects; it adds a "Moved to …" line to the chat).
     A <details> disclosure and plain forms: it works before js/ask-list.js runs, which
     only adds rename-in-place and closes one menu when another opens.
     @include('ask.chat-menu', ['cid' => …, 'ctitle' => …, 'where' => 'list'|'head',
              'cproject' => its project slug or null, 'projects' => slug => name]) --}}
<details class="db-chat-menu db-chat-menu--{{ $where }}">
    <summary class="db-chat-menu-toggle" aria-label="More for {{ $ctitle }}" title="Rename, archive, delete">
        <i class="bi bi-three-dots" aria-hidden="true"></i>
    </summary>
    <div class="db-chat-menu-panel" role="menu">
        <button type="button" class="db-chat-menu-item" role="menuitem" data-rename>
            <i class="bi bi-pencil" aria-hidden="true"></i> Rename</button>
        <form method="post" action="{{ route('ask.conversation.rename', ['conversation' => $cid]) }}" class="db-chat-rename" hidden>
            @csrf
            <label class="visually-hidden" for="rename-{{ $where }}-{{ $cid }}">New name</label>
            <input id="rename-{{ $where }}-{{ $cid }}" name="title" type="text" maxlength="120" required value="{{ $ctitle }}">
            <button type="submit" class="db-btn db-btn-primary db-btn-sm">Save</button>
        </form>
        @if (!empty($projects))
            <details class="db-chat-move">
                <summary class="db-chat-menu-item"><i class="bi bi-folder-symlink" aria-hidden="true"></i> Move to project
                    <i class="bi bi-chevron-right db-chat-menu-end" aria-hidden="true"></i></summary>
                <div class="db-chat-move-panel" role="menu" aria-label="Move to a project">
                    <div class="db-chat-menu-label">Move to</div>
                    @foreach (['' => 'No project'] + $projects as $slug => $pname)
                        @php $here = (string) ($cproject ?? '') === (string) $slug; @endphp
                        <form method="post" action="{{ route('ask.conversation.move', ['conversation' => $cid]) }}">
                            @csrf
                            <input type="hidden" name="project" value="{{ $slug }}">
                            <button type="submit" class="db-chat-menu-item{{ $here ? ' is-on' : '' }}" role="menuitemradio" aria-checked="{{ $here ? 'true' : 'false' }}"@if ($here) disabled @endif>
                                <i class="bi bi-{{ $slug === '' ? 'chat' : 'kanban' }}" aria-hidden="true"></i> {{ $pname }}
                                @if ($here)<i class="bi bi-check2 db-chat-menu-end" aria-hidden="true"></i>@endif
                            </button>
                        </form>
                    @endforeach
                    <p class="db-chat-menu-note">Its next answers read the new project first. Answers already given stay as they were.</p>
                </div>
            </details>
        @endif
        <form method="post" action="{{ route('ask.conversation.archive', ['conversation' => $cid]) }}">
            @csrf
            <button type="submit" class="db-chat-menu-item" role="menuitem"><i class="bi bi-archive" aria-hidden="true"></i> Archive</button>
        </form>
        <div class="db-chat-menu-sep" role="separator"></div>
        {{-- Its saved artifacts stay (A4): the confirm says how many ($arts from Ask::show). --}}
        <form method="post" action="{{ route('ask.conversation.delete', ['conversation' => $cid]) }}"
              data-confirm="{{ \App\Http\Controllers\AskArtifacts::deleteConfirm((int) (($arts['byConversation'] ?? [])[$cid] ?? 0)) }}"
              onsubmit="return confirm(this.dataset.confirm);">
            @csrf
            <button type="submit" class="db-chat-menu-item is-danger" role="menuitem"><i class="bi bi-trash" aria-hidden="true"></i> Delete</button>
        </form>
    </div>
</details>
