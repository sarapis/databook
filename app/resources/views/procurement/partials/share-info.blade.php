{{-- "Share more information about this contract" (owner, 2026-10-21): on EVERY public
     contract page, in the left column. Anyone may send a message and an email address,
     signed out; they land in the one private store of reports (api modules/pagereports) and
     are triaged in the Workspace queue page-reports (Ops); only an ADMIN sees a sender's
     email (/admin/reports/{id}/reply-to). Nothing sent here is shown on any public page.
     Cloudflare Turnstile and the api's rate limits guard it (api routers/page_reports.py);
     with no site key the form is not offered
     and the box says so. Plus an offer to sign in and help, returning to this page.
     Owner, 2026-10-22: the sidebar must not scroll, so the rail holds a small card and the
     form opens in a modal.
     $shareRef: the contract as this page's URL names it. --}}
@php
    $shareSiteKey = (string) config('services.turnstile.site_key');
    $shareSignedIn = config('identity.enabled') && !empty($me ?? null);
    $shareBack = '/procurement/contract/' . rawurlencode((string) $shareRef);
    // A refused send returns with its input: reopen the form on it, error and all.
    $shareReopen = $shareSiteKey !== '' && session('share_error') && (old('message') !== null || old('email') !== null);
@endphp
<section id="share" class="db-card db-share-box" aria-labelledby="shareTitle">
    <div class="db-card-body">
        <h2 id="shareTitle" class="db-share-title"><i class="bi bi-envelope-paper" aria-hidden="true"></i> Share more information about this contract</h2>
        @if (session('share_ok'))
            <div class="db-alert db-alert-success mb-2" role="status"><div class="db-alert-body">{{ session('share_ok') }}</div></div>
        @endif
        @if (session('share_error') && !$shareReopen)
            <div class="db-alert db-alert-danger mb-2" role="alert"><div class="db-alert-body">{{ session('share_error') }}</div></div>
        @endif
        @if ($shareSiteKey !== '')
            <p class="db-share-lead">Know something the records do not show? Tell our team.</p>
            <button type="button" class="db-btn db-btn-primary db-btn-sm w-100" data-bs-toggle="modal" data-bs-target="#shareModal">
                <i class="bi bi-chat-left-text" aria-hidden="true"></i> Share information
            </button>
        @else
            <p class="db-share-lead mb-0">Sending a message from this page is temporarily unavailable. Please try again later.</p>
        @endif
        @if (config('identity.enabled') && !$shareSignedIn)
            <p class="db-share-signin mb-0"><a href="{{ route('identity.signin', ['return' => $shareBack]) }}">Sign in</a> to help collect and organize information about NYC government.</p>
        @endif
    </div>
</section>
@if ($shareSiteKey !== '')
    {{-- Moved to <body> on load: the sticky rail is its own stacking context, and a modal left
         inside it would sit UNDER Bootstrap's backdrop. --}}
    <div class="modal fade" id="shareModal" tabindex="-1" aria-labelledby="shareModalTitle" aria-hidden="true"
         @if ($shareReopen) data-share-reopen @endif>
        <div class="modal-dialog modal-dialog-centered">
            <div class="modal-content db-share-modal">
                <div class="modal-header">
                    <h2 class="modal-title db-share-title mb-0" id="shareModalTitle"><i class="bi bi-envelope-paper" aria-hidden="true"></i> Share more information about this contract</h2>
                    <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>
                </div>
                <form method="post" action="{{ route('procurement.contract.share', ['id' => $shareRef]) }}" class="db-share-form">
                    <div class="modal-body">
                        @if ($shareReopen)
                            <div class="db-alert db-alert-danger mb-2" role="alert"><div class="db-alert-body">{{ session('share_error') }}</div></div>
                        @endif
                        <p class="db-share-lead">Know something about this contract that the records do not show? Tell us. Our team reads every message. Your email stays private: we use it only to follow up with you.</p>
                        @csrf
                        <label for="shareMessage" class="form-label">Message</label>
                        <textarea id="shareMessage" name="message" class="db-input" rows="5" minlength="20" maxlength="4000" required>{{ old('message') }}</textarea>
                        <label for="shareEmail" class="form-label mt-2">Your email</label>
                        <input id="shareEmail" name="email" type="email" class="db-input" maxlength="254" autocomplete="email" required value="{{ old('email') }}">
                        {{-- Light (the site has no dark mode; "auto" followed the OS into a dark box), as wide
                             as the form, and shown ONLY when Cloudflare needs a click: most senders never see it
                             (owner, 2026-10-22). Rendered when the modal first opens: a hidden widget cannot
                             measure its width. Send waits for the token. --}}
                        <div id="shareTurnstile" class="cf-turnstile mt-2" data-sitekey="{{ $shareSiteKey }}" data-action="contract-share"
                             data-theme="light" data-size="flexible" data-appearance="interaction-only"></div>
                    </div>
                    <div class="modal-footer">
                        <button type="button" class="db-btn db-btn-outline db-btn-sm" data-bs-dismiss="modal">Cancel</button>
                        <button type="submit" id="shareSend" class="db-btn db-btn-primary db-btn-sm" disabled>Send</button>
                    </div>
                </form>
            </div>
        </div>
    </div>
    <script>
        (function () {
            var modal = document.getElementById('shareModal');
            document.body.appendChild(modal);
            var send = document.getElementById('shareSend'), rendered = false;
            function ready() { send.disabled = false; }
            function wait() { send.disabled = true; }
            function render() {
                if (rendered || !window.turnstile) return;
                var el = document.getElementById('shareTurnstile'), d = el.dataset;
                rendered = true;
                window.turnstile.render(el, {
                    sitekey: d.sitekey, action: d.action, theme: d.theme, size: d.size, appearance: d.appearance,
                    callback: ready, 'expired-callback': wait, 'error-callback': wait
                });
            }
            window.dbShareTurnstileLoaded = function () { if (modal.classList.contains('show')) render(); };
            modal.addEventListener('shown.bs.modal', function () { render(); document.getElementById('shareMessage').focus(); });
            if (modal.hasAttribute('data-share-reopen')) {
                document.addEventListener('DOMContentLoaded', function () { bootstrap.Modal.getOrCreateInstance(modal).show(); });
            }
        })();
    </script>
    <script src="https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit&onload=dbShareTurnstileLoaded" async defer></script>
@endif
