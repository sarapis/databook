<?php

namespace App\Http\Middleware;

use App\Custom\SiteShell;
use Closure;
use Illuminate\Http\Request;

/**
 * A page drawn in the site shell is the signed-in person's own: never stored by a
 * shared cache, so it can never be served to someone signed out (plan §5). Runs
 * after LoadIdentity, which puts `me` on the request.
 */
class SiteShellPrivate
{
    public function handle(Request $request, Closure $next)
    {
        $response = $next($request);
        if (SiteShell::on($request->attributes->get('me'), $request)) {
            // Keep a page's own no-transform (a key page's: SharedPage::headers): replacing it let
            // Cloudflare inject its beacon into a preview page (review 2026-11-22 S6).
            $keep = str_contains((string) $response->headers->get('Cache-Control'), 'no-transform') ? ', no-transform' : '';
            $response->headers->set('Cache-Control', 'private, no-store' . $keep);
            $response->headers->set('Vary', trim(($response->headers->get('Vary') ? $response->headers->get('Vary') . ', ' : '') . 'Cookie'));
        }
        return $response;
    }
}
