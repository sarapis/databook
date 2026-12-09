<?php

namespace App\Mail;

use Illuminate\Mail\Mailable;
use Illuminate\Mail\Mailables\Content;
use Illuminate\Mail\Mailables\Envelope;
use Illuminate\Mail\Mailables\Headers;

/** What changed on what a reader follows (follows:send; docs/FOLLOWING-PLAN.md §5.5): right away
 *  (`immediate`, one follow's news) or their digest (`digest`, everything they follow). Each line
 *  is the api's sentence, a public fact with its record and source; a list position's own line
 *  ("Your list number is 142; this certification reached 130, 12 short of it") is computed at send time and never stored.
 *  One-click unsubscribe (RFC 8058): with one follow, it stops that follow; with several, every
 *  follow of the address (/follow/stop-all). */
class FollowUpdateMail extends Mailable
{
    /** Which follow email this is, per mode: TitleFollowConfirmMail::HEADER. */
    public const TYPES = ['digest' => 'follow-digest', 'immediate' => 'follow-immediate'];

    /** @param array $follows [{label, url, stop_url, events: [{sentence, personal, record_url, source_url}]}] */
    /** §3b: the one line telling a right-away reader, once, that their email is now daily. */
    public const NOTICES = ['daily-switch' => 'From now on Databook sends you one email a day at most, with everything new on what you follow, instead of an email each time something changes.'];

    public function __construct(public string $mode, public array $follows, public string $manageUrl, public string $cadence = 'weekly',
        public ?string $stopAllUrl = null, public ?string $notice = null)
    {
    }

    public function envelope(): Envelope
    {
        $n = array_sum(array_map(fn ($f) => count($f['events'] ?? []), $this->follows));
        if ($this->mode === 'digest')
            return new Envelope(subject: ($this->cadence === 'daily' ? 'Your Databook updates today' : 'Your Databook updates this week')
                . " ({$n})");
        $first = $this->follows[0]['label'] ?? 'what you follow';
        return new Envelope(subject: 'Update: ' . $first . (count($this->follows) > 1 ? ' and more' : ''));
    }

    public function headers(): Headers
    {
        // ⚠ The header's URL takes a mail client's empty POST (RFC 8058): one follow's stop link, or
        // "stop all of these" for the address; never the manage page, which a POST cannot work (review).
        $stop = count($this->follows) === 1 ? ($this->follows[0]['stop_url'] ?? $this->stopAllUrl) : $this->stopAllUrl;
        return new Headers(text: ['List-Unsubscribe' => '<' . $stop . '>', 'List-Unsubscribe-Post' => 'List-Unsubscribe=One-Click',
            TitleFollowConfirmMail::HEADER => self::TYPES[$this->mode] ?? self::TYPES['immediate']]);
    }

    public function content(): Content
    {
        return new Content(html: 'emails.follow-digest', text: 'emails.follow-digest-text');
    }
}
