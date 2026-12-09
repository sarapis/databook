<?php

namespace App\Http\Middleware;

use Closure;
use Illuminate\Http\Request;

/**
 * No other site may frame a Databook page (review 2026-11-20 L19d: over HTTPS nothing said
 * so, and any site could frame databook.nyc to trick a signed-in reader into a click).
 *
 * Set here, on every response, not in nginx: an nginx `add_header` at server level is dropped
 * in any location that has its own (the budget, NYCHA, tile and logo blocks have), and only
 * the port-80 block ever set it. Our own frames are same-origin (the maps' `?embed=map`
 * panel, a project site's framed artifacts), so SAMEORIGIN keeps them working.
 *
 * A response that already decides (SiteConnect's DENY, a sandboxed project file's CSP
 * `frame-ancestors`) is left as it is. Tests\Feature\FrameOptionsTest.
 */
class FrameOptions
{
    public function handle(Request $request, Closure $next)
    {
        $response = $next($request);
        $h = $response->headers;
        if (!$h->has('X-Frame-Options') && !str_contains(strtolower((string) $h->get('Content-Security-Policy')), 'frame-ancestors'))
            $h->set('X-Frame-Options', 'SAMEORIGIN');
        return $response;
    }
}
