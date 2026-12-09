<?php

namespace App\Identity;

use Firebase\JWT\JWK;
use Firebase\JWT\JWT;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Str;
use RuntimeException;
use stdClass;

/**
 * databook.nyc as an OpenID Connect client of accounts.databook.nyc
 * (authorization code + PKCE S256). One class owns every protocol decision,
 * so the controller never touches a token.
 *
 * ⚠ What firebase/php-jwt checks and what it does NOT. It verifies the
 * signature against the IdP's published keys, the algorithm (RS256 only, taken
 * from the key, never from the token's header) and exp/nbf/iat. It does NOT
 * check iss, aud, azp, nonce or the logout-token rules. Every one of those is
 * checked below, and each has a test that reintroduces its absence
 * (tests/Feature/IdentityTest.php).
 */
class OidcClient
{
    private const LOGOUT_EVENT = 'http://schemas.openid.net/event/backchannel-logout';

    public function issuer(): string
    {
        return config('identity.issuer');
    }

    /** The discovery document, cached. */
    public function metadata(): array
    {
        return Cache::remember('oidc:metadata', config('identity.metadata_ttl'), function () {
            $url = $this->issuerOrigin() . config('identity.discovery_path');
            $doc = $this->http()->get($this->internal($url))->throw()->json();
            foreach (['authorization_endpoint', 'token_endpoint', 'jwks_uri', 'issuer'] as $k)
                if (empty($doc[$k]))
                    throw new RuntimeException("discovery document has no $k");
            // ⚠ The discovery document's issuer must be the one this app is
            // configured to trust. A mismatch means every token would fail `iss`
            // anyway; failing here says why.
            if (rtrim($doc['issuer'], '/') . '/' !== $this->issuer())
                throw new RuntimeException("IdP reports issuer {$doc['issuer']}, configured {$this->issuer()}");
            return $doc;
        });
    }

    /**
     * Start a sign-in: the URL to send the browser to, plus the three values
     * that must survive in the session until the callback.
     *
     * @return array{url:string,state:string,nonce:string,verifier:string}
     */
    public function begin(): array
    {
        $state = Str::random(40);
        $nonce = Str::random(40);
        $verifier = rtrim(strtr(base64_encode(random_bytes(48)), '+/', '-_'), '=');
        $challenge = rtrim(strtr(base64_encode(hash('sha256', $verifier, true)), '+/', '-_'), '=');

        $url = $this->metadata()['authorization_endpoint'] . '?' . http_build_query([
            'response_type' => 'code',
            'client_id' => config('identity.client_id'),
            'redirect_uri' => config('identity.redirect_uri'),
            'scope' => config('identity.scopes'),
            'state' => $state,
            'nonce' => $nonce,
            'code_challenge' => $challenge,
            'code_challenge_method' => 'S256',
        ], '', '&', PHP_QUERY_RFC3986);

        return compact('url', 'state', 'nonce', 'verifier');
    }

    /**
     * Exchange the authorization code and return the VERIFIED ID token claims,
     * the raw ID token (kept only as the logout hint), and the access token the
     * app forwards to the api as `X-Databook-User` (the api verifies it itself).
     *
     * @return array{claims:stdClass,id_token:string,access_token:string,access_expires_at:?int,refresh_token:?string}
     */
    public function finish(string $code, string $verifier, string $nonce): array
    {
        $resp = $this->http()
            ->asForm()
            ->withBasicAuth(config('identity.client_id'), config('identity.client_secret'))
            ->post($this->internal($this->metadata()['token_endpoint']), [
                'grant_type' => 'authorization_code',
                'code' => $code,
                'redirect_uri' => config('identity.redirect_uri'),
                'code_verifier' => $verifier,
            ]);
        if (!$resp->successful())
            throw new RuntimeException('token endpoint refused the code: HTTP ' . $resp->status());
        $idToken = (string) $resp->json('id_token');
        if ($idToken === '')
            throw new RuntimeException('token response carried no id_token');

        $claims = $this->decode($idToken);
        $this->checkAudience($claims);
        if (!isset($claims->nonce) || !is_string($claims->nonce) || !hash_equals($nonce, $claims->nonce))
            throw new RuntimeException('ID token nonce does not match this sign-in');
        if (empty($claims->sub))
            throw new RuntimeException('ID token has no subject');

        // ⚠ FAILS CLOSED with no access token (review 2026-11-14 L1). The app forwards it as
        // X-Databook-User; a session without one called the api with the machine key ALONE,
        // which the api reads as its fully privileged legacy caller. A sign-in that cannot
        // name the person to the api is refused, as refresh() refuses one.
        $access = self::str($resp->json('access_token'));
        if ($access === null)
            throw new RuntimeException('token response carried no access_token');
        $expiresIn = (int) $resp->json('expires_in');
        return [
            'claims' => $claims,
            'id_token' => $idToken,
            'access_token' => $access,
            'access_expires_at' => $expiresIn > 0 ? time() + $expiresIn : null,
            'refresh_token' => self::str($resp->json('refresh_token')),
        ];
    }

