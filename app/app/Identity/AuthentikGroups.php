<?php

namespace App\Identity;

use RuntimeException;

/**
 * Keeps Authentik's strong-sign-in groups in step with Databook's grants.
 *
 * ⚠ WHY THIS EXISTS. Roles live in Databook's `grants` table (plan §4.2), but
 * the IdP's rule that admins may not sign in by email link alone (decision 17,
 * narrowed to admins on 2026-11-06) reads AUTHENTIK'S groups: databook-admins, and
 * (databook-strong-signin, the retired per-role switch's group, is no longer filled: SigninStrength).
 * (databook-reviewers is still read by the IdP but no longer filled.) An admin grant that never reached the group would leave that person able to
 * sign in by email link: the grant would be live and the control silently off.
 *
 * Acts as the `databook-group-sync` service account, which can look users up and
 * change membership of those groups, nothing else (measured 2026-09-30 with two).
 */
class AuthentikGroups
{
    public function __construct(private AuthentikApi $ak)
    {
    }

    /** Put the person in (or take them out of) one privileged group. */
    public function set(int $personId, string $group, bool $member): void
    {
        $userPk = $this->userPk($personId);
        $groupPk = $this->groupPk($group);
        $resp = $this->http()->post(
            $this->api("/core/groups/$groupPk/" . ($member ? 'add_user' : 'remove_user') . '/'),
            ['pk' => $userPk]);
        if (!$resp->successful())
            throw new RuntimeException("Authentik refused to change $group membership: HTTP " . $resp->status());
    }

    /** Is the person in the group now? (Used to verify, not to decide.) */
    public function isMember(int $personId, string $group): bool
    {
        $userPk = $this->userPk($personId);
        $resp = $this->http()->get($this->api('/core/users/' . $userPk . '/'));
        if (!$resp->successful())
            throw new RuntimeException('Authentik user lookup failed: HTTP ' . $resp->status());
        foreach ((array) $resp->json('groups_obj') as $g)
            if (($g['name'] ?? null) === $group)
                return true;
        return false;
    }

    // ── lookups ────────────────────────────────────────────────────────────

    private function groupPk(string $name): string
    {
        $resp = $this->http()->get($this->api('/core/groups/'), ['name' => $name]);
        $pk = $resp->successful() ? $resp->json('results.0.pk') : null;
        if (!$pk)
            throw new RuntimeException("Authentik group $name not found (HTTP {$resp->status()})");
        return (string) $pk;
    }

    // The API itself (and the person -> Authentik user lookup) is AuthentikApi's.
    private function userPk(int $personId): int
    {
        return $this->ak->userPk($personId);
    }

    private function api(string $path): string
    {
        return $this->ak->url($path);
    }

    private function http()
    {
        return $this->ak->http();
    }
}
