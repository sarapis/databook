<?php

namespace App\Custom;

/**
 * Where a public page's "Security Analysis" button goes (owner, 2026-10-07): for someone
 * who may read it, straight to the agency's page (/sites/ops/security/{id}); for everyone else
 * null, and the page keeps its contact-form link. A per-host security posture is a target
 * list: no one else is ever given its address. Who may read it: a Manager or Project admin of
 * Databook Ops, or a site admin (owner, 2026-11-24, was admins only; the page's gate and the
 * api's are the same, routers/web_estate_security.py). The method keeps its name for its callers.
 */
class SecurityLink
{
    public static function forAdmin($orgId): ?string
    {
        $me = config('identity.enabled') ? request()->attributes->get('me') : null;
        if (!$me || !WorkspaceProjects::manager($me, ProjectSites::OPS) || !preg_match('/^[0-9]{1,10}$/', (string) $orgId))
            return null;
        return route('maintenance.security.show', ['id' => (int) $orgId]);
    }
}
