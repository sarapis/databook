<?php

namespace App\Http\Controllers;

use App\Identity\Invitations;

/**
 * /invite/{token}: the link in an invitation email (App\Identity\Invitations). Opens the
 * ordinary sign-up and records the first click. An unknown or withdrawn link says so and
 * still offers the sign-up, which is open to anyone.
 *
 * ⚠ The GET records NOTHING (review 2026-11-14 L31): a mail scanner fetches every link in
 * a message, so a click recorded on GET marked invitations "opened" that no one opened.
 * The GET page sends a POST at once (a script; a button without one), and the POST records
 * the click and goes on to the sign-up. A scanner that runs scripts can still post it: the
 * "opened" status is likelier, not certain.
 */
class InviteLink extends Controller
{
    public function show(string $token, Invitations $invitations)
    {
        abort_unless(config('identity.enabled'), 404);
        if (!$invitations->isOpen($token))
            return $this->expired();
        return response()->view('invite-open', ['token' => $token])
            ->header('Cache-Control', 'no-store')->header('X-Robots-Tag', 'noindex, nofollow');
    }

    public function open(string $token, Invitations $invitations)
    {
        abort_unless(config('identity.enabled'), 404);
        $to = $invitations->open($token);
        return $to !== null ? redirect()->away($to) : $this->expired();
    }

    private function expired()
    {
        return response()->view('invite-expired', ['signupUrl' => (string) config('identity.signup_url')], 410);
    }
}