    /**
     * Renew the access token with the refresh token (RFC 6749 §6). Authentik
     * issues a new refresh token each time; the old one may be spent, so the
     * caller keeps the one returned. Throws if the IdP refuses (the IdP session
     * ended: signed out elsewhere, or 30 days passed).
     *
     * @return array{access_token:string,access_expires_at:?int,refresh_token:string}
     */
    public function refresh(string $refreshToken): array
    {
        $resp = $this->http()
            ->asForm()
            ->withBasicAuth(config('identity.client_id'), config('identity.client_secret'))
            ->post($this->internal($this->metadata()['token_endpoint']), [
                'grant_type' => 'refresh_token',
                'refresh_token' => $refreshToken,
            ]);
        if (!$resp->successful())
            throw new RuntimeException('token endpoint refused the refresh: HTTP ' . $resp->status());
        $access = self::str($resp->json('access_token'));
        if ($access === null)
            throw new RuntimeException('refresh response carried no access_token');
        $expiresIn = (int) $resp->json('expires_in');
        return [
            'access_token' => $access,
            'access_expires_at' => $expiresIn > 0 ? time() + $expiresIn : null,
            'refresh_token' => self::str($resp->json('refresh_token')) ?? $refreshToken,
        ];
    }

    private static function str(mixed $v): ?string
    {
        return is_string($v) && $v !== '' ? $v : null;
    }

    /**
     * Verify an OIDC back-channel logout token (OpenID Connect Back-Channel
     * Logout 1.0 §2.6). Returns the claims; the caller acts on `sid`/`sub`.
     */
    public function verifyLogoutToken(string $token): stdClass
    {
        // ⚠ php-jwt fills $headers ONLY when handed a non-null object; passed
        // null it stays null, and every genuine logout token would fail `typ`.
        $headers = new stdClass();
        $claims = $this->decode($token, $headers);
        $this->checkAudience($claims);
        // The spec's typ, so an ID token can never be replayed as a logout.
        if (($headers->typ ?? null) !== 'logout+jwt')
            throw new RuntimeException('logout token has the wrong typ');
        $events = isset($claims->events) ? (array) $claims->events : [];
        if (!array_key_exists(self::LOGOUT_EVENT, $events))
            throw new RuntimeException('logout token carries no back-channel logout event');
        if (isset($claims->nonce))
            throw new RuntimeException('a logout token must not carry a nonce');
        if (empty($claims->sid) && empty($claims->sub))
            throw new RuntimeException('logout token names neither a session nor a subject');
        return $claims;
    }

    /** RP-initiated logout at the IdP, or null if it publishes no endpoint. */
    public function endSessionUrl(?string $idTokenHint): ?string
    {
        $end = $this->metadata()['end_session_endpoint'] ?? null;
        if (!$end)
            return null;
        return $idTokenHint ? $end . '?' . http_build_query(['id_token_hint' => $idTokenHint]) : $end;
    }

    // ── internals ──────────────────────────────────────────────────────────

    private function decode(string $jwt, ?stdClass &$headers = null): stdClass
    {
        JWT::$leeway = (int) config('identity.leeway');
        try {
            $claims = JWT::decode($jwt, $this->keys(false), $headers);
        } catch (\UnexpectedValueException $e) {
            // A key id we have not seen: the IdP may have rotated. Refetch ONCE.
            if (!str_contains($e->getMessage(), '"kid"'))
                throw $e;
            $claims = JWT::decode($jwt, $this->keys(true), $headers);
        }
        if (($claims->iss ?? null) === null || rtrim($claims->iss, '/') . '/' !== $this->issuer())
            throw new RuntimeException('token was issued by ' . ($claims->iss ?? 'nobody') . ', not ' . $this->issuer());
        return $claims;
    }

    private function checkAudience(stdClass $claims): void
    {
        $client = config('identity.client_id');
        $aud = is_array($claims->aud ?? null) ? $claims->aud : [($claims->aud ?? null)];
        if (!in_array($client, $aud, true))
            throw new RuntimeException('token is not addressed to ' . $client);
        // With several audiences the authorised party must be us (OIDC Core §3.1.3.7).
        if (count($aud) > 1 && ($claims->azp ?? null) !== $client)
            throw new RuntimeException('token has several audiences and azp is not ' . $client);
    }

    /** The IdP's signing keys, parsed; RS256 is the only algorithm accepted. */
    private function keys(bool $refresh): array
    {
        if ($refresh)
            Cache::forget('oidc:jwks');
        $jwks = Cache::remember('oidc:jwks', config('identity.metadata_ttl'), fn () =>
            $this->http()->get($this->internal($this->metadata()['jwks_uri']))->throw()->json());
        return JWK::parseKeySet($jwks, 'RS256');
    }

    private function issuerOrigin(): string
    {
        $p = parse_url($this->issuer());
        return $p['scheme'] . '://' . $p['host'] . (isset($p['port']) ? ':' . $p['port'] : '');
    }

    /** Rewrite a public IdP URL to where this container can reach it. */
    private function internal(string $url): string
    {
        $base = config('identity.internal_base');
        if (!$base || !str_starts_with($url, $this->issuerOrigin()))
            return $url;
        return rtrim($base, '/') . substr($url, strlen($this->issuerOrigin()));
    }

    private function http()
    {
        $p = parse_url($this->issuer());
        $req = Http::timeout((int) config('identity.http_timeout'))->acceptJson();
        // ⚠ Reaching the IdP over the Docker network, send the PUBLIC host and
        // scheme so Authentik builds the same URLs and the same `iss` the browser
        // sees. Without this every token fails the issuer check.
        if (config('identity.internal_base'))
            $req = $req->withHeaders([
                'Host' => $p['host'] . (isset($p['port']) ? ':' . $p['port'] : ''),
                'X-Forwarded-Proto' => $p['scheme'],
            ]);
        return $req;
    }
}
