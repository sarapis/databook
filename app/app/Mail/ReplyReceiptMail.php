<?php

namespace App\Mail;

use Illuminate\Mail\Mailable;
use Illuminate\Mail\Mailables\Content;
use Illuminate\Mail\Mailables\Envelope;

/**
 * The receipt for a reply to a suggestion email (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §10.1 step 3,
 * §10.3, §10.4). Jordan is never asked to do anything more. One email per kind:
 *   posted     "Your answer to Q24 is up": the answer as posted, See it, Change how you're credited,
 *              Take it down (no sign-in; the page asks once);
 *   held       a project manager reads it before it goes up;
 *   forwarded  (to someone the email was forwarded to) a manager reads it before it goes up;
 *   empty      we couldn't find an answer in the reply;
 *   expired    the reply address is past its 30 days: answer on the page;
 *   not_public the question is no longer open to the public;
 *   declined   (a held reply a manager did not post) one line.
 */
class ReplyReceiptMail extends Mailable
{
    public const SUBJECTS = [
        'posted' => 'Your answer to Q%d is up', 'held' => 'We got your answer to Q%d', 'forwarded' => 'We got your answer to Q%d',
        'empty' => 'We couldn\'t find an answer in your reply', 'expired' => 'Your reply to Q%d came too late to post',
        'not_public' => 'Q%d is no longer open to the public', 'declined' => 'About your answer to Q%d',
    ];

    public function __construct(public string $kind, public int $number, public string $site, public ?string $answer,
                                public ?string $questionUrl, public ?string $takedownUrl, public string $accountUrl,
                                public ?string $replyAddress = null)
    {
    }

    public function envelope(): Envelope
    {
        // A posted receipt keeps the question's reply address, so replying again adds to the answer.
        return new Envelope(subject: sprintf(self::SUBJECTS[$this->kind] ?? 'About your reply to Databook', $this->number),
                            replyTo: $this->kind === 'posted' && $this->replyAddress ? [$this->replyAddress] : []);
    }

    public function content(): Content
    {
        return new Content(text: 'emails.reply-receipt-text');
    }
}
