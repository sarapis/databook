<?php

namespace App\Identity;

use Illuminate\Support\Facades\Cache;
use RuntimeException;

/**
 * Authentik invitations for databook.nyc's own (App\Identity\Invitations), as the
 * databook-group-sync service account (its role: add/view/delete invitation, view flow).
 *
 * An Authentik invitation carries fixed_data {email} for the sign-up flow: opening
 * sign-up with ?itoken=<it> prefills the email, and when the person keeps exactly that
 * address and no other account holds it, the confirmation email is skipped
 * (deploy/authentik/blueprints/databook-enrollment.yaml, p-invited and the gate).
 *
 * ⚠ NOT single-use: Authentik deletes a single-use invitation when the flow merely
 *   STARTS, so someone who opened the link and came back later would lose the prefill.
 *   It is deleted instead when the Databook invitation is withdrawn, resent or used, and
 *   it expires with it. Reuse cannot reach anyone: the skip requires that no account
 *   holds the address, and the first sign-up makes one.
 */
class AuthentikInvitations
{
    public const FLOW_SLUG = 'databook-enrollment';
    // The sign-up for someone suggested to answer ONE question (R1, databook-answer-enrollment.yaml):
    // titled "Answer a question on Databook", no volunteer questions, and only reachable with an
    // invitation made for it. Invitations::isToAnswer decides which a row gets.
    public const ANSWER_FLOW_SLUG = 'databook-answer-enrollment';
    public const DAYS = 30;

    public function __construct(private AuthentikApi $ak)
    {
    }

    /** Create one for $email on $flow's sign-up; returns its uuid (the ?itoken= value). */
    public function create(string $email, int $databookId, string $flow = self::FLOW_SLUG): string
    {
        $resp = $this->ak->http()->post($this->ak->url('/stages/invitation/invitations/'), [
            'name' => 'databook-invite-' . $databookId . '-' . bin2hex(random_bytes(3)),
            'expires' => now()->addDays(self::DAYS)->toIso8601String(),
            'fixed_data' => ['email' => $email],
            'single_use' => false,
            'flow' => $this->flowPk($flow),
        ]);
        $pk = $resp->successful() ? $resp->json('pk') : null;
        if (!is_string($pk) || !preg_match('/^[0-9a-f-]{36}$/i', $pk))
            throw new RuntimeException('Authentik refused the invitation: HTTP ' . $resp->status());
        return $pk;
    }

    /** Delete one; an invitation already gone (used, expired) is not an error. */
    public function delete(string $pk): void
    {
        if (!preg_match('/^[0-9a-f-]{36}$/i', $pk))
            return;
        $resp = $this->ak->http()->delete($this->ak->url('/stages/invitation/invitations/' . $pk . '/'));
        if (!$resp->successful() && $resp->status() !== 404)
            throw new RuntimeException('Authentik refused to delete the invitation: HTTP ' . $resp->status());
    }

    private function flowPk(string $flow): string
    {
        return Cache::remember('authentik:flow-pk:' . $flow, 3600, function () use ($flow) {
            $resp = $this->ak->http()->get($this->ak->url('/flows/instances/'), ['slug' => $flow]);
            $pk = $resp->successful() ? $resp->json('results.0.pk') : null;
            if (!is_string($pk) || $pk === '')
                throw new RuntimeException('Authentik sign-up flow not found: HTTP ' . $resp->status());
            return $pk;
        });
    }
}
