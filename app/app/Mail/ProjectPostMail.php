<?php

namespace App\Mail;

use Illuminate\Mail\Mailable;
use Illuminate\Mail\Mailables\Address;
use Illuminate\Mail\Mailables\Content;
use Illuminate\Mail\Mailables\Envelope;
use Illuminate\Mail\Mailables\Headers;

/**
 * One project post to one subscriber (docs/PROJECT-UPDATES-PLAN.md §7, D2, D4): from
 * updates@databook.nyc in the project's name, the FULL post, a "Read on the site" link, and
 * that subscriber's own stop link, offered to mail clients as a one-click unsubscribe
 * (RFC 8058). $stopUrl is null for an admin's test send.
 */
class ProjectPostMail extends Mailable
{
    public function __construct(public string $project, public string $title, public string $postHtml,
                                public string $postUrl, public ?string $stopUrl, public bool $test = false)
    {
    }

    public function envelope(): Envelope
    {
        return new Envelope(from: new Address('updates@databook.nyc', $this->project . ' via Databook'),
                            subject: ($this->test ? '[Test] ' : '') . $this->title);
    }

    public function headers(): Headers
    {
        return new Headers(text: $this->stopUrl ? ['List-Unsubscribe' => '<' . $this->stopUrl . '>',
                                                   'List-Unsubscribe-Post' => 'List-Unsubscribe=One-Click'] : []);
    }

    public function content(): Content
    {
        return new Content(html: 'emails.project-post', text: 'emails.project-post-text');
    }
}
