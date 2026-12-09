<?php

namespace App\Custom;

/**
 * The reader-facing words for the web estate's codes: one owner, so the Digital
 * tab and a host's page cannot describe the same row two ways.
 *
 * ⚠ EVIDENCE is in ladder order, strongest first, and must match
 * api/modules/webestate.EVIDENCE_RANK; the first four are PUBLISHED_EVIDENCE,
 * the only grades that say a component RUNS (test_web_estate_host_page.py).
 */
class WebEstateLabels
{
    /** code => [badge label, one-line explanation, badge class] */
    public const EVIDENCE = [
        'runtime'        => ['Loaded in a browser',        'A browser visiting the page requested it.', 'db-badge-success'],
        'header'         => ['Named in a response header', 'The server named it in an HTTP response header.', 'db-badge-success'],
        'form-action'    => ['A form submits to it',       'A form on the site posts to it.', 'db-badge-info'],
        'tag-src'        => ['Referenced by the page',     'The page’s markup or shipped code loads it.', 'db-badge-navy'],
        'cert-cotenancy' => ['Shares a certificate',       'The host’s TLS certificate also covers this vendor’s domain.', 'db-badge-neutral'],
        'inline-mention' => ['Named in page code',         'Its name appears in a script on the page.', 'db-badge-neutral'],
        'csp-declared'   => ['Allowed, not seen loading',  'The security policy permits it; nothing was seen loading from it.', 'db-badge-neutral'],
    ];

    public const PUBLISHED = ['runtime', 'header', 'form-action', 'tag-src'];

    public const COMPONENT_KIND = [
        'proprietary-saas' => 'Commercial service', 'infrastructure' => 'Infrastructure',
        'oss-library' => 'Open-source library', 'oss-platform' => 'Open-source platform',
    ];

    // The Explorer's own states (nyc-web-inventory src/app.js PK_VARIANT).
    public const PAGE_KIND = [
        'rendered' => 'Full page', 'thin' => 'Near-empty page', 'spa-shell' => 'Script-loaded app',
        'login-wall' => 'Login screen', 'redirect' => 'Redirects', 'error' => 'Error page',
        'blocked' => 'Refused the scanner', 'no-response' => 'Not publicly reachable',
    ];

    public const HOST_KIND = ['city-app' => 'City app', 'city-site' => 'City site', 'vendor-tenant' => 'Vendor-hosted'];

    public static function evidence(?string $code): array
    {
        return self::EVIDENCE[$code ?? ''] ?? [(string) $code, '', 'db-badge-neutral'];
    }

    public static function componentKind(?string $code): string
    {
        return self::COMPONENT_KIND[$code ?? ''] ?? ($code ?: '—');
    }
}
