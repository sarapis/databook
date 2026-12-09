{{-- "How can we improve this page?" (was "Report a problem with this page": owner, 2026-10-30,
     renamed 2026-11-09 so it invites suggestions too; docs/REPORT-A-PROBLEM-PLAN.md): on
     EVERY public page, from the one public layout (both of its designs), so a page cannot
     forget it — test_report_problem.py pins the include. Not in the Workspace.

     A signed-in reader says what kind of problem, what is wrong, and may "Point to it": the
     page dims, the row, figure or chart under the pointer is outlined, and a click picks it
     (js/db-report.js). An element carrying `data-db-item="kind:id"` is picked precisely;
     any other row, figure or heading is described by what it shows. The report goes to the
     api's one reader (routers/page_reports.py) and lands in the Workspace queue
     page-reports, for the reviewers of the project the page belongs to. It is PRIVATE:
     never shown on a page. A signed-out reader is offered sign-in, back to this page with
     the panel open (#report).

     ⚠ No email field here: a signed-out message about a contract is the contract page's own
     box (procurement/partials/share-info), Turnstile and all. --}}
@php
    $rpOn = (bool) config('identity.enabled');
    $rpSignedIn = $rpOn && !empty($me ?? null);
    $rpHere = request()->getRequestUri();
    $rpCategories = [
        'suggestion' => 'A suggestion',
        'wrong-figure' => 'Wrong figure',
        'wrong-name' => 'Wrong name or link',
        'missing' => 'Something is missing',
        'broken' => 'Broken or confusing',
        'other' => 'Other',
    ];
@endphp
@if ($rpOn)
<div class="db-report-bar" data-db-report-ui>
    <div class="container">
        <button type="button" class="db-report-open" data-db-report-open aria-haspopup="dialog" aria-controls="dbReportPanel">
            <i class="bi bi-chat-square-text" aria-hidden="true"></i> How can we improve this page?
        </button>
    </div>
</div>

<div class="db-report-pickbar" id="dbReportPickbar" data-db-report-ui hidden role="status" aria-live="polite">
    <span><i class="bi bi-cursor" aria-hidden="true"></i> Click the row, figure or chart you mean. <span class="db-report-kbd">Tab</span> moves between items, <span class="db-report-kbd">Enter</span> picks one.</span>
    <button type="button" class="db-btn db-btn-sm db-btn-secondary" data-db-report-cancel>Cancel (Esc)</button>
</div>

<aside class="db-report-panel" id="dbReportPanel" data-db-report-ui hidden role="dialog" aria-modal="false" aria-labelledby="dbReportTitle"
       data-signed-in="{{ $rpSignedIn ? '1' : '0' }}" data-post="{{ route('page-report.store') }}" data-mine="{{ route('my.contributions') }}#reports">
    {{-- The top bar moves the box (js/db-report.js): drag it, or the grip's arrow keys. Not on a phone. --}}
    <div class="db-report-head" data-db-report-head>
        <h2 id="dbReportTitle" class="db-report-title"><i class="bi bi-chat-square-text" aria-hidden="true"></i> How can we improve this page?</h2>
        <button type="button" class="db-report-move" data-db-report-move
                aria-label="Move this box (arrow keys; Home puts it back)"
                title="Drag the top bar to move this box off what you're pointing at. Arrow keys move it too; Home puts it back.">
            <i class="bi bi-arrows-move" aria-hidden="true"></i>
        </button>
        <button type="button" class="db-report-close" data-db-report-close aria-label="Close"><i class="bi bi-x-lg" aria-hidden="true"></i></button>
    </div>
    @if (!$rpSignedIn)
        <p class="db-report-lead">Suggest a change or tell us what is wrong, and point to the figure, row or chart you mean. It needs a free Databook account so a reviewer can follow up with you.</p>
        <a class="db-btn db-btn-primary w-100" href="{{ route('identity.signin', ['return' => $rpHere . '#report']) }}">
            <i class="bi bi-box-arrow-in-right" aria-hidden="true"></i> Sign in to send it
        </a>
        <p class="db-report-note">It takes a minute. You come straight back to this page.</p>
    @else
        <form class="db-report-form" data-db-report-form novalidate autocomplete="off">
            <input type="hidden" name="_token" value="{{ csrf_token() }}">
            <fieldset class="db-report-field">
                <legend class="db-report-label">What kind of note?</legend>
                <div class="db-report-chips">
                    @foreach ($rpCategories as $key => $label)
                        <label class="db-report-chip"><input type="radio" name="category" value="{{ $key }}" @checked($loop->first)> <span>{{ $label }}</span></label>
                    @endforeach
                </div>
            </fieldset>
            <div class="db-report-field">
                <div class="db-report-label" id="dbReportTargetLabel">What does it apply to?</div>
                <div class="db-report-target" data-db-report-target aria-labelledby="dbReportTargetLabel">
                    <span data-db-report-target-text>This whole page</span>
                    <code class="db-report-target-id" data-db-report-target-id hidden></code>
                    <button type="button" class="db-report-clear" data-db-report-clear hidden>Clear</button>
                </div>
                <button type="button" class="db-btn db-btn-secondary db-btn-sm w-100" data-db-report-point>
                    <i class="bi bi-cursor" aria-hidden="true"></i> Point to it
                </button>
            </div>
            <div class="db-report-field">
                <label class="db-report-label" for="dbReportMessage">What should change?</label>
                <textarea id="dbReportMessage" name="message" rows="5" maxlength="4000" class="form-control" autocomplete="off"
                          placeholder="What would make this page better, or what is wrong and what is right if you know. A source helps."></textarea>
            </div>
            <div class="db-report-error" data-db-report-error role="alert"></div>
            <button type="submit" class="db-btn db-btn-primary w-100" data-db-report-send>Send privately</button>
            <p class="db-report-note">Only the reviewers for this part of Databook see it. You can follow it on <a href="{{ route('my.contributions') }}#reports">your contributions page</a>, and we'll email you when it's done.</p>
        </form>
        <div class="db-report-done" data-db-report-done hidden role="status">
            <p class="db-report-done-title"><i class="bi bi-check-circle" aria-hidden="true"></i> <span data-db-report-done-who>Sent</span></p>
            <p class="db-report-note" data-db-report-done-about></p>
            <p class="db-report-note">Track it on <a href="{{ route('my.contributions') }}#reports">your contributions page</a>. We'll email you when it's done.</p>
            <button type="button" class="db-btn db-btn-secondary db-btn-sm" data-db-report-again>Send something else</button>
        </div>
    @endif
</aside>
<script src="{{ asset('js/db-report.js') }}?v={{ filemtime(public_path('js/db-report.js')) }}" defer></script>
@endif
