<?php

namespace App\Identity;

use Illuminate\Support\Facades\DB;

/**
 * Which roles must sign in strongly: Google, GitHub or a passkey, never the email link alone.
 * ONLY ADMIN (owner 2026-11-06, kept by docs/ACCESS-MODEL-PLAN.md D13), with its own group
 * (identity.privileged_groups). The per-role switch on /admin/access and its table
 * (role_signin) are retired: no other level puts anyone in a group. The ONE owner of "which
 * Authentik group does this role put its holder in"; Grants asks here.
 *
 * ⚠ ORDER (Grants): GRANT admin = add to the group FIRST, write the grant only if that worked;
 * REVOKE = write the revocation FIRST, then take them out (a failure only leaves someone
 * stricter than needed, logged at ERROR).
 */
class SigninStrength
{
    public const FIXED = ['admin'];

    public function isStrong(string $role): bool
    {
        return in_array($role, self::FIXED, true);
    }

    /** The Authentik group a grant of this role puts its holder in, or null. */
    public function groupFor(string $role): ?string
    {
        return config('identity.privileged_groups')[$role] ?? null;
    }

    /** Does any of the person's live grants still put them in this group? */
    public function needsGroup(int $personId, string $group): bool
    {
        foreach ($this->liveRoles($personId) as $r)
            if ($this->groupFor($r) === $group)
                return true;
        return false;
    }

    /** Does any of the person's live grants require strong sign-in? */
    public function personIsStrong(int $personId): bool
    {
        foreach ($this->liveRoles($personId) as $r)
            if ($this->isStrong($r))
                return true;
        return false;
    }

    private function liveRoles(int $personId): array
    {
        return People::live(DB::connection('accounts')->table('grants')->where('person_id', $personId))
            ->distinct()->pluck('role')->all();
    }
}
