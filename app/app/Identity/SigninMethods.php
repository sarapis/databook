<?php

namespace App\Identity;

use RuntimeException;

/**
 * A person's ways to sign in, read LIVE from Authentik, and disconnecting a
 * provider from /my/account (Hub task 3617788a).
 *
 * ⚠ Authentik's own settings page cannot do this for Databook people: they are
 * external users, and /if/user/ refuses them. So the app removes the
 * UserOAuthSourceConnection itself, as the databook-group-sync service account.
 *
 * ⚠ THE GUARD: a disconnect never leaves someone unable to sign in.
 *   - A person holding a strong role (SigninStrength: admin, or one an admin marked
 *     strong) cannot use the email link (owner, 2026-11-06; was decision 17). They must
 *     keep a passkey, or Google or GitHub (LinkedIn cannot sign them in).
 *   - Anyone else must keep a passkey, another provider, or an email address on
 *     their Authentik account (for the email link).
 * Read live, never from the sign-in claim: that is as of the last sign-in.
 */
class SigninMethods
{
    /** Authentik source slug => the name people see. */
    public const PROVIDERS = ['google' => 'Google', 'github' => 'GitHub', 'linkedin' => 'LinkedIn'];

    /** Providers that can sign in a person who holds a strong role. */
    public const STRONG_PROVIDERS = ['google', 'github'];

    public function __construct(private AuthentikApi $ak, private SigninStrength $strength)
    {
    }

    /** [slug => connection pk] for the person's connected providers. */
    public function connections(int $userPk): array
    {
        $out = [];
        $url = $this->ak->url('/sources/user_connections/oauth/');
        $query = ['user' => $userPk, 'page_size' => 100];
        $resp = $this->ak->http()->get($url, $query);
        if (!$resp->successful())
            throw new RuntimeException('Authentik connection lookup failed: HTTP ' . $resp->status());
        foreach ((array) $resp->json('results') as $c) {
            // Defence in depth: the filter is the API's; check the owner here too.
            if ((int) ($c['user'] ?? 0) !== $userPk)
                continue;
            $slug = $c['source_obj']['slug'] ?? null;
            if (isset(self::PROVIDERS[$slug]))
                $out[$slug] = (int) $c['pk'];
        }
        return $out;
    }

    public function passkeys(int $userPk): int
    {
        $resp = $this->ak->http()->get($this->ak->url('/authenticators/admin/all/'), ['user' => $userPk]);
        if (!$resp->successful())
            throw new RuntimeException('Authentik passkey lookup failed: HTTP ' . $resp->status());
        $n = 0;
        foreach ((array) $resp->json() as $d)
            if (str_contains((string) ($d['type'] ?? ''), 'webauthn'))
                $n++;
        return $n;
    }

    private function hasEmail(int $userPk): bool
    {
        $resp = $this->ak->http()->get($this->ak->url("/core/users/$userPk/"));
        if (!$resp->successful())
            throw new RuntimeException('Authentik user lookup failed: HTTP ' . $resp->status());
        return trim((string) $resp->json('email')) !== '';
    }

    private function isStrong(int $personId): bool
    {
        return $this->strength->personIsStrong($personId);
    }

    /**
     * Why disconnecting $slug would lock the person out, or null if it is safe.
     * Separate from disconnect() so the page can say so before anyone clicks.
     */
    public function refusal(int $personId, int $userPk, array $connections, string $slug): ?string
    {
        $left = array_diff(array_keys($connections), [$slug]);
        if ($this->isStrong($personId)) {
            if (array_intersect($left, self::STRONG_PROVIDERS) || $this->passkeys($userPk) > 0)
                return null;
            return 'As a Databook admin you need a passkey, Google or GitHub to sign in. '
                . 'Add a passkey (or connect Google or GitHub) first, then disconnect ' . self::PROVIDERS[$slug] . '.';
        }
        if ($left || $this->hasEmail($userPk) || $this->passkeys($userPk) > 0)
            return null;
        return 'This is your only way to sign in. Add a passkey or connect another provider first.';
    }

    /**
     * Disconnect one provider, or throw DisconnectRefused saying why not.
     * Returns the person's sign-in methods afterwards, for the session.
     */
    public function disconnect(int $personId, string $slug): array
    {
        if (!isset(self::PROVIDERS[$slug]))
            throw new DisconnectRefused('No such sign-in provider.');
        $userPk = $this->ak->userPk($personId);
        $connections = $this->connections($userPk);
        if (!isset($connections[$slug]))
            throw new DisconnectRefused(self::PROVIDERS[$slug] . ' is not connected to your account.');
        if ($why = $this->refusal($personId, $userPk, $connections, $slug))
            throw new DisconnectRefused($why);
        $resp = $this->ak->http()->delete($this->ak->url('/sources/user_connections/oauth/' . $connections[$slug] . '/'));
        if (!$resp->successful())
            throw new RuntimeException('Authentik refused to remove the connection: HTTP ' . $resp->status());
        unset($connections[$slug]);
        return $this->summary($connections, $this->passkeys($userPk));
    }

    /** The shape the sign-in claim uses (Identity::signInMethods). */
    public function summary(array $connections, int $passkeys): array
    {
        $names = [];
        foreach (self::PROVIDERS as $s => $name)
            if (isset($connections[$s]))
                $names[] = $name;
        return ['providers' => $names, 'passkeys' => $passkeys];
    }
}
