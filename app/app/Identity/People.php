<?php

namespace App\Identity;

use Illuminate\Support\Facades\DB;
use RuntimeException;
use stdClass;

/**
 * The accounts database: who a signed-in subject is, and what they may do.
 *
 * ⚠ INVARIANT (plan §4.2, decision 9): NOTHING HERE CREATES A GRANT. Signing in,
 * signing up and every other self-service path produce a `person` with no grant
 * ("pending approval"). Only an admin grants, and that path does not exist yet.
 * tests/Feature/IdentityTest.php pins it.
 */
class People
{
    // Every role a grant row may hold (docs/ACCESS-MODEL-PLAN.md): the site levels, the project
    // ladder, parked Pro, and the LEGACY roles, readable until identity:migrate-roles rewrites
    // them (App\Identity\Access) and never written again (Grants). Also
    // api/modules/useridentity.ROLES and the grants_role_check constraint.
    public const ROLES = ['admin', 'moderator', 'ai', 'member', 'manager', 'project-admin', 'pro',
                          'volunteer', 'reviewer', 'trusted', 'vendor-review'];
    /** The roles a grant may be WRITTEN with (the legacy ones are read only). */
    public const GRANTABLE = ['admin', 'moderator', 'ai', 'member', 'manager', 'project-admin', 'pro'];

    // A year of Pro (docs/PRODUCT-TIERS-PLAN.md §5.1): the only role with an expiry,
    // and where it came from. Also api/modules/useridentity.PRO_SOURCES and the
    // grants_pro_term constraint.
    public const PRO_SOURCES = ['gift', 'complimentary', 'enterprise'];

    /**
     * ⚠ THE one live predicate: a grant counts while it is neither revoked nor
     * expired. Every read of `grants` goes through this (test_pro_grant.py scans
     * for a reader that does not); `$alias` is the table's alias in a join.
     */
    public static function live($query, string $alias = '')
    {
        $p = $alias !== '' ? $alias . '.' : '';
        return $query->whereNull($p . 'revoked_at')
            ->where(fn ($w) => $w->whereNull($p . 'expires_at')->orWhere($p . 'expires_at', '>', now()));
    }

    private function db()
    {
        return DB::connection('accounts');
    }

    /**
     * Resolve verified ID-token claims to a person, creating one on first
     * sign-in. Returns the person row.
     */
    public function signIn(string $issuer, stdClass $claims): stdClass
    {
        // ⚠ Only a PROVEN inbox may create or reach a person: linking is by
        // verified email (plan §4.1), and Authentik's own default reports false
        // for everyone, which the blueprint's mapping corrects.
        if (($claims->email_verified ?? false) !== true || empty($claims->email))
            throw new RuntimeException('the IdP did not vouch for this email address');

        $email = mb_strtolower(trim((string) $claims->email));
        $name = trim((string) ($claims->name ?? $claims->preferred_username ?? '')) ?: $email;
        $now = now();

        return $this->db()->transaction(function () use ($issuer, $claims, $email, $name, $now) {
            $made = false;
            $identity = $this->db()->table('identity')
                ->where(['issuer' => $issuer, 'subject' => (string) $claims->sub])
                ->lockForUpdate()->first();

            if ($identity) {
                $personId = $identity->person_id;
                $this->db()->table('identity')->where('id', $identity->id)
                    ->update(['email' => $email, 'last_seen_at' => $now]);
            } else {
                // A new subject whose verified address already belongs to a person is
                // that person (e.g. an IdP account recreated).
                $personId = $this->holderOf($email, ['display_name' => mb_substr($name, 0, 200), 'created_at' => $now], $made);
                $this->db()->table('identity')->insert([
                    'person_id' => $personId,
                    'issuer' => $issuer,
                    'subject' => (string) $claims->sub,
                    'email' => $email,
                    'email_verified_at' => $now,
                    'linked_at' => $now,
                    'last_seen_at' => $now,
                ]);
            }

            $person = $this->db()->table('person')->where('id', $personId)->first();
            if ($person->disabled_at !== null)
                throw new RuntimeException('this account is disabled');

            // ⚠ One person per address (review 2026-11-20 L26; the unique index on lower(email)):
            // an IdP account whose verified address is now one ANOTHER person holds keeps the
            // address it had here, reported, rather than becoming a second holder of it (or failing
            // the sign-in on the index). Two accounts claiming one inbox is for an admin to merge.
            $taken = mb_strtolower((string) $person->email) !== $email && $this->db()->table('person')
                ->whereRaw('lower(email) = ?', [$email])->where('id', '<>', $personId)->exists();
            if ($taken)
                report(new RuntimeException("person $personId signed in with an address another person holds; their address was not changed"));
            // A person made for a reply address (forReplyAddress, E1) has no name until their first sign-in.
            $this->db()->table('person')->where('id', $personId)
                ->update(($taken ? [] : ['email' => $email]) + ['last_sign_in_at' => $now] + $this->profile($claims)
                         + ($person->display_name === '' ? ['display_name' => mb_substr($name, 0, 200)] : []));
            $person = $this->db()->table('person')->where('id', $personId)->first();
            // Made by THIS sign-in (not found by an earlier one, a follow or a reply): the caller
            // sends GA's sign_up (App\Custom\AccountEvent). Never stored: not a column.
            $person->made_now = $made ?? false;
            return $person;
        });
    }

