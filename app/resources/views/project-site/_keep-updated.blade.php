{{-- "Keep me updated about this project" (docs/PROJECT-UPDATES-PLAN.md §6): signed in, one click
     (their sign-in proved the address); signed out, an address and Turnstile, then one email
     whose link confirms it and signs them in. Either way the line under the button says they
     also join Databook's list (D8). $slug, $name; $subscribed when known. --}}
@php
    $signedIn = (bool) \App\Custom\DatabookAPI::userToken();
    $siteKey = (string) config('services.turnstile.site_key');
@endphp
<section class="ps-keep-updated" id="keep-updated" aria-labelledby="keep-updated-h">
    <h2 class="h5" id="keep-updated-h"><x-db.icon name="envelope-paper" class="me-1" /> Follow this project</h2>
    @if (session('updates_ok'))
        <x-db.alert tone="success" icon="check-circle" class="mb-2">{{ session('updates_ok') }}</x-db.alert>
    @elseif (session('updates_error'))
        <x-db.alert tone="danger" icon="exclamation-triangle" class="mb-2">{{ session('updates_error') }}</x-db.alert>
    @endif
    @if ($signedIn && ($subscribed ?? false))
        <p class="mb-1">You get {{ \App\Identity\Subscriptions::possessive($name) }} updates by email.</p>
        <p class="ps-muted small mb-0">Stop them in <a href="{{ route('my.notifications') }}#lists">your email settings</a>, or from any update.</p>
    @else
        <p class="ps-muted mb-2">An email when {{ $name }} posts an update. Nothing else.</p>
        <form method="post" action="{{ route('project-site.subscribe', ['project' => $slug]) }}" class="ps-keep-updated-form">
            @csrf
            @unless ($signedIn)
                <label for="ku-email" class="visually-hidden">Your email address</label>
                <input id="ku-email" type="email" name="email" class="form-control" required maxlength="320" autocomplete="email"
                       placeholder="you@example.org" value="{{ old('email') }}">
                @if ($siteKey !== '')
                    <div class="cf-turnstile mt-2" data-sitekey="{{ $siteKey }}" data-action="project-updates" data-size="flexible"></div>
                @endif
            @endunless
            <button type="submit" class="db-btn db-btn-primary mt-2">Follow this project</button>
        </form>
        <p class="ps-muted small mt-2 mb-0">You'll also get Databook's occasional newsletter. You can stop either one at any time.</p>
        @if (!$signedIn && $siteKey !== '')
            <script src="https://challenges.cloudflare.com/turnstile/v0/api.js" async defer></script>
        @endif
    @endif
</section>
