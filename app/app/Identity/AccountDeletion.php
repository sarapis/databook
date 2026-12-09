<?php

namespace App\Identity;

use App\Custom\DatabookAPI;
use App\Http\Controllers\AiRequests;
use App\Http\Controllers\VolunteerApply;
use Illuminate\Support\Facades\Log;
use RuntimeException;

/**
 * Delete your account (owner, 2026-12-04: "build it; published, credited contributions are KEPT,
 * credited to 'a former contributor'"). The person's own act, from /my/account, never an admin's.
 *
 * In this order, each part through its owner, stopping at the first that fails:
 *   1. the databook database (api POST /my-account/forget, routers/account_delete.py): private and
 *      waiting contributions, follows, suggestions made, notices, Ask, personal MCP keys go;
 *      published contributions stay, credited by id. Idempotent, so a failure here changes
 *      nothing in the accounts database and the person simply tries again.
 *   2. every live grant ends through Grants::revoke (which also takes them out of Authentik's
 *      groups, while their identity still finds their Authentik user).
 *   3. the accounts database's own: email subscriptions (ended on Resend first), invitations
 *      to them, join and AI-level requests, About me, work, records, places, volunteering.
 *   4. People::scrub: the person row stays, disabled, its name the credit below and its
 *      address a placeholder; their identities (address + IdP subject) go.
 * Then the controller ends this session (every other one ends at its next page: LoadIdentity
 * reads a disabled person as signed out) and sends them to Authentik's delete flow
 * (DELETE_FLOW, deploy/authentik/blueprints/databook-account-delete.yaml), where they remove
 * their sign-in account themselves: the app's service account may not change or delete users
 * (test_the_service_account_may_mint_a_recovery_link_and_nothing_wider_than_it_had).
 *
 * Refused while an admin views as someone, and for the last site admin (Grants::revoke would
 * refuse the grant anyway: checked here FIRST, before anything is deleted).
 */
class AccountDeletion
{
    /** How a deleted person's kept contributions are credited: THE one place this label lives. */
    public const CREDIT = 'a former contributor';
    /** What the person types to confirm. */
    public const CONFIRM_WORD = 'DELETE';
    /** Authentik's flow that removes the signed-in person's own sign-in account. */
    public const DELETE_FLOW = 'databook-account-delete';

    public function __construct(private Grants $grants, private People $people, private Subscriptions $subscriptions,
                                private Invitations $invitations)
    {
    }

    public static function placeholderEmail(int $personId): string
    {
        return "deleted-$personId@deleted.invalid";
    }

    /** Authentik's delete flow, at the issuer's host. */
    public static function deleteFlowUrl(): string
    {
        $p = parse_url((string) config('identity.issuer'));
        return ($p['scheme'] ?? 'https') . '://' . ($p['host'] ?? '') . (isset($p['port']) ? ':' . $p['port'] : '')
            . '/if/flow/' . self::DELETE_FLOW . '/';
    }

    /** Why this person may not delete their account now, or null when they may. */
    public function refusal(array $me): ?string
    {
        if (!empty($me['viewing_as']))
            return 'An account is deleted only by its own person: stop viewing as someone first.';
        $db = \Illuminate\Support\Facades\DB::connection('accounts');
        $mine = People::live($db->table('grants')->where('person_id', (int) $me['id'])->where('role', 'admin'))->exists();
        if ($mine && People::live($db->table('grants')->where('role', 'admin'))->count() <= 1)
            return 'You are Databook\'s only site admin. Make someone else an admin before you delete your account.';
        return null;
    }

    /**
     * Delete it. Throws (RuntimeException) with a message the person can read, having changed
     * nothing in the accounts database, when the databook part fails.
     */
    public function delete(array $me): array
    {
        if ($why = $this->refusal($me))
            throw new RuntimeException($why);
        $id = (int) $me['id'];
        $email = $me['email'] ?? null;

        [$status, $body] = DatabookAPI::adminReq('/my-account/forget', 'post', null, 60);
        if ($status !== 200 || !is_array($body) || ($body['ok'] ?? false) !== true)
            throw new RuntimeException('Your account could not be deleted just now. Nothing more was removed; please try again in a few minutes.');

        $db = \Illuminate\Support\Facades\DB::connection('accounts');
        $grantIds = People::live($db->table('grants')->where('person_id', $id))->pluck('id')->all();
        foreach ($grantIds as $g)
            $this->grants->revoke((int) $g, $id);

        $out = ['databook' => $body['deleted'] ?? null, 'grants_ended' => count($grantIds),
                'subscriptions' => $this->subscriptions->forgetPerson($id, $email),
                'invitations' => $this->invitations->forgetPerson($id, $email)];
        ProjectMembership::forgetPerson($id);
        AiRequests::forgetPerson($id);
        AboutMe::forget($id);
        YourWork::forgetAll($id);
        YourRecords::forgetAll($id);
        Places::forgetAll($id);
        VolunteerInterest::forget($id);
        VolunteerApply::forget($id);
        $this->people->scrub($id);
        Log::info("[identity] person:$id deleted their account", ['grants_ended' => $out['grants_ended']]);
        return $out;
    }
}