    /**
     * The sign-up answers (decision 16) from the `databook_profile` claim, as
     * person columns. The IdP holds them, so each sign-in refreshes them.
     * ⚠ NO claim (the scope was not granted, an older token) changes nothing;
     * a claim with a blank answer clears that column. Stored as plain text and
     * rendered escaped: a stranger wrote it.
     */
    /**
     * The person an answer by REPLY belongs to (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §10.2, E1): the
     * account that holds the address, or a new person for it with no sign-in yet, credited "a
     * Databook User" (an empty display name, no public credit). Their first sign-in with that address
     * later IS this person (signIn() links a new identity to the one person holding a verified
     * address). Only the inbound-reply path calls it, after the api's checks (sender = the address we
     * wrote to, its domain passing DMARC) or a manager's approval. Null for a disabled account.
     */
    public function forReplyAddress(string $email): ?stdClass
    {
        $email = mb_strtolower(trim($email));
        if (!filter_var($email, FILTER_VALIDATE_EMAIL))
            return null;
        return $this->db()->transaction(function () use ($email) {
            try {
                $id = $this->holderOf($email, ['display_name' => '', 'created_at' => now()]);
            } catch (RuntimeException $e) {
                return null;                        // two people hold it: never guess which
            }
            $person = $this->db()->table('person')->where('id', $id)->first();
            return $person->disabled_at === null ? $person : null;
        });
    }

    /**
     * The account a confirmed follow belongs to (docs/FOLLOW-ACCOUNTS-PLAN.md, owner 2026-11-25:
     * every follower has an account). The confirm link proves the inbox, as the email sign-in link
     * does, so: the person holding the address, or a new one for it with no sign-in, no name and
     * no grant, marked `made_by = 'follow'` (an account holder for Databook Updates, source
     * `follower`, though it never signed in; /admin/people marks it). Kept when its follows stop
     * (owner, 2026-11-25). Their first sign-in with that address IS this
     * person, as for forReplyAddress; the user terms are accepted then, in Authentik's sign-up.
     * Returns [person, made now?], or null for a disabled account or an address two people hold.
     *
     * @return array{0: stdClass, 1: bool}|null
     */
    public function forFollowAddress(string $email): ?array
    {
        $email = mb_strtolower(trim($email));
        if (!filter_var($email, FILTER_VALIDATE_EMAIL))
            return null;
        return $this->db()->transaction(function () use ($email) {
            try {
                $id = $this->holderOf($email, ['display_name' => '', 'created_at' => now(), 'made_by' => 'follow'], $made);
            } catch (RuntimeException $e) {
                return null;                        // two people hold it: never guess which
            }
            $person = $this->db()->table('person')->where('id', $id)->first();
            return $person->disabled_at === null ? [$person, $made] : null;
        });
    }

