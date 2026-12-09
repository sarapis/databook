<?php

namespace App\Identity;

use Illuminate\Http\Client\PendingRequest;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use RuntimeException;

/**
 * Authentik's API as the `databook-group-sync` service account
 * (deploy/authentik/blueprints/databook-signin.yaml), whose role holds exactly
 * the permissions AuthentikGroups and SigninMethods need. Shared by both.
 */
class AuthentikApi
{
    /**
     * The person's Authentik user, by the UUIDs their identities carry as `sub`
     * (sub_mode: user_uuid). ⚠ Never by email: a verified email names a person
     * in OUR database, but the IdP could hold an unrelated account with it.
     */
    public function userPk(int $personId): int
    {
        $subjects = DB::connection('accounts')->table('identity')
            ->where(['person_id' => $personId, 'issuer' => config('identity.issuer')])
            ->orderByDesc('last_seen_at')->pluck('subject');
        foreach ($subjects as $sub) {
            if (!preg_match('/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i', $sub))
                continue;   // a hashed subject from before sub_mode: user_uuid
            $resp = $this->http()->get($this->url('/core/users/'), ['uuid' => $sub]);
            if (!$resp->successful())
                throw new RuntimeException('Authentik user lookup failed: HTTP ' . $resp->status());
            $hit = $resp->json('results.0.pk');
            if ($hit)
                return (int) $hit;
        }
        throw new RuntimeException('this person has no Authentik account the sync can find; they must sign in once first');
    }

    /**
     * A single-use link that signs this Authentik user in through the brand's recovery flow,
     * databook-answer-link (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §8.1), good for $minutes. Minted at
     * the click on a suggestion email's /a/{token}, never stored. That flow never signs in a
     * privileged account; callers never ask for one either (AnswerLink).
     */
    public function recoveryLink(int $userPk, int $minutes = 5): string
    {
        $resp = $this->http()->post($this->url('/core/users/' . $userPk . '/recovery/'), ['token_duration' => 'minutes=' . $minutes]);
        $link = $resp->successful() ? $resp->json('link') : null;
        if (!is_string($link) || !str_contains($link, '/if/flow/databook-answer-link/'))
            throw new RuntimeException('Authentik did not make a sign-in link: HTTP ' . $resp->status());
        return $link;
    }

    public function url(string $path): string
    {
        $issuer = config('identity.issuer');
        $p = parse_url($issuer);
        $base = config('identity.internal_base')
            ?: $p['scheme'] . '://' . $p['host'] . (isset($p['port']) ? ':' . $p['port'] : '');
        return rtrim($base, '/') . '/api/v3' . $path;
    }

    public function http(): PendingRequest
    {
        $token = (string) config('identity.authentik_api_token');
        if ($token === '')
            throw new RuntimeException('no Authentik API token is configured (AUTHENTIK_API_TOKEN)');
        $req = Http::timeout((int) config('identity.http_timeout'))->acceptJson()->withToken($token);
        if (config('identity.internal_base')) {
            $p = parse_url(config('identity.issuer'));
            $req = $req->withHeaders([
                'Host' => $p['host'] . (isset($p['port']) ? ':' . $p['port'] : ''),
                'X-Forwarded-Proto' => $p['scheme'],
            ]);
        }
        return $req;
    }
}
