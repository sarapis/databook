<?php

namespace App\Http\Middleware;

use App\Identity\ViewAs;
use Closure;
use Illuminate\Http\Request;

/**
 * While an admin views as someone (App\Identity\ViewAs), nothing changes: every
 * request but GET/HEAD/OPTIONS is refused, except ending the view and signing out.
 * Databook's GETs write nothing by convention (a mail scanner's GET confirms
 * nothing: routes/web.php), so this is the whole write surface. The exceptions
 * are read receipts ("mark seen" on /my, a site task), which skip
 * themselves while viewing (review 2026-11-14 M1; test_view_as_api.py). The api refuses
 * writes on its own too (api/main.py, refuse_writes_while_viewing_as), from the marker header every call
 * made while viewing carries.
 *
 * Runs in the `web` group right after LoadIdentity, which decides whether a view is
 * in progress.
 */
class ViewAsReadOnly
{
    /** The only routes a view may POST to. */
    public const WRITABLE = ['view-as.stop', 'identity.signout'];

    public function handle(Request $request, Closure $next)
    {
        if (!ViewAs::active($request) || in_array($request->method(), ['GET', 'HEAD', 'OPTIONS'], true))
            return $next($request);
        if (in_array(optional($request->route())->getName(), self::WRITABLE, true))
            return $next($request);
        $name = $request->attributes->get('me')['name'] ?? 'someone';
        $message = "You're viewing as $name: nothing can be changed. Stop viewing to make changes.";
        if ($request->expectsJson())
            return response()->json(['detail' => $message, 'view_as' => true], 403);
        abort(403, $message);
    }
}
