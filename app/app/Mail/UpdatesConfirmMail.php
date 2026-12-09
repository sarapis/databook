<?php

namespace App\Mail;

use Illuminate\Mail\Mailable;
use Illuminate\Mail\Mailables\Address;
use Illuminate\Mail\Mailables\Content;
use Illuminate\Mail\Mailables\Envelope;

/**
 * "Confirm you want this project's updates" (App\Http\Controllers\ProjectUpdates, D2): from
 * updates@databook.nyc in the project's name. Nothing is sent to the address again unless its
 * owner clicks the link. $project is null for the Databook newsletter (the footer).
 */
class UpdatesConfirmMail extends Mailable
{
    public function __construct(public string $link, public ?string $project, public string $siteUrl)
    {
    }

    public function envelope(): Envelope
    {
        return new Envelope(
            from: new Address('updates@databook.nyc', $this->project ? $this->project . ' via Databook' : 'Databook'),
            subject: $this->project ? 'Confirm: keep me updated about ' . $this->project : 'Confirm: Databook\'s newsletter');
    }

    public function content(): Content
    {
        return new Content(html: 'emails.updates-confirm', text: 'emails.updates-confirm-text');
    }
}
