{{-- The footer newsletter's Cloudflare Turnstile (review 2026-11-14 L14, owner): a signup needs
     its token, checked by the api before the caps are counted (App\Custom\NewsletterAPI). Only
     the slot is in the page: script.js loads Turnstile and renders it here when the email box
     is first focused, so no page pays for it up front. No site key = no slot, and the signup
     says it is unavailable (the api would refuse anyway: it fails closed). --}}
@php
    $newsletterSiteKey = (string) config('services.turnstile.site_key');
@endphp
@if ($newsletterSiteKey !== '')
    <div id="newsletter-turnstile" class="db-newsletter-turnstile" data-sitekey="{{ $newsletterSiteKey }}" data-action="newsletter"></div>
@endif
