<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use Illuminate\Support\Str;

/**
 * The web-estate SECURITY analysis: a page of the Databook Ops site for its Managers and
 * Project admins, and site admins (owner, 2026-11-24; admins only from 2026-10-07; docs/
 * WORKSPACE-REGROUP-PLAN.md §4). A per-host security posture is a target list.
 *
 *   /sites/ops/security        every agency with hosts, its posture in counts
 *   /sites/ops/security/{id}   one agency's hosts and their headers
 *
 * Gated twice: the route (project-member:ops,manager) and the api, which requires the same of
 * the signed-in person's own token (routers/web_estate_security.py). /admin/security* 301 here. Until 2026-10-07 the one
 * page lived at /o/{id}-{slug}/digital/security behind an nginx password; those paths
 * now 301 here. Nothing here is cached by a browser or an edge.
 */
class SecurityAdmin extends Controller
{
    public function index()
    {
        abort_unless(config('identity.enabled'), 404);
        [$status, $body] = DatabookAPI::adminReq('/restricted/web-estate/agencies', 'get', null, 20);
        $ok = $status === 200 && is_array($body) && ($body['available'] ?? false);
        return response()->view('maintenance.security-index', [
            'pagetitle' => 'Security analysis (restricted)',
            'data' => $ok ? ($body['agencies'] ?? []) : null,
            'scan' => $ok ? ($body['scan'] ?? []) : [],
            'apiStatus' => $status,
        ])->header('Cache-Control', 'private, no-store')->header('X-Robots-Tag', 'noindex, nofollow');
    }

    public function show($id)
    {
        abort_unless(config('identity.enabled'), 404);
        $org = (new Organizations())->fetchOrgForSecurity((int) $id);
        abort_unless($org, 404);
        [$status, $body] = DatabookAPI::adminReq('/restricted/web-estate/agency/' . (int) $id, 'get', null, 20);
        $sec = ($status === 200 && is_array($body) && ($body['available'] ?? false)) ? $body : null;
        $dispName = $org['name'];
        return response()->view('maintenance.security', [
            'id' => (int) $id,
            'org' => $org,
            'dispName' => $dispName,
            'sec' => $sec,
            'apiStatus' => $status,
            'tabUrl' => route('orgSection', ['id' => $id, 'orgslug' => Str::slug($org['name'], '-'), 'section' => 'digital']),
            'pagetitle' => "{$dispName} web security (restricted)",
        ])->header('Cache-Control', 'private, no-store')->header('X-Robots-Tag', 'noindex, nofollow');
    }
}
