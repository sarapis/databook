<?php

namespace App\Mail;

use Illuminate\Mail\Mailable;
use Illuminate\Mail\Mailables\Content;
use Illuminate\Mail\Mailables\Envelope;
use Illuminate\Mail\Mailables\Headers;

/** "Confirm you want these updates" (App\Http\Controllers\Follow), for a title or a place on one
 *  of its lists ($kind). Nothing is sent to the address again unless its owner clicks the link. */
class TitleFollowConfirmMail extends Mailable
{
    /** Which follow email this is, in the X-Databook-Mail header (App\Http\Controllers\FollowEmailsAdmin):
     *  shown in each email's detail in Resend's shared log. Not a Resend tag: Resend's SMTP has no
     *  tag header (its docs, 2026-11-25), and sending by its API is the owner's call (#1473). */
    public const HEADER = 'X-Databook-Mail';
    public const TYPE = 'follow-confirm';

    /** $chosen: the changes they ticked, in the panel's words (the api's `chosen`); $delivery and
     *  $cadence how they will hear. The email says back exactly these (2026-11-25), never a list of
     *  every change or "a few emails a year" whatever was ticked. */
    public function __construct(public string $link, public string $title, public string $code, public string $kind = 'title',
        public array $chosen = [], public string $delivery = 'digest', public string $cadence = 'weekly')
    {
    }

    public function envelope(): Envelope
    {
        // 2026-11-08: "Confirm updates about {TITLE}" + "Someone asked Databook…" was delivered 19
        // times and never opened. Say who it is from and what it is, in the reader's words.
        return new Envelope(subject: 'Confirm your Databook updates: ' . self::readable($this->title));
    }

    /** The source's titles are upper case ("ADMINISTRATIVE STAFF ANALYST"): read them as words. */
    public static function readable(string $title): string
    {
        // The api's label is already readable (modules/follows._readable, the one owner of acronyms
        // and joining words); this only catches an upper-case one, keeping an apostrophe inside its
        // word ("Supervisor's", never "Supervisor'S").
        $t = trim($title);
        if ($t === '' || $t !== mb_strtoupper($t))
            return $t;
        return preg_replace_callback("/[A-Za-z0-9][A-Za-z0-9']*/", fn ($m) => ucfirst(strtolower($m[0])), $t);
    }

    public function headers(): Headers
    {
        return new Headers(text: [self::HEADER => self::TYPE]);
    }

    public function content(): Content
    {
        return new Content(html: 'emails.follow-confirm', text: 'emails.follow-confirm-text');
    }
}
