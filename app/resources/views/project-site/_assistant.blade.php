{{-- A project site's public assistant (owner, 2026-10-28): a button in the bottom-right corner
     that opens a small chat window. Open to everyone; one question at a time; answered by the
     default model from this site's published pages alone, with no lookups
     (agent/site_answer.py). js/site-assistant.js gets a one-time ticket from
     SiteAssistant::ticket (Turnstile first for a signed-out reader), then streams the answer
     from /chat/run. Every answer is marked AI. The conversation is kept in the reader's own
     browser (localStorage, per site) and restored on the next visit; "New conversation" clears
     it. Each answered question is ALSO filed privately with Databook (answer records), so the
     control's copy says both (owner ruling on review 2026-11-14 L11; SiteAssistantTest).
     Included by project-site/_frame with $f. --}}
@php
    $siteKey = (string) config('services.turnstile.site_key');
    $signedIn = (bool) request()->attributes->get('me');
@endphp
<div class="ps-ask" id="psAsk"
     data-site="{{ $f['slug'] }}"
     data-ticket-url="{{ route('project-site.ask.ticket', ['project' => $f['slug']]) }}"
     data-run-url="{{ url('/chat/run') }}"
     data-csrf="{{ csrf_token() }}"
     data-turnstile="{{ $signedIn ? '' : $siteKey }}">
    <button type="button" class="ps-ask-launch" id="psAskLaunch" aria-expanded="false" aria-controls="psAskPanel">
        <i class="bi bi-chat-dots" aria-hidden="true"></i><span>Ask about this site</span>
    </button>
    <section class="ps-ask-panel" id="psAskPanel" role="dialog" aria-labelledby="psAskTitle" hidden>
        <header class="ps-ask-head">
            <h2 id="psAskTitle">Ask about {{ $f['name'] }}</h2>
            <span class="ps-ask-ai" title="Answers are written by an AI model">AI</span>
            <button type="button" class="ps-ask-close" id="psAskClear" title="New conversation. This one is kept in this browser; each answered question is also filed privately with Databook." aria-label="New conversation" hidden><i class="bi bi-arrow-counterclockwise" aria-hidden="true"></i></button>
            <button type="button" class="ps-ask-close" id="psAskClose" aria-label="Close"><i class="bi bi-x-lg" aria-hidden="true"></i></button>
        </header>
        <div class="ps-ask-log" id="psAskLog" aria-live="polite">
            <p class="ps-ask-intro">Ask a question about this site. Answers come from its own pages only, with links to the section each one rests on.</p>
            <div class="ps-ask-examples" id="psAskExamples">
                <button type="button">What is this project about?</button>
                <button type="button">What does it recommend?</button>
                <button type="button">How can I get involved?</button>
            </div>
        </div>
        <form class="ps-ask-form" id="psAskForm">
            <div class="ps-ask-turnstile" id="psAskTurnstile" hidden></div>
            <div class="ps-ask-compose">
                <textarea id="psAskInput" rows="1" maxlength="1000" placeholder="Ask a question" aria-label="Your question"></textarea>
                <button type="submit" id="psAskSend" aria-label="Ask"><i class="bi bi-arrow-up" aria-hidden="true"></i></button>
            </div>
            <p class="ps-ask-fine">Written by an AI model from this site's pages. It can be wrong: check the linked section. <a href="{{ route('about.privacy') }}">Privacy</a></p>
        </form>
    </section>
</div>
<script src="{{ asset('js/site-assistant.js') }}?v={{ filemtime(public_path('js/site-assistant.js')) }}" defer></script>
