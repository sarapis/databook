<?php

namespace App\Mail;

use Illuminate\Mail\Mailable;
use Illuminate\Mail\Mailables\Content;
use Illuminate\Mail\Mailables\Envelope;
use Illuminate\Mail\Mailables\Headers;

/** "You are following X" (owner, 2026-11-25): sent once, when a follow by email is confirmed
 *  (App\Http\Controllers\Follow::confirmPost), so the reader knows it worked before the first real
 *  update, which for a quiet title can be months away. It says what they follow, which changes they
 *  chose, how they will hear, what has happened on it lately (dated; those lines came BEFORE the
 *  follow and are never sent again as news), and how to change or stop it. One-click unsubscribe
 *  (RFC 8058) stops this follow. A signed-in follow that sends email gets it too, and "No email" none
 *  (owner, 2026-11-25). $account (new | existing | signed_in | '') says what it tells them about
 *  their Databook account (FollowWording::account; docs/FOLLOW-ACCOUNTS-PLAN.md), with a sign-in link
 *  when they are not signed in. */
class FollowWelcomeMail extends Mailable
{
    /** Which follow email this is: TitleFollowConfirmMail::HEADER. */
    public const TYPE = 'follow-welcome';

    /** @param array $lately [{sentence, record_url, source_url, on}] newest first */
    public function __construct(public string $label, public string $url, public string $kind, public array $chosen,
        public string $delivery, public string $cadence, public array $lately, public string $manageUrl, public string $stopUrl,
        public string $account = '', public ?string $signInUrl = null)
    {
    }

    public function envelope(): Envelope
    {
        return new Envelope(subject: 'You are following ' . $this->label . ' on Databook');
    }

    public function headers(): Headers
    {
        return new Headers(text: ['List-Unsubscribe' => '<' . $this->stopUrl . '>', 'List-Unsubscribe-Post' => 'List-Unsubscribe=One-Click',
            TitleFollowConfirmMail::HEADER => self::TYPE]);
    }

    public function content(): Content
    {
        return new Content(html: 'emails.follow-welcome', text: 'emails.follow-welcome-text');
    }
}
