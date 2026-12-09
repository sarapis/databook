<?php

namespace App\Mail;

use Illuminate\Mail\Mailable;
use Illuminate\Mail\Mailables\Content;
use Illuminate\Mail\Mailables\Envelope;
use Illuminate\Mail\Mailables\Headers;

/**
 * Someone suggested you could answer a question (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §5, §8; the
 * api's routers/site_questions.py decides who and when; recommendations:send sends it). A
 * variant of InvitationMail: the same sender, the same look.
 *
 * Its rules (§5, §8; wording: owner, 2026-11-16): who referred them and their note, BEFORE
 * anything is asked; the question, quoted; the open tasks it helps with (number, title and
 * status, as its page shows them signed out); ONE button, or reply (public, and said so);
 * "Not the right person?" and one link to every opt-out, no sign-in. The recommender's address is never in it and is not the
 * Reply-To (C5). The note is the recommender's own words: escaped, plain text.
 *
 * One email may carry several suggestions for one address (the weekly fold, §6). Then (owner,
 * 2026-11-16) it invites no reply: each question is listed with its own link, and one button
 * leads to the person's My Questions page (`list_link`, RecommendationsSend). One question: the
 * full layout, and replying answers it.
 */
class RecommendationMail extends Mailable
{
    /**
     * @param array $items [{by, passed_on, name, note, link, signed_up, not_me_url,
     *                     question: {number, html, text, for: [str], site, moves: [{ref, status_label, waits}],
     *                                affects: [str], answers, resolution, url}}]
     * @param string $stopUrl  the List-Unsubscribe target (a POST, RFC 8058); the email's visible link opens the page
     * @param ?string $projectStopUrl "Stop emails about this project"
     */
    public function __construct(public array $items, public string $stopUrl, public ?string $projectStopUrl = null)
    {
    }

    public function lead(): array
    {
        return $this->items[0];
    }

    public function envelope(): Envelope
    {
        $i = $this->lead();
        $by = self::who($i);
        $site = (string) ($i['question']['site'] ?? 'Databook');
        if (count($this->items) > 1) {
            $people = count(array_unique(array_map(fn ($x) => self::who($x), $this->items)));
            return new Envelope(subject: ($people > 1 ? "$people people" : $by) . ' referred you to ' . count($this->items) . ' questions on Databook',
                                replyTo: $this->replyAddresses());
        }
        return new Envelope(subject: "$by thinks you could answer a question on $site", replyTo: $this->replyAddresses());
    }

    /** The lead question's reply address (§10): replying answers it. None while receiving is off, and none
     *  for an email with several questions (owner, 2026-11-16: they answer on My Questions); never the recommender (C5). */
    private function replyAddresses(): array
    {
        if (count($this->items) > 1)
            return [];
        $a = $this->lead()['reply_address'] ?? null;
        return is_string($a) && filter_var($a, FILTER_VALIDATE_EMAIL) ? [new \Illuminate\Mail\Mailables\Address($a, 'Databook ' . ($this->lead()['question']['site'] ?? ''))] : [];
    }

    /** Who suggested them, as the email names them: a public credit, else "A Databook user" (or,
     *  for one passed on by someone we emailed who gave no name, "Someone we asked"). */
    public static function who(array $i): string
    {
        $by = trim((string) ($i['by'] ?? ''));
        if ($by !== '' && $by !== 'a Databook User')
            return $by;
        return !empty($i['passed_on']) ? 'Someone we asked' : 'A Databook user';
    }

    /** The email's opening line (owner, 2026-11-16): who referred them, or passed it on. */
    public static function opening(array $i): string
    {
        $site = (string) ($i['question']['site'] ?? 'Databook');
        return !empty($i['passed_on'])
            ? self::who($i) . " passed you this question from Databook's $site project:"
            : self::who($i) . " referred you to help answer this question on Databook's $site project:";
    }

    public function headers(): Headers
    {
        return new Headers(text: [
            'List-Unsubscribe' => '<' . $this->stopUrl . '>',
            'List-Unsubscribe-Post' => 'List-Unsubscribe=One-Click',
        ]);
    }

    public function content(): Content
    {
        return new Content(html: 'emails.recommendation', text: 'emails.recommendation-text',
                           with: ['lead' => $this->lead(), 'items' => $this->items]);
    }
}
