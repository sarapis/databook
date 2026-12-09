<?php

namespace App\Mail;

use Illuminate\Mail\Mailable;
use Illuminate\Mail\Mailables\Address;
use Illuminate\Mail\Mailables\Content;
use Illuminate\Mail\Mailables\Envelope;
use Illuminate\Mail\Mailables\Headers;

/**
 * An invitation to create a Databook account (App\Identity\Invitations). Sent from the
 * address Authentik's emails use (MAIL_FROM_*); replies go to the admin who invited.
 * The admin's message is shown as plain text, escaped, never as markup.
 *
 * With $project it is an invitation to ANSWER a project's questions (decision 46): it names
 * the project, who the questions are for and the first few of them. $signedUp: the person
 * already has an account, so the link signs them in rather than opening the sign-up.
 */
class InvitationMail extends Mailable
{
    public function __construct(
        public string $link,
        public string $note,
        public string $inviterName,
        public string $inviterEmail,
        public ?array $project = null,
        public bool $signedUp = false,
        public ?string $stopUrl = null,      // decision 48: stop this project's emails, one click
    ) {
    }

    public function envelope(): Envelope
    {
        $who = trim($this->inviterName);
        $site = trim((string) ($this->project['site'] ?? ''));
        return new Envelope(
            subject: $this->project !== null
                ? (!empty($this->project['reminder'])
                    ? 'Still waiting for you on ' . ($site !== '' ? $site : 'Databook') . ': ' . (int) ($this->project['waiting'] ?? 0)
                      . ' ' . (($this->project['waiting'] ?? 0) === 1 ? 'question' : 'questions')
                    : (($this->project['waiting'] ?? 0) === 1 ? 'A question is' : 'Questions are') . ' waiting for you on ' . ($site !== '' ? $site : 'Databook'))
                : ($who !== '' ? "$who invited you to Databook" : 'You are invited to Databook'),
            replyTo: filter_var($this->inviterEmail, FILTER_VALIDATE_EMAIL)
                ? [new Address($this->inviterEmail, $who !== '' ? $who : null)] : [],
        );
    }

    /** One-click unsubscribe (RFC 8058) for a project's emails: the link is signed. */
    public function headers(): Headers
    {
        return new Headers(text: $this->stopUrl === null ? [] : [
            'List-Unsubscribe' => '<' . $this->stopUrl . '>',
            'List-Unsubscribe-Post' => 'List-Unsubscribe=One-Click',
        ]);
    }

    public function content(): Content
    {
        return new Content(html: 'emails.invitation', text: 'emails.invitation-text');
    }
}
