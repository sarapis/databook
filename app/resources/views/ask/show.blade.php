@extends('layouts.workspace')

@section('content')
{{-- Ask Databook (docs/ASK-DATABOOK-PLAN.md), a page of the Workspace (phase B of
     the Workspace redesign, owner 2026-10-06): the person's saved conversations
     beside the one they are in. Conversations are kept until the person deletes
     them. States: not open to this account yet (the api's `ai` grant), the
     api not answering, today's limit reached, and the chat itself. Signed out is
     ask/signed-out.

     The conversation is built by js/ask.js: each question gets a one-time ticket
     from /chat/ticket (this app, as the person), then streams from the chat
     service at /chat/run. A saved conversation's turns arrive as JSON and are
     drawn by the same escaping renderer as a new answer (never as markup from
     here). Every phrase that depends on a value is composed in the block below
     (a directive glued to a word is not compiled). --}}
@php
    $allowed = is_array($quota) && !empty($quota['allowed']);
    // Questions a day by tier (owner, 2026-10-11): the api sends this person's own
    // limit; an admin's is unlimited (questions_left null, `unlimited` true).
    $unlimited = $allowed && !empty($quota['unlimited']);
    $left = $allowed && !$unlimited ? (int) ($quota['questions_left'] ?? 0) : 0;
    $ceiling = $allowed && !empty($quota['ceiling_reached']);
    $leftLabel = $left === 1 ? '1 question left today' : $left . ' questions left today';
    // The day's limit shows only when it is close (design review, owner 2026-10-26): 200 a day is
    // not news, 12 is; never for an unlimited person. js/ask.js QUOTA_SHOWN_AT is the same number.
    $showLeft = !$unlimited && $left <= 20;
    // The model picker (owner, 2026-10-11): only for someone the api lists more than one
    // model for (granted Gemini, or an admin), only when starting a conversation. The
    // api and the chat service enforce the choice; this is only how it is asked for.
    $models = $allowed && is_array($quota['models'] ?? null) ? array_values(array_filter($quota['models'], 'is_array')) : [];
    $showPicker = count($models) > 1;
    $defaultModelLabel = 'DeepSeek V4 Flash';
    foreach ($models as $m)
        if (!empty($m['default']) && !empty($m['label']))
            $defaultModelLabel = (string) $m['label'];
    $openModelLabel = is_array($open) && $showPicker ? ($open['model_label'] ?? null) : null;
    $hasOpen = is_array($open);
    // The open chat's project (§8 F): shown beside its title; Move is in its menu.
    $openProject = $hasOpen && is_string($open['project'] ?? null) && $open['project'] !== '' ? $open['project'] : null;
    $openProjectName = $openProject ? ($open['project_name'] ?? ($projects[$openProject] ?? $openProject)) : null;
    $transcript = $hasOpen ? $open['transcript'] : [];
    $title = $hasOpen ? $open['title'] : 'Ask Databook';
    $hasList = $allowed && is_array($conversations);
    // The first questions anyone sees are ones the eval measures (api/seed/eval_test_set.csv).
    $examples = $agency ? [
        "Which {$agency} technology contracts expire before 2030?",
        "How much has {$agency} committed in technology contracts?",
        "Which vendors hold {$agency}'s technology contracts?",
    ] : [
        'Which technology contract in the Renewal Review Queue expires soonest?',
        'How much does NYC commit to software licenses, across how many contracts and products?',
        'NYC has SurveyMonkey contracts up for renewal. What is committed, and what open-source tool could replace it?',
    ];
    // One example is a procurement question the eval measures (B03).
    if (!$agency)
        $examples[1] = 'How much money does the City have with FJC Security Services?';
    $chatOpen = $allowed && !$ceiling && $open !== false;
    // The one-chat view (docs/ONE-CHAT-PLAN.md S0, Basic AI view; Ask::stream): every Databook
    // topic in one conversation, no chat list, no model or project picker.
    $streamOn = is_array($stream ?? null);
    $topics = $streamOn ? $stream['topics'] : [];
    $hasTopics = count($topics) > 0;
    $olderTopics = $streamOn && !empty($stream['more']);
    $viewHref = route('identity.account') . '#ai-view';
@endphp
{{-- Chat open (owner, 2026-10-21): the Workspace menu folds to its icons, so the chat
     list sits beside a narrow rail; the menu button still opens it. --}}
<x-db.workspace section="chat" flush rail="icons">
    @if ($hasList)
        <x-slot:drawer>
            <div class="db-ws-group-label">Conversations</div>
            <a class="db-ws-link" href="{{ route('ask') }}"><i class="bi bi-plus-lg" aria-hidden="true"></i>
                <span class="db-ws-link-label">New chat</span></a>
            <a class="db-ws-link" href="{{ route('ask.artifacts') }}"><i class="bi bi-collection" aria-hidden="true"></i>
                <span class="db-ws-link-label">Artifacts</span></a>
            @include('ask.conversation-list', ['groups' => $groups, 'current' => $current, 'variant' => 'drawer', 'byProject' => $byProject, 'projects' => $projects, 'arts' => $arts])
        </x-slot:drawer>
    @endif
    <div class="db-chat{{ $hasList ? ' has-list' : '' }}">
        @if ($hasList)
            <aside class="db-chat-list" aria-label="Your conversations">
                <div class="db-chat-list-head">
                    <h2>Chats</h2>
                    <a class="db-btn db-btn-primary db-btn-sm db-chat-new" href="{{ route('ask') }}"><i class="bi bi-plus-lg" aria-hidden="true"></i> New chat</a>
                </div>
                {{-- Saved artifacts (A4; Claude.ai's sidebar): everything saved from any chat. --}}
                <a class="db-chat-artlink" href="{{ route('ask.artifacts') }}" data-art-count-link><i class="bi bi-collection" aria-hidden="true"></i> Artifacts
                    <span class="db-chat-artlink-n" data-art-count @if (!($arts['count'] ?? 0)) hidden @endif>{{ (int) ($arts['count'] ?? 0) }}</span></a>
                <div class="db-chat-search">
                    <i class="bi bi-search" aria-hidden="true"></i>
                    <label for="askListSearch" class="visually-hidden">Search your chats</label>
                    <input id="askListSearch" type="search" placeholder="Search your chats" autocomplete="off">
                </div>
                @include('ask.conversation-list', ['groups' => $groups, 'current' => $current, 'variant' => 'aside', 'byProject' => $byProject, 'projects' => $projects, 'arts' => $arts])
                <a class="db-chat-archived" href="{{ route('ask.archived') }}"><i class="bi bi-archive" aria-hidden="true"></i> Archived chats</a>
            </aside>
        @endif
        <section class="db-chat-main{{ ($hasOpen || $hasTopics) ? '' : ' is-new' }}{{ $streamOn ? ' is-stream' : '' }}">
            {{-- A new chat opens on its greeting, with no heading (owner, 2026-10-21); the
                 first question shows this header (js/ask.js leaveEmptyScreen). --}}
            {{-- ONE line (design review, owner 2026-10-26): the chat's name cut to one line (all of it
                 on hover; Rename changes it), its menu, then its project and the AI tag as chips. The
                 tag keeps its caveat on its face (sub/analysis-tag's rule). --}}
            @if ($streamOn)
            {{-- One conversation (S0): its name, the AI tag, and where to change the view. --}}
            <header class="db-chat-head" id="askHead" @unless ($hasTopics) hidden @endunless>
                <h1 class="db-chat-title" id="askTitle">Ask Databook</h1>
                <div class="db-chat-chips">
                    <a class="db-chat-view-link" href="{{ $viewHref }}">Basic AI view</a>
                    <div class="db-chat-tag" id="askTag">@include('sub.analysis-tag')</div>
                </div>
            </header>
            @else
            <header class="db-chat-head" id="askHead" @unless ($hasOpen) hidden @endunless>
                <h1 class="db-chat-title" id="askTitle" title="{{ $title }}">{{ $title }}</h1>
                @if ($hasOpen)
                    @include('ask.chat-menu', ['cid' => $current, 'ctitle' => $title, 'where' => 'head',
                             'cproject' => $openProject, 'projects' => $projects, 'arts' => $arts])
                @endif
                <div class="db-chat-chips">
                    @if ($openProject)
                        <span class="db-chat-project-tag"><i class="bi bi-kanban" aria-hidden="true"></i> {{ $openProjectName }}</span>
                    @endif
                    <div class="db-chat-tag" id="askTag">@include('sub.analysis-tag')</div>
                </div>
            </header>
            @endif
            @if ($hasOpen && !empty($open['archived']))
                <div class="db-alert db-alert-info db-chat-archived-note" role="status"><i class="bi bi-archive" aria-hidden="true"></i>
                    <div class="db-alert-body">This chat is archived: it is not in your list. Asking here brings it back.
                        <form method="post" action="{{ route('ask.conversation.unarchive', ['conversation' => $current]) }}" class="d-inline">
                            @csrf
                            <button type="submit" class="btn btn-link btn-sm p-0 align-baseline">Unarchive</button>
                        </form></div></div>
            @endif

            @if (session('askStatus'))
                <div class="db-alert db-alert-success" role="status"><i class="bi bi-check-circle" aria-hidden="true"></i>
                    <div class="db-alert-body">{{ session('askStatus') }}</div></div>
            @endif
            @if (session('askNotice'))
                <div class="db-alert db-alert-success" role="status"><i class="bi bi-check-circle" aria-hidden="true"></i>
                    <div class="db-alert-body">{{ session('askNotice') }}</div></div>
            @endif
            @if (session('askError'))
                <div class="db-alert db-alert-danger" role="alert"><i class="bi bi-exclamation-circle" aria-hidden="true"></i>
                    <div class="db-alert-body">{{ session('askError') }}</div></div>
            @endif

            @if ($quota === null)
                <div class="db-ask-notice" role="alert">
                    <p>Ask Databook can't be reached right now. Try again shortly.</p>
                </div>
            @elseif (!$allowed)
                {{-- docs/ACCESS-MODEL-PLAN.md D3, D19: an admin grants the `ai` level; anyone signed in may ask. --}}
                @php $askPending = $me ? \App\Http\Controllers\AiRequests::pending((int) $me['id']) : null; @endphp
                <div class="db-ask-notice">
                    <p><strong>Not open to your account yet.</strong> Ask Databook is open to people an admin has given AI access.</p>
                    @if ($askPending)
                        <p class="mb-0">Your request is waiting for an admin.</p>
                    @elseif ($me)
                        <form method="post" action="{{ route('my.ai-request') }}" style="max-width: 36rem;">
                            @csrf
                            <label class="form-label small fw-semibold" for="ai-reason">What would you use it for?</label>
                            <textarea class="form-control mb-2" id="ai-reason" name="reason" rows="2" required
                                      maxlength="{{ \App\Http\Controllers\AiRequests::MAX_REASON }}"></textarea>
                            <button type="submit" class="db-btn db-btn-primary db-btn-sm">Ask for AI access</button>
                        </form>
                    @endif
                </div>
            @elseif ($open === false)
                <div class="db-ask-notice" role="alert">
                    <p>This conversation can't be loaded right now. Try again shortly.</p>
                </div>
            @elseif ($ceiling)
                <div class="db-ask-notice">
                    <p><strong>Ask Databook has reached today's limit.</strong> It opens again tomorrow.</p>
                </div>
            @else
                <div class="db-ask" id="ask"
                     data-ticket-url="{{ route('ask.ticket') }}"
                     data-run-url="{{ url('/chat/run') }}"
                     data-answer-url="{{ url('/answers') }}"
                     data-new-url="{{ route('ask') }}"
                     data-conversation-url="{{ route('ask.conversation', ['conversation' => '__ID__']) }}"
                     data-conversation-id="{{ $hasOpen ? $current : '' }}"
                     @if ($streamOn)
                     data-stream="1"
                     data-join-url="{{ route('ask.topic.join', ['conversation' => '__ID__']) }}"
                     @endif
                     data-sign-in-url="{{ $signInHref }}"
                     {{-- Save from the chat (A4): POSTed as the person; the api copies from their own transcript. --}}
                     data-artifacts-url="{{ route('ask.artifacts.save') }}"
                     {{-- Ratings (docs/ASK-FEEDBACK-PLAN.md F2): 👍 / 👎 under each answer of a saved chat. --}}
                     data-rate-url="{{ route('ask.rate') }}" data-my-feedback-url="{{ route('my.feedback') }}"
                     @if (!empty($contract) && !empty($reviewQuestion))
                     {{-- From a renewal's Opportunities dossier (plan PR 2): each answer can be saved as evidence. --}}
                     data-review-contract="{{ $contract }}"
                     data-review-question="{{ $reviewQuestion }}"
                     data-evidence-url="{{ route('review.renewals.evidence', ['contract' => $contract]) }}"
                     data-feedback-url="{{ route('review.renewals.feedback', ['contract' => $contract]) }}"
                     data-contract-url="{{ route('review.opportunity', ['kind' => 'renewal', 'id' => $contract]) }}"
                     data-review-param="contract" data-review-id="{{ $contract }}" data-back-label="Back to the contract"
                     @elseif (!empty($solicitation) && !empty($reviewQuestion))
                     {{-- From an upcoming solicitation's dossier (PR 3a): save as evidence for its check or question. --}}
                     data-review-question="{{ $reviewQuestion }}"
                     data-evidence-url="{{ route('review.solicitations.evidence', ['epin' => $solicitation]) }}"
                     data-contract-url="{{ route('review.opportunity', ['kind' => 'upcoming', 'id' => $solicitation]) }}"
                     data-review-param="solicitation" data-review-id="{{ $solicitation }}" data-back-label="Back to the solicitation"
                     @endif
                     >
                    <h1 class="db-chat-greeting" id="askGreeting" @if ($hasOpen || $hasTopics) hidden @endif>{{ $greeting }}</h1>
                    @if ($olderTopics)
                        <p class="db-ask-older">Older topics are in your list of chats: <a href="{{ $viewHref }}">switch to Advanced AI view</a> to open them.</p>
                    @endif
                    {{-- The squirrel gathers beside the answer being worked on: js/ask.js moves it into
                         each new turn's "Gathering…" line. --}}
                    <img src="{{ asset('img/ask-squirrel-128.png') }}" alt="" width="28" height="28" class="db-ask-squirrel" id="askSquirrel" hidden>
                    <ol class="db-ask-log" id="askLog" aria-live="polite"></ol>
                    @if ($hasOpen)
                        {{-- The saved turns, drawn by js/ask.js (escaped first, like a new answer). --}}
                        <script type="application/json" id="askTranscript">@json($transcript)</script>
                        {{-- What this chat has saved ("turn:item" => artifact id): a reload still reads "Saved · Open". --}}
                        <script type="application/json" id="askSaved">@json((object) ($arts['saved'] ?? []))</script>
                        {{-- turn => 'up' | 'down': the thumbs this person already pressed in this chat. --}}
                        <script type="application/json" id="askRated">@json((object) ($rated ?? []))</script>
                    @endif
                    @if ($streamOn)
                        {{-- Every topic, drawn by js/ask.js with the same escaping renderer as a new answer. --}}
                        <script type="application/json" id="askStream">@json($topics)</script>
                    @endif
                    <div class="db-ask-examples" id="askExamples" aria-label="Suggestions" @if ($hasOpen || $hasTopics) hidden @endif>
                        @foreach ($examples as $q)
                            <button type="button" class="db-ask-example" data-question="{{ $q }}">{{ $q }}</button>
                        @endforeach
                    </div>
                    <form class="db-ask-form" id="askForm">
                        <label for="askInput" class="visually-hidden">Your question</label>
                        @if (!empty($contract))
                            <p class="db-ask-quota" style="margin:0 0 4px;">About contract
                                <a href="{{ route('review.opportunity', ['kind' => 'renewal', 'id' => $contract]) }}">{{ $contract }}</a>
                                from its Opportunities dossier. Edit the question if you like, then Ask.</p>
                        @elseif (!empty($solicitation))
                            <p class="db-ask-quota" style="margin:0 0 4px;">About solicitation
                                <a href="{{ route('review.opportunity', ['kind' => 'upcoming', 'id' => $solicitation]) }}">{{ $solicitation }}</a>
                                from its Opportunities dossier. Edit the question if you like, then Ask.</p>
                        @endif
                        <div class="db-ask-box">
                        <textarea id="askInput" rows="{{ !empty($prefill) ? 3 : 1 }}" maxlength="1000" required
                                  placeholder="{{ $hasTopics ? 'Ask a question or follow up…' : ($hasOpen ? 'Reply…' : 'Ask about City contracts, budgets, jobs, buildings, the Council or technology') }}">{{ $prefill ?? '' }}</textarea>
                        <div class="db-ask-form-actions">
                            @if ($streamOn && $hasTopics)
                                {{-- A new topic on purpose (S0): only the next question, then it is off again. --}}
                                <button type="button" class="db-ask-fresh" id="askFresh" aria-pressed="false"
                                        title="Your next question starts a new topic">Start fresh</button>
                            @endif
                            @if (!$hasOpen && $projects)
                                {{-- No project by default: a normal chat (owner, 2026-10-21). A project
                                     chat reads that site first; fixed once the chat starts (js/ask.js). --}}
                                <label class="db-ask-project" id="askProjectWrap">
                                    <span class="visually-hidden">Project for this chat</span>
                                    <select id="askProject" class="form-select form-select-sm" aria-label="Project for this chat">
                                        <option value="">No project</option>
                                        @foreach ($projects as $slug => $pname)
                                            <option value="{{ $slug }}" @selected($slug === $startProject)>{{ $pname }}</option>
                                        @endforeach
                                    </select>
                                </label>
                            @endif
                            @if ($showPicker && !$hasOpen)
                                {{-- Fixed for the conversation once its first answer arrives (js/ask.js). --}}
                                <label class="db-ask-model" id="askModelWrap">
                                    <span class="visually-hidden">Model for this conversation</span>
                                    <select id="askModel" class="form-select form-select-sm" aria-label="Model for this conversation">
                                        @foreach ($models as $m)
                                            <option value="{{ $m['key'] ?? '' }}" @selected(!empty($m['default']))>{{ ($m['label'] ?? '') . (!empty($m['default']) ? ' (default)' : '') }}</option>
                                        @endforeach
                                    </select>
                                </label>
                            @elseif ($openModelLabel)
                                <p class="db-ask-quota db-ask-model">{{ $openModelLabel }}</p>
                            @endif
                            {{-- Only when the day's limit is close ($showLeft; js/ask.js QUOTA_SHOWN_AT). --}}
                            <p class="db-ask-quota" id="askQuota" aria-live="polite">{{ $showLeft ? $leftLabel : '' }}</p>
                            <button type="submit" class="db-ask-send" id="askSend" aria-label="Ask" title="Ask"><i class="bi bi-arrow-up" aria-hidden="true"></i></button>
                        </div>
                        </div>
                        @if ($streamOn)
                            <p class="db-ask-fresh-note" id="askFreshNote" role="status" hidden>Your next question starts a new topic.</p>
                        @endif
                    </form>
                    {{-- ONE line (design review, owner 2026-10-26). What the chat covers (Ask::lede,
                         scope-aware) and which model answers stay one tap away, under "About". --}}
                    <div class="db-ask-fineprint">
                        <span>AI answers, checked against Databook's sources. Private to you unless you publish one.</span>
                        <details class="db-ask-about">
                            <summary>About</summary>
                            <p>{{ \App\Http\Controllers\Ask::lede() }} A sentence carrying a figure no
                            source returned is removed, and the answer says so. Questions are answered by an AI model:
                            {{ $defaultModelLabel }}, reached through OpenRouter{{ $showPicker ? ', or Gemini 3.8 Flash from Google if you choose it' : '' }}.
                            Your conversations are kept until you delete them.@if ($streamOn) Each topic here is kept as a
                            chat: <a href="{{ $viewHref }}">Advanced AI view</a> lists them, each with Delete.@endif</p>
                        </details>
                        <a href="{{ url('/about/privacy') }}">Privacy</a>
                        <a href="{{ route('my.ai-tools') }}">Use your own AI tool</a>
                    </div>
                </div>
            @endif
        </section>
        {{-- The data panel (phase C): a table an answer's lookups returned, opened from
             its card. Built by js/ask.js from the data alone (textContent; links to
             databook.nyc only). Beside the conversation on a wide screen, over it on a
             laptop, a sheet on a phone. --}}
        <aside class="db-chat-panel" id="askPanel" aria-labelledby="askPanelTitle" hidden></aside>
        <button type="button" class="db-chat-panel-backdrop" id="askPanelBackdrop" aria-label="Close the table" tabindex="-1" hidden></button>
    </div>
</x-db.workspace>
@endsection

@section('scripts')
@if ($hasList)
    <script src="{{ asset('js/ask-list.js') }}?v={{ filemtime(public_path('js/ask-list.js')) }}"></script>
@endif
@if ($chatOpen)
    <script>window.DB_ASK_CSRF = @json(csrf_token());</script>
    {{-- The table and chart drawing ask.js uses (A2, design study 2026-11-21): loaded first. --}}
    <script src="{{ asset('js/db-artifact.js') }}?v={{ filemtime(public_path('js/db-artifact.js')) }}"></script>
    {{-- The panel's divider (claude.ai's layout, owner 2026-11-23): loaded before ask.js uses it. --}}
    <script src="{{ asset('js/db-split.js') }}?v={{ filemtime(public_path('js/db-split.js')) }}"></script>
    <script src="{{ asset('js/ask.js') }}?v={{ filemtime(public_path('js/ask.js')) }}"></script>
@endif
@endsection
