<?php

namespace App\Http\Middleware;

use App\Custom\WorkspaceProjects;
use Closure;
use Illuminate\Http\Request;

/**
 * `project-member:<project>`: a page for a project's MEMBERS only (WorkspaceProjects::member:
 * a grant scoped to the project, or admin), such as Databook Ops' Data health (owner,
 * 2026-11-04: members only, on the Ops site). `project-member:<project>,manager` (or
 * `,project-admin`) asks for that level instead: Ops' Security analysis and the org register's
 * writes (owner, 2026-11-24; docs/WORKSPACE-REGROUP-PLAN.md §4). The app's own gate, so the page stays closed
 * whatever the site's content says (SiteArtifact's members-only list is the api's, and
 * applies only once the site lists the page).
 *   - signed out: a GET goes to sign-in and comes back; anything else is 401;
 *   - signed in, not a member: 404, as a members-only page is to a non-member (SiteArtifact);
 *   - identity off: 403, as `workspace:` does (never PHP_AUTH_USER: PHP fills it from any
 *     `Authorization: Basic` header; review 2026-11-14 L30).
 */
class RequireProjectMember
{
    public function handle(Request $request, Closure $next, string $project, string $level = 'member')
    {
        if (!config('identity.enabled'))
            abort(403);
        $me = $request->attributes->get('me');
        if (!$me)
            return $request->isMethod('get')
                ? redirect()->route('identity.signin', ['return' => $request->getRequestUri()])
                : abort(401);
        $holds = match ($level) {
            'member' => WorkspaceProjects::member($me, $project),
            'manager' => WorkspaceProjects::manager($me, $project),
            'project-admin' => WorkspaceProjects::projectAdmin($me, $project),
        };
        abort_unless($holds, 404);
        $response = $next($request);
        if (method_exists($response, 'header'))
            $response->header('Cache-Control', 'private, no-store');
        return $response;
    }
}
