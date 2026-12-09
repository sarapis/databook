<?php

namespace App\Http\Middleware;

use Closure;
use Illuminate\Http\Request;

/**
 * The app-side gate for the logged-in workspace: `workspace:reviewer` on
 * /review/*, `workspace:admin` on /admin/*, `workspace:volunteer` on what a signed-in
 * person contributes through (docs/ACCESS-MODEL-PLAN.md: the verbs mean what
 * App\Identity\Access says). The api enforces the same rules on every call (org_admin.gate); this
 * decides what the app will even render, and it FAILS CLOSED in both modes:
 *
 *   identity ON:  a signed-in person with the role (admin covers reviewer; a
 *                 reviewer limited to one queue still reaches /review, and the
 *                 api narrows them to their queue). Signed out = sign in.
 *   identity OFF: 403 (404 for the volunteer surfaces), whatever the request
 *                 carries. ⚠ Never PHP_AUTH_USER / REMOTE_USER: PHP fills
 *                 PHP_AUTH_USER from ANY `Authorization: Basic …` header, verified
 *                 or not, and no nginx basic auth fronts these routes any more, so
 *                 that check let anyone in (review 2026-11-14 L30; owner ruling:
 *                 workspace routes refuse while identity is off). The app holds the
 *                 machine key: this is what stands between the public and
 *                 unreviewed model output — WorkspaceTest, ReviewGateTest.
 */
class RequireWorkspaceRole
{
    public function handle(Request $request, Closure $next, string $role)
    {
        if (!config('identity.enabled')) {
            // Contributing has no meaning without a person to credit: those
            // surfaces do not exist while identity is off, like /my/account.
            abort_if($role === 'volunteer', 404);
            abort(403);
        }

        $me = $request->attributes->get('me');
        if (!$me) {
            // Only a GET can come back here after sign-in; a POST would replay. The
            // return keeps the QUERY: a shared, filtered queue link must land filtered
            // (2026-10-07; Identity::safeReturn checks it).
            return $request->isMethod('get')
                ? redirect()->route('identity.signin', ['return' => $request->getRequestUri()])
                : abort(401);
        }
        abort_unless(self::holds($me['roles'] ?? [], $role), 403);
        return $next($request);
    }

    /** Whether these roles open a surface gated on `$role`. One rule, shared by
     *  the views that decide what to offer. */
    public static function holds(array $roles, string $role): bool
    {
        // `$roles` is me['roles'] (App\Identity\Access::roles): the site levels, the project
        // levels held anywhere, vendor-review, pro. The api narrows by project and queue.
        if ($role === 'person')
            return true;
        if (in_array('admin', $roles, true))
            return true;
        return match ($role) {
            // Contributing is open to everyone signed in (docs/ACCESS-MODEL-PLAN.md D10).
            'volunteer' => true,
            // The review workspace: a Manager somewhere decides their projects' queues, a
            // Moderator moderates every site's content (D1, D11).
            // ('reviewer' itself: a legacy reviewer grant, read until the migration.)
            'reviewer' => (bool) array_intersect(['manager', 'project-admin', 'moderator', 'reviewer'], $roles),
            'trusted', 'manager' => (bool) array_intersect(['manager', 'project-admin'], $roles),
            'member' => (bool) array_intersect(['member', 'manager', 'project-admin'], $roles),
            'project-admin' => in_array('project-admin', $roles, true),
            'moderator' => in_array('moderator', $roles, true),
            'ai' => in_array('ai', $roles, true),
            // Vendor HQ: Managers of the project that governs it (Access::roles adds the name).
            'vendor-review' => in_array('vendor-review', $roles, true),
            // Pro is parked (D4): a pro grant, or admin (returned above).
            'pro' => in_array('pro', $roles, true),
            default => false,
        };
    }
}
