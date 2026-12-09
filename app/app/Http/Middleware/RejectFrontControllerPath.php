<?php

namespace App\Http\Middleware;

use Closure;
use Illuminate\Http\Request;

/**
 * 404 any request that names the front controller in its path (`/index.php/…`).
 *
 * ⚠⚠ THIS CLOSED A LIVE AUTH BYPASS (2026-09-25). The private areas (`/admin/`,
 * `/review/`) are gated ONLY by nginx `location` blocks, which match the URI
 * nginx sees. `/index.php/admin/orgs` matches none of them: it falls through to
 * `location /`, try_files hands it to PHP, and Laravel strips the script name
 * and routes it to `/admin/orgs`. Measured on prod through its own nginx:
 * `/admin/orgs` 401, `/index.php/admin/orgs` 200; `/review` 401,
 * `/index.php/review` 200.
 *
 * Nginx now refuses `/index.php/` too (conf.d/app.conf, ssl.conf). This is the
 * second layer, and the one that covers any FUTURE gate: a normal request has an
 * empty base URL, because no page on this site links through `/index.php`, so a
 * non-empty one can only mean the front controller was addressed on purpose.
 *
 * ⚠ Do not "fix" this by checking PHP_AUTH_USER or $remote_user: both are
 * parsed from the client's own Authorization header and are not validated on a
 * path nginx did not gate, so a forged `Basic` header would satisfy them.
 */
class RejectFrontControllerPath
{
    public function handle(Request $request, Closure $next)
    {
        if ($request->getBaseUrl() !== '') {
            abort(404);
        }
        return $next($request);
    }
}
