<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\WorkspaceProjects;
use Illuminate\Http\Request;

/**
 * /connect/authorize: a person lets an AI assistant (claude.ai, Claude Desktop, any MCP
 * client) use ONE project site as them (PROJECT-SITES-PLAN decision 47; the api's
 * routers/site_connector.py holds the rules). This page is the OAuth authorization
 * endpoint: the person signs in here, sees which assistant asks for which project and
 * what it may do, and allows or refuses.
 *
 * ⚠ Nothing is sent to a redirect_uri the client did not register: an unknown client or
 *   an unregistered address gets an error PAGE, never a redirect (an open redirect).
 * ⚠ The code comes from the api, made for the person behind the session (their token);
 *   this page never mints one itself.
 * ⚠ What the page says it may do must stay true: a MANAGER's token also gets create_task
 *   and update_task (api/routers/site_tasks.connector_tools, read_only=False) once the site
 *   has tasks on, so for a manager the page names them (review 2026-11-14 M19, owner ruling)
 *   — WorkspaceProjects::manager, the twin of projectsites.project_access; SiteConnectTest.
 */
class SiteConnect extends Controller
{
    private const PARAMS = ['response_type', 'client_id', 'redirect_uri', 'state', 'code_challenge',
                            'code_challenge_method', 'resource', 'scope'];

    public function show(Request $request)
    {
        abort_unless(config('identity.enabled'), 404);
        if (!$request->attributes->get('me'))
            return redirect()->route('identity.signin', ['return' => $request->getRequestUri()]);
        [$p, $client, $site, $error] = $this->checked($request);
        if ($error !== null)
            return $this->failed($error);
        if (($p['response_type'] ?? '') !== 'code')
            return $this->back($p, ['error' => 'unsupported_response_type']);
        return response()->view('connect.authorize', [
            'pagetitle' => 'Connect ' . $client['client_name'],
            'p' => $p, 'client' => $client, 'site' => $site, 'me' => $request->attributes->get('me'),
            'manager' => WorkspaceProjects::manager($request->attributes->get('me'), $site['slug']),
            'destination' => self::destination($p['redirect_uri']),
        ])->header('Cache-Control', 'no-store')->header('X-Frame-Options', 'DENY');
    }

    public function decide(Request $request)
    {
        abort_unless(config('identity.enabled'), 404);
        abort_unless($request->attributes->get('me'), 401);
        [$p, , $site, $error] = $this->checked($request);
        if ($error !== null)
            return $this->failed($error);
        if ($request->input('decision') !== 'allow')
            return $this->back($p, ['error' => 'access_denied', 'error_description' => 'The person did not allow it.']);
        [$status, $body] = DatabookAPI::adminReq('/oauth/codes', 'post', [
            'client_id' => $p['client_id'], 'redirect_uri' => $p['redirect_uri'], 'resource' => $p['resource'] ?? '',
            'project' => $site['slug'], 'code_challenge' => $p['code_challenge'] ?? '',
            'code_challenge_method' => $p['code_challenge_method'] ?? '',
        ], 15);
        if ($status !== 200 || !is_string($body['code'] ?? null)) {
            $d = $body['detail'] ?? [];
            return $this->back($p, ['error' => is_array($d) && is_string($d['error'] ?? null) ? $d['error'] : 'server_error',
                                    'error_description' => is_array($d) && is_string($d['error_description'] ?? null)
                                        ? $d['error_description'] : 'Databook could not complete the connection.']);
        }
        return $this->back($p, ['code' => $body['code'], 'iss' => (string) ($body['issuer'] ?? '')]);
    }

    /**
     * [params, client, site, error]: the client must be registered, the redirect_uri one it
     * registered, and the resource a project site with a live, public version.
     */
    private function checked(Request $request): array
    {
        $p = [];
        foreach (self::PARAMS as $k)
            if (is_string($request->input($k)))
                $p[$k] = $request->input($k);
        $id = $p['client_id'] ?? '';
        if (!preg_match('/^dbc_[A-Za-z0-9_-]{10,40}$/', $id))
            return [$p, null, null, 'This connection request names no assistant Databook knows. Start again from your assistant.'];
        [$status, $client] = DatabookAPI::adminReq('/oauth/clients/' . rawurlencode($id), 'get', null, 10);
        if ($status !== 200 || !is_array($client) || !is_array($client['redirect_uris'] ?? null))
            return [$p, null, null, 'This connection request names no assistant Databook knows. Start again from your assistant.'];
        if (!in_array($p['redirect_uri'] ?? '', $client['redirect_uris'], true))
            return [$p, null, null, 'This connection request would send you somewhere the assistant did not register. Nothing was shared.'];
        $slug = null;
        // The resource is this site's connector address: https://<this host>/sites/<slug>/mcp.
        $r = parse_url((string) ($p['resource'] ?? ''));
        if (is_array($r) && ($r['host'] ?? null) === $request->getHost() && !isset($r['query'])
            && preg_match('#^/sites/([a-z0-9][a-z0-9\-]{0,62})/mcp/?$#', (string) ($r['path'] ?? ''), $m))
            $slug = $m[1];
        if ($slug === null)
            return [$p, $client, null, 'This connection request does not name a Databook project. Add the project\'s address, ending in /mcp, to your assistant.'];
        $live = DatabookAPI::reqOCE('/project-sites/' . rawurlencode($slug), 5);
        // A private site (phase 5) answers only its members: ask again as this person.
        if (!is_array($live) || !isset($live['manifest']))
            $live = DatabookAPI::siteReq('/project-sites/' . rawurlencode($slug), 5);
        if (!is_array($live) || !isset($live['manifest']))
            return [$p, $client, null, 'There is no project at that address.'];
        $proj = $live['manifest']['project'] ?? [];
        return [$p, $client, ['slug' => $slug, 'name' => $proj['name'] ?? $slug, 'tagline' => $proj['tagline'] ?? '',
                              'tasks' => ProjectSite::tasksOn($live)], null];
    }

    /**
     * Where Allow sends the connection, for the page to state: any client registers itself
     * and names itself (open registration), so its name proves nothing; the host it
     * registered is the one thing the person can check. ['host', 'local'].
     */
    private static function destination(string $uri): array
    {
        $host = parse_url($uri, PHP_URL_HOST);
        if (!is_string($host) || $host === '')
            return ['host' => $uri, 'local' => false];
        $host = strtolower(trim($host, '[]'));
        return ['host' => $host, 'local' => in_array($host, ['localhost', '127.0.0.1', '::1'], true)];
    }

    /** Back to the client's REGISTERED redirect_uri, with the result and its state. */
    private function back(array $p, array $result)
    {
        $q = array_filter($result + ['state' => $p['state'] ?? null], fn ($v) => $v !== null && $v !== '');
        $uri = $p['redirect_uri'];
        return redirect()->away($uri . (str_contains($uri, '?') ? '&' : '?') . http_build_query($q));
    }

    private function failed(string $why)
    {
        return response()->view('connect.failed', ['pagetitle' => 'Connection refused', 'why' => $why], 400)
            ->header('Cache-Control', 'no-store');
    }
}
