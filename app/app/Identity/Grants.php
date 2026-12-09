<?php

namespace App\Identity;

use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Log;
use RuntimeException;
use Throwable;

/**
 * The ONE place a grant is made or revoked (docs/VOLUNTEER-ANNOTATION-PLAN.md
 * §4.2). Called only by the admin page (an admin acting), a project's Members page (a
 * Project admin acting, on member and manager grants of THAT project only:
 * ProjectMembers) and the first-admin command (the box's operator, decision 18).
 * Nothing self-service reaches it. Each grant and revocation of a project level also carries the
 * person's membership follow of that project (ProjectFollows; owner, 2026-12-04).
 *
 * ⚠ ORDER IS THE SECURITY PROPERTY, and it points opposite ways:
 *   GRANT admin (the one strong role: SigninStrength): add to the Authentik group
 *     FIRST, write the grant only if that worked. A failure leaves NO grant (fail closed): a live grant
 *     whose group was never set is an admin who can sign in by email link.
 *   REVOKE: write the revocation FIRST, then take them out of the group. A
 *     failure there leaves them in the group, which only makes their sign-in
 *     stricter than it needs to be, and is logged at ERROR.
 */
class Grants
{
    public function __construct(private AuthentikGroups $groups, private SigninStrength $strength,
                                private GrantScopes $scopes)
    {
    }

    private function db()
    {
        return DB::connection('accounts');
    }

    public function grant(int $personId, string $role, ?string $scope, ?int $grantedBy, string $note = '',
                          ?string $expiresAt = null, ?string $source = null): int
    {
        if (!in_array($role, People::ROLES, true))
            throw new RuntimeException("unknown role $role");
        // The legacy roles are read until identity:migrate-roles rewrites them, never written
        // again (docs/ACCESS-MODEL-PLAN.md): the message names what replaces each.
        if (in_array($role, Access::LEGACY_ROLES, true))
            throw new RuntimeException(match ($role) {
                'volunteer' => 'volunteer is retired: contributing is open to everyone signed in; grant member on a project, or ai',
                'reviewer' => 'reviewer is retired: grant manager on a project, or moderator for content site-wide',
                'trusted' => 'trusted is retired: grant manager on the project',
                default => 'vendor-review is retired: grant manager on Digital Services',
            });
        if ($scope === '')
            $scope = null;
        // A year of Pro (docs/PRODUCT-TIERS-PLAN.md §5.1) carries its term and where it
        // came from; no other role expires (the accounts DB holds both: grants_pro_term).
        if ($role === 'pro') {
            if ($expiresAt === null || $source === null)
                throw new RuntimeException('a pro grant needs an expiry and a source (' . implode(', ', People::PRO_SOURCES) . ')');
            if (!in_array($source, People::PRO_SOURCES, true))
                throw new RuntimeException("unknown pro source $source; expected one of " . implode(', ', People::PRO_SOURCES));
            if ($scope !== null)
                throw new RuntimeException('a pro grant names no project or queue');
            $expiresAt = \Illuminate\Support\Carbon::parse($expiresAt);
            if ($expiresAt->isPast())
                throw new RuntimeException('a pro grant must expire in the future');
        } elseif ($expiresAt !== null || $source !== null) {
            throw new RuntimeException('only a pro grant expires or names a source');
        }
        // Which role may carry which scope, and that the project or queue EXISTS
        // (GrantScopes): a typo is refused, never written as a grant covering nothing.
        $this->scopes->check($role, $scope);
        $person = $this->db()->table('person')->where('id', $personId)->first();
        if (!$person || $person->disabled_at !== null)
            throw new RuntimeException('no active person with that id');

        $group = $this->strength->groupFor($role);
        if ($group)
            $this->groups->set($personId, $group, true);     // throws => no grant

        $id = $this->db()->table('grants')->insertGetId([
            'person_id' => $personId,
            'role' => $role,
            'scope' => $scope,
            'granted_by' => $grantedBy,
            'granted_at' => now(),
            'note' => $note !== '' ? mb_substr($note, 0, 500) : null,
            'expires_at' => $expiresAt,
            'source' => $source,
        ]);
        // A Member follows their project (owner, 2026-12-04): after the grant, never before; never throws.
        app(ProjectFollows::class)->afterGrant($personId, $role, $scope);
        return $id;
    }

    public function revoke(int $grantId, ?int $revokedBy): void
    {
        $g = People::live($this->db()->table('grants')->where('id', $grantId))->first();
        if (!$g)
            throw new RuntimeException('no active grant with that id');

        // Never leave the site with no admin: the next admin would have to be
        // made on the box by hand, and the org register would be unreachable.
        if ($g->role === 'admin' && People::live($this->db()->table('grants')
                ->where('role', 'admin'))->count() <= 1)
            throw new RuntimeException('this is the last admin grant; grant another admin first');

        $this->db()->table('grants')->where('id', $grantId)->update([
            'revoked_at' => now(),
            'note' => trim(($g->note ? $g->note . ' · ' : '') . 'revoked by ' . ($revokedBy ? "person:$revokedBy" : 'the command line')),
        ]);

        // Their last grant on a project gone, so is the follow membership made of it ("while you're a member").
        app(ProjectFollows::class)->afterRevoke((int) $g->person_id, (string) $g->role, $g->scope);

        // ⚠ Another live grant may need the SAME group: ask about the group, not the role.
        $group = $this->strength->groupFor($g->role);
        if ($group && !$this->strength->needsGroup((int) $g->person_id, $group)) {
            try {
                $this->groups->set($g->person_id, $group, false);
            } catch (Throwable $e) {
                Log::error("[identity] revoked person:{$g->person_id}'s {$g->role} grant but could not "
                    . "remove them from $group (they stay stricter than needed): " . $e->getMessage());
            }
        }
    }
}
