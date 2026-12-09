<?php

namespace App\Mail;

use Illuminate\Mail\Mailable;
use Illuminate\Mail\Mailables\Content;
use Illuminate\Mail\Mailables\Envelope;

/** A reviewer marked a person's report of a problem Fixed (queue page-reports; owner,
 *  2026-10-30). Sent once, by Review::decide, to the person's own account address. */
class ReportFixedMail extends Mailable
{
    public function __construct(public string $pageUrl, public string $about, public string $note, public string $mineUrl)
    {
    }

    public function envelope(): Envelope
    {
        return new Envelope(subject: 'Fixed: the problem you reported on Databook');
    }

    public function content(): Content
    {
        return new Content(html: 'emails.report-fixed', text: 'emails.report-fixed-text');
    }
}
