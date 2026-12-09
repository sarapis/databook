<?php

/*
 * Sign-in through Databook's identity provider (docs/VOLUNTEER-ANNOTATION-PLAN.md
 * §4.1, decisions 13-19). The IdP is Authentik at accounts.databook.nyc
 * (docs/IDP-SPIKE-2026-09-28.md); this app is an ordinary OIDC client of it,
 * authorization code + PKCE, exactly like any other client would be.
 *
 * ⚠ OFF unless IDENTITY_ENABLED is true. Off, every route below 404s and the
 * menubar shows no sign-in link, so this can ship before the IdP exists.
 */

return [
    'enabled' => (bool) env('IDENTITY_ENABLED', false),

    // The issuer as the BROWSER sees it, and as it appears in every token's
    // `iss`. Authentik (issuer_mode: global) builds it from the request host.
    'issuer' => rtrim((string) env('OIDC_ISSUER', 'https://accounts.databook.nyc'), '/') . '/',

    // Discovery is per application in Authentik even with a global issuer.
    'discovery_path' => env('OIDC_DISCOVERY_PATH', '/application/o/databook-web/.well-known/openid-configuration'),

    // ⚠ Where THIS container reaches the IdP, when that differs from the issuer
    // (on the box: http://authentik-server:9000 over the Docker network). Every
    // back-channel call sends the issuer's Host header, so Authentik builds the
    // same URLs and the same `iss` it shows the browser. Unset = the issuer.
    'internal_base' => env('OIDC_INTERNAL_BASE'),

    // Authentik's sign-up flow (deploy/authentik/blueprints/databook-enrollment.yaml): the
    // public Workspace page's "Create your account" opens it directly. When it ends (the
    // emailed confirmation) Authentik lands the person on /my/account (#551).
    'signup_url' => env('IDENTITY_SIGNUP_URL',
        rtrim((string) env('OIDC_ISSUER', 'https://accounts.databook.nyc'), '/') . '/if/flow/databook-enrollment/'),
    // The sign-up for someone suggested to answer ONE question (R1,
    // databook-answer-enrollment.yaml): reached only with an invitation made for it.
    'answer_signup_url' => env('IDENTITY_ANSWER_SIGNUP_URL',
        rtrim((string) env('OIDC_ISSUER', 'https://accounts.databook.nyc'), '/') . '/if/flow/databook-answer-enrollment/'),
    'client_id' => env('OIDC_CLIENT_ID', 'databook-web'),
    'client_secret' => env('OIDC_CLIENT_SECRET', ''),
    'redirect_uri' => env('OIDC_REDIRECT_URI', 'https://databook.nyc/auth/callback'),
    // databook_profile: the sign-up answers (affiliation, interests, why), for
    // the admin approving the person (blueprint mapping `databook-profile`).
    // offline_access: a refresh token, so an expired access token is renewed in the
    // background instead of signing the person out (LoadIdentity; owner, 2026-11-09).
    'scopes' => 'openid profile email databook_profile offline_access',

    // Discovery and the signing keys change rarely; a rotated key id that is not
    // in the cached set forces one refetch (OidcClient::keys).
    // The group sync (App\Identity\AuthentikGroups): the databook-group-sync
    // service account's API token (deploy/authentik/blueprints/databook-signin.yaml).
    // Base = internal_base, else the issuer's origin. Empty token = a grant of
    // reviewer/admin is REFUSED (fail closed), since the IdP could not enforce
    // decision 17 for that person.
    'authentik_api_token' => env('AUTHENTIK_API_TOKEN', ''),
    // Grant -> the Authentik group whose members may not sign in by email link.
    // Admin, always (App\Identity\SigninStrength::FIXED).
    // Owner, 2026-11-06 (kept by docs/ACCESS-MODEL-PLAN.md D13): only site admins need strong
    // sign-in, and this is the ONE group the app fills. databook-reviewers stays in the IdP's deny
    // policies (empty, holds no one new); databook-strong-signin, the old per-role switch's group,
    // is retired from them (empty on prod 2026-11-23: identity:signin-groups removed nobody).
    'privileged_groups' => ['admin' => 'databook-admins'],

    // The privacy note and user terms (resources/legal/*.md, served at
    // /about/privacy and /about/terms). OFF until the owner approves the
    // text: they 404 unless TERMS_PUBLISHED, a contact address is set, AND no
    // [[OWNER: ...]] marker is left in the text (App\Http\Controllers\Legal).
    // Independent of IDENTITY_ENABLED: Google's OAuth consent screen needs the
    // privacy URL live before the Google app can even be created.
    'terms_published' => (bool) env('TERMS_PUBLISHED', false),
    'contact_email' => env('PRIVACY_CONTACT_EMAIL', ''),

    'metadata_ttl' => 3600,
    'http_timeout' => 8,
    'leeway' => 60,
];
