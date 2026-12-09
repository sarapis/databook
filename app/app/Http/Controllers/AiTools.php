<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Http\Middleware\RequireWorkspaceRole;
use Illuminate\Http\Request;

/**
 * /my/ai-tools, "Your own AI tool" (owner, 2026-10-06): how to use Databook's public
 * MCP server from Claude Code or another client, on the person's own model and
 * credits, their personal MCP keys (api/routers/mcp_keys.py), and the answers they
 * filed from it (the MCP tool file_answer; api routers/answers.py).
 *
 * The MCP is OPEN without a key (60 requests a minute per address); a key lifts that
 * to 300 a minute and can be revoked. Any approved person may hold keys, the same
 * people who may ask (the api checks it again itself).
 *
 * ⚠ A new key is shown ONCE, in the response to the POST that created it: never
 * flashed, never stored in the session, never cached (Cache-Control: no-store).
 */
class AiTools extends Controller
{
    public const ENDPOINT = 'https://api.databook.nyc/mcp';
    public const ANON_PER_MIN = 60;
    public const KEY_PER_MIN = 300;

    public function show(Request $request)
    {
        // Like /my: no page without identity, and a signed-out visitor signs in first.
        abort_unless(config('identity.enabled'), 404);
        if (!$request->attributes->get('me'))
            return redirect()->route('identity.signin', ['return' => '/my/ai-tools']);
        return $this->page($request);
    }

    public function create(Request $request)
    {
        abort_unless(config('identity.enabled'), 404);
        $me = $request->attributes->get('me');
        abort_unless($me && RequireWorkspaceRole::holds($me['roles'], 'person'), 403);
        $label = mb_substr(trim($request->textInput('label', '')), 0, 80);
        [$status, $body] = DatabookAPI::adminReq('/account/mcp-keys', 'post', ['label' => $label === '' ? null : $label]);
        if ($status === 200 && is_string($body['key'] ?? null))
            return $this->page($request, newKey: $body);
        $why = $status === 409 && is_string($body['detail'] ?? null)
            ? $body['detail'] : 'The key was not created. Please try again.';
        return $this->page($request, error: $why);
    }

    public function revoke(Request $request, int $key)
    {
        abort_unless(config('identity.enabled'), 404);
        $me = $request->attributes->get('me');
        abort_unless($me && RequireWorkspaceRole::holds($me['roles'], 'person'), 403);
        [$status] = DatabookAPI::adminReq('/account/mcp-keys/' . $key . '/revoke', 'post', []);
        return redirect()->route('my.ai-tools')->with('ai_tools_notice',
            $status === 200 ? 'Key revoked. A tool still using it is refused from now on (within a minute).'
                            : 'That key could not be revoked. It may already be revoked.');
    }

    /** Disconnect one assistant from a project site (decision 47). Their own only: the api checks. */
    public function disconnect(Request $request, string $id)
    {
        abort_unless(config('identity.enabled'), 404);
        [$status] = DatabookAPI::adminReq('/oauth/connections/' . (int) $id . '/revoke', 'post', []);
        return redirect()->to(route('my.ai-tools') . '#connections')->with('ai_tools_notice',
            $status === 200 ? 'Disconnected. That assistant can no longer use the project as you.'
                            : 'That connection could not be found. It may already be disconnected.');
    }

    private function page(Request $request, ?array $newKey = null, ?string $error = null)
    {
        abort_unless(config('identity.enabled'), 404);
        $me = $request->attributes->get('me');
        $mayKey = $me && RequireWorkspaceRole::holds($me['roles'], 'person');
        $keys = null;
        $max = 5;
        if ($mayKey) {
            [$status, $body] = DatabookAPI::adminReq('/account/mcp-keys', 'get', null, 5);
            if ($status === 200 && is_array($body['keys'] ?? null)) {
                $keys = $body['keys'];
                $max = (int) ($body['max_active'] ?? 5);
            }
        }
        // The answers they filed from their own AI tool (file_answer), newest first.
        $filed = null;
        $filedToday = 0;
        $dailyAnswers = 100;
        if ($mayKey) {
            [$status, $body] = DatabookAPI::adminReq('/account/mcp-keys/answers', 'get', null, 5);
            if ($status === 200 && is_array($body['answers'] ?? null)) {
                $filed = $body['answers'];
                $filedToday = (int) ($body['today'] ?? 0);
                $dailyAnswers = (int) ($body['daily_limit'] ?? 100);
            }
        }
        // Assistants connected to a project site as this person (decision 47), any signed-in person.
        $connections = null;
        if ($me) {
            [$status, $body] = DatabookAPI::adminReq('/oauth/connections', 'get', null, 5);
            if ($status === 200 && is_array($body['connections'] ?? null))
                $connections = $body['connections'];
        }
        return response()->view('my.ai-tools', [
            'connections' => $connections,
            'pagetitle' => 'Your own AI tool',
            'mayKey' => $mayKey,
            'keys' => $keys,
            'maxActive' => $max,
            'newKey' => $newKey,
            'error' => $error,
            'endpoint' => self::ENDPOINT,
            'anonPerMin' => self::ANON_PER_MIN,
            'keyPerMin' => self::KEY_PER_MIN,
            'filed' => $filed,
            'filedToday' => $filedToday,
            'dailyAnswers' => $dailyAnswers,
        ])->header('Cache-Control', 'private, no-store');
    }
}
