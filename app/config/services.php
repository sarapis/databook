<?php

return [

    /*
    |--------------------------------------------------------------------------
    | Third Party Services
    |--------------------------------------------------------------------------
    |
    | This file is for storing the credentials for third party services such
    | as Mailgun, Postmark, AWS and more. This file provides the de facto
    | location for this type of information, allowing packages to have
    | a conventional file to locate the various service credentials.
    |
    */

    'mailgun' => [
        'domain' => env('MAILGUN_DOMAIN'),
        'secret' => env('MAILGUN_SECRET'),
        'endpoint' => env('MAILGUN_ENDPOINT', 'api.mailgun.net'),
    ],

    // Cloudflare Turnstile's SITE key (public: it is in the page), for the contract pages'
    // "Share more information" form. The SECRET is the api's (TURNSTILE_SECRET), which
    // verifies every token. Unset = the form is not offered (the api refuses anyway).
    'turnstile' => [
        'site_key' => env('TURNSTILE_SITE_KEY', ''),
    ],

    // The Sarapis Resend account's API (docs/PROJECT-UPDATES-PLAN.md §5, App\Custom\ResendContacts):
    // a FULL-access key, Databook's segment, and the webhook's signing secret, all in
    // secrets/app-mail.env. Unset key = Resend is not touched (Databook's rows still work).
    'resend' => [
        'key' => env('RESEND_API_KEY', ''),
        'segment' => env('RESEND_SEGMENT_ID', ''),
        'webhook_secret' => env('RESEND_WEBHOOK_SECRET', ''),
        // Answering by reply (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §10): the subdomain whose MX is
        // Resend's receiving, e.g. reply.databook.nyc. Unset = off: suggestion emails carry no reply
        // address and say nothing about replying.
        'reply_domain' => env('RESEND_REPLY_DOMAIN', ''),
        // The key that fetches a reply's text from Resend's receiving API (Full access: Resend has no
        // narrower one for it). Its OWN setting, so answering by reply never switches on the contact
        // sync that RESEND_API_KEY turns on (App\Custom\ResendContacts, the shared Sarapis account).
        'receiving_key' => env('RESEND_RECEIVING_KEY', ''),
        // Databook Updates (owner, 2026-11-15: account holders, a segment they can leave): its own
        // switch and segment, so it syncs without RESEND_API_KEY turning on the newsletter's sync.
        'updates_key' => env('RESEND_UPDATES_KEY', ''),
        'updates_segment' => env('RESEND_UPDATES_SEGMENT_ID', ''),
    ],

    'postmark' => [
        'token' => env('POSTMARK_TOKEN'),
    ],

    'ses' => [
        'key' => env('AWS_ACCESS_KEY_ID'),
        'secret' => env('AWS_SECRET_ACCESS_KEY'),
        'region' => env('AWS_DEFAULT_REGION', 'us-east-1'),
    ],

    /*
     | Payload CMS (Sarapis multi-brand) — source for blog articles.
     | Read via config() not env(), because the image runs `artisan config:cache`
     | (env() returns null at runtime once config is cached).
     */
    'payload' => [
        'url' => env('PAYLOAD_URL', 'https://next.sarapis.org'),
        'site_key' => env('PAYLOAD_SITE_KEY', 'databook'),
    ],

];
