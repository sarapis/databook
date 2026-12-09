{{-- An AI helper's box (docs/AI-HELPERS-PLAN.md §3): ONE component for every helper, so each
     looks and behaves the same. The job finder first:

       <x-db.ai-helper key="job-finder" :wanted="$codes" />

     A person describes the work; the box shows TITLE CARDS built by the api from Databook's own
     records (modules/titlecards: the title page's figures), each with Add to my titles (signed in),
     Follow and See jobs. Two ways to fill it:
       - "Search titles": the words against each title's name and City specification, no model
         (H0, GET /titles/by-work), open to everyone, always;
       - "Suggest titles" (AI): only when this viewer may run the helper (Helpers::aiFor: signed in
         with HELPERS on; signed out with HELPERS_PUBLIC on, behind Turnstile). The model picks the
         titles and writes one "why it fits" line each, marked AI; the cards themselves are not its.
     Nothing is saved without a click: the buttons are the site's own forms (follow.any,
     my.work.titles), posted by the person. js/ai-helper.js draws the cards and streams the run. --}}
@props(['key' => 'job-finder', 'wanted' => null, 'heading' => 'Describe the work you’re looking for'])
@php
    $me = request()->attributes->get('me');
    $ai = \App\Http\Controllers\Helpers::aiFor(request());
    $siteKey = ($ai && !$me) ? (string) config('services.turnstile.site_key') : '';
    $wantedCodes = is_array($wanted) ? array_values(array_filter($wanted, 'is_string')) : [];
    $signIn = \Illuminate\Support\Facades\Route::has('identity.signin') ? route('identity.signin') : null;
    $uid = 'dbh-' . $key;
@endphp
<section class="db-helper" id="{{ $key }}" aria-labelledby="{{ $uid }}-h"
         data-helper="{{ $key }}"
         data-search-url="{{ route('titles.byWork') }}"
         data-ticket-url="{{ route('helpers.ticket', ['key' => $key]) }}"
         data-rate-url="{{ route('helpers.rate', ['key' => $key]) }}"
         data-run-url="{{ url('/chat/run') }}"
         data-csrf="{{ csrf_token() }}"
         data-ai="{{ $ai ? '1' : '0' }}"
         data-turnstile="{{ $siteKey }}"
         data-signed-in="{{ $me ? '1' : '0' }}"
         data-add-url="{{ $me ? route('my.work.titles') : '' }}"
         data-follow-url="{{ route('follow.any') }}"
         data-sign-in-url="{{ $signIn ?? '' }}"
         data-wanted="{{ implode(',', $wantedCodes) }}">
    <h3 class="db-helper-h" id="{{ $uid }}-h">{{ $heading }}</h3>
    <form class="db-helper-form" novalidate>
        <label class="visually-hidden" for="{{ $uid }}-q">The work you are looking for</label>
        <textarea class="form-control" id="{{ $uid }}-q" name="request" rows="2" maxlength="500" required
                  placeholder="For example: I studied accounting and want a steady office job, or: working outdoors with kids"></textarea>
        <details class="db-helper-more">
            <summary>More about you (optional)</summary>
            <div class="row g-2 mt-1">
                <div class="col-sm-4"><label class="form-label small" for="{{ $uid }}-pay">Lowest yearly pay you would take</label>
                    <input class="form-control form-control-sm" id="{{ $uid }}-pay" name="min_pay" inputmode="numeric" maxlength="9" placeholder="$"></div>
                <div class="col-sm-4"><label class="form-label small" for="{{ $uid }}-edu">Highest education</label>
                    <select class="form-select form-select-sm" id="{{ $uid }}-edu" name="education">
                        <option value="">Rather not say</option>
                        <option value="none">No high school diploma</option>
                        <option value="high_school">High school diploma or equivalent</option>
                        <option value="associate">Associate degree or some college</option>
                        <option value="bachelor">Bachelor's degree</option>
                        <option value="graduate">Graduate degree</option>
                    </select></div>
                <div class="col-sm-4"><label class="form-label small" for="{{ $uid }}-exam">Open to taking a civil service exam?</label>
                    <select class="form-select form-select-sm" id="{{ $uid }}-exam" name="exam_ok">
                        <option value="">Not sure</option><option value="1">Yes</option><option value="0">No</option>
                    </select></div>
            </div>
        </details>
        <div class="db-helper-turnstile" hidden></div>
        <div class="db-helper-actions">
            @if ($ai)
                <button type="submit" class="db-btn db-btn-primary" data-mode="ai"><i class="bi bi-stars" aria-hidden="true"></i> Suggest titles</button>
                <button type="submit" class="db-btn db-btn-outline" data-mode="search">Search by these words</button>
            @else
                <button type="submit" class="db-btn db-btn-primary" data-mode="search">Search titles</button>
            @endif
        </div>
        <p class="db-helper-fine">
            @if ($ai)
                “Suggest titles” asks an AI model to pick titles from Databook’s records; it can be wrong, and it never decides whether you qualify. Each run is kept privately with Databook (<a href="{{ route('about.privacy') }}">privacy</a>). “Search by these words” uses no AI.
            @else
                Matches your words against each title’s name and the City’s own description of its duties.
            @endif
        </p>
    </form>
    <div class="db-helper-status" aria-live="polite"></div>
    <div class="db-helper-ai" hidden>
        @include('sub.analysis-tag', ['tagBody' => 'The titles below were picked by an AI model from Databook’s title records, and each “why it fits” line is the model’s. Every figure on a card is the City’s own, as the title’s page shows it. The model can be wrong, and it never decides whether you qualify: each title’s specification says what it takes.'])
    </div>
    <div class="db-helper-note"></div>
    <div class="db-helper-cards"></div>
    <div class="db-helper-after" hidden>
        <form class="db-helper-refine" novalidate>
            <label class="form-label small" for="{{ $uid }}-r">Change the search</label>
            <div class="d-flex gap-2">
                <input class="form-control form-control-sm" id="{{ $uid }}-r" name="refine" maxlength="500" placeholder="For example: pays more, or no exam">
                <button class="db-btn db-btn-outline db-btn-sm" type="submit">Update</button>
            </div>
        </form>
        <div class="db-helper-rate" role="group" aria-label="Were these suggestions useful?">
            <span class="small db-muted">Were these useful?</span>
            <button type="button" class="db-btn db-btn-outline db-btn-sm" data-rate="up" aria-label="Useful">👍</button>
            <button type="button" class="db-btn db-btn-outline db-btn-sm" data-rate="down" aria-label="Not useful">👎</button>
        </div>
    </div>
    <template class="db-helper-mark"><x-db.provenance-mark tier="ai" compact>
        <p>Written by an AI model from the lookups it made in Databook’s title records. Not reviewed by a person.</p>
    </x-db.provenance-mark></template>
</section>
@once
<script src="{{ asset('js/ai-helper.js') }}?v={{ filemtime(public_path('js/ai-helper.js')) }}" defer></script>
@endonce