    /**
     * The id of THE person holding this (lower-cased) address, made with `$new` when nobody
     * does. ⚠ Race-safe (review 2026-11-20 L26): two first sign-ins (or a sign-in and a reply)
     * for one address used to each find nobody and each insert a person. The insert is
     * INSERT ... ON CONFLICT DO NOTHING against the unique index on lower(email)
     * (2026_11_20_000000_person_email_unique), and the holder is read back after it, so both
     * get the one row. Throws when two people already hold the address (made before the index):
     * the old code made a THIRD; an admin must merge them.
     */
    private function holderOf(string $email, array $new, ?bool &$made = null): int
    {
        $made = false;
        $ids = fn () => $this->db()->table('person')->whereRaw('lower(email) = ?', [$email])->orderBy('id')->limit(2)->pluck('id');
        $found = $ids();
        if ($found->isEmpty()) {
            // `$made`: THIS call inserted the row (a racing twin's insert is ignored, reads 0).
            $made = $this->db()->table('person')->insertOrIgnore(['email' => $email] + $new) > 0;
            $found = $ids();
        }
        if ($found->count() > 1)
            throw new RuntimeException('more than one account holds this email address; an admin must merge them');
        if ($found->isEmpty())
            throw new RuntimeException('could not create an account for this email address');
        return (int) $found->first();
    }

    private function profile(stdClass $claims): array
    {
        $p = $claims->databook_profile ?? null;
        if (!is_object($p) && !is_array($p))
            return [];
        $p = (array) $p;
        $clean = function ($v, int $max) {
            $v = is_string($v) ? trim(preg_replace('/[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]/u', '', $v)) : '';
            return $v === '' ? null : mb_substr($v, 0, $max);
        };
        return [
            'affiliation' => $clean($p['affiliation'] ?? null, 300),
            'interests' => $clean($p['interests'] ?? null, 2000),
            'motivation' => $clean($p['why'] ?? null, 2000),
        ];
    }

    /**
     * Display names for `person:<id>` actor strings (what the api records).
     * Anything else (a legacy basic-auth name) is returned as-is.
     *
     * @param list<string> $actors
     * @return array<string,string> actor => what to show
     */
    public function actorNames(array $actors): array
    {
        $ids = [];
        foreach ($actors as $a)
            if (is_string($a) && preg_match('/^person:(\d+)$/', $a, $m))
                $ids[] = (int) $m[1];
        $names = $ids ? $this->db()->table('person')->whereIn('id', array_unique($ids))
            ->pluck('display_name', 'id')->all() : [];
        $out = [];
        foreach ($actors as $a) {
            if (!is_string($a))
                continue;
            $out[$a] = preg_match('/^person:(\d+)$/', $a, $m)
                ? ($names[(int) $m[1]] ?? 'a former reviewer')
                : $a;
        }
        return $out;
    }

    /**
     * An account deleted (App\Identity\AccountDeletion, owner 2026-12-04): the person row STAYS,
     * disabled and holding nothing of them, and their sign-in links (`identity`, which carries their
     * address and IdP subject) go. Kept, not deleted: grants (granted_by too), invitations, email
     * sends, role and membership settings and the audit logs name it by id, and every published
     * contribution in the databook database credits it by id; a kept row keeps every one of those
     * references true, and names them all "a former contributor" in the one place every reader
     * already reads a credit from (display_name, shown since public_attribution is on).
     * The address becomes a placeholder no inbox can hold, unique per person (the unique index on
     * lower(email)), so no sign-in, follow or reply address ever finds this person again.
     */
    public function scrub(int $personId): void
    {
        $this->db()->transaction(function () use ($personId) {
            $this->db()->table('identity')->where('person_id', $personId)->delete();
            $this->db()->table('person')->where('id', $personId)->update([
                'email' => AccountDeletion::placeholderEmail($personId),
                'display_name' => AccountDeletion::CREDIT,
                'public_attribution' => true,
                'affiliation' => null,
                'interests' => null,
                'motivation' => null,
                'last_sign_in_at' => null,
                'disabled_at' => now(),
            ]);
        });
    }

    public function find(int $personId): ?stdClass
    {
        return $this->db()->table('person')->where('id', $personId)->whereNull('disabled_at')->first();
    }

    /**
     * Live grants for a person (neither revoked nor expired), as a list of
     * ['role' => ..., 'scope' => ..., 'expires_at' => ...].
     *
     * @return list<array{role:string,scope:?string,expires_at:?string}>
     */
    public function grants(int $personId): array
    {
        return self::live($this->db()->table('grants')
            ->where('person_id', $personId))
            ->orderBy('id')->get(['role', 'scope', 'expires_at'])
            ->map(fn ($g) => ['role' => $g->role, 'scope' => $g->scope, 'expires_at' => $g->expires_at])->all();
    }
}
