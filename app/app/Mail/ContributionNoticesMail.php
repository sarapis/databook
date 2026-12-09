<?php

namespace App\Mail;

use Illuminate\Mail\Mailable;
use Illuminate\Mail\Mailables\Content;
use Illuminate\Mail\Mailables\Envelope;
use Illuminate\Mail\Mailables\Headers;

/**
 * What happened with a person's contributions (notices:send; docs/CONTRIBUTION-LOOP-PLAN.md
 * §5.5): tasks made from their answers, and tasks closed, grouped by project, as the api's
 * read rule lets them see them. A digest or a single immediate notice; the Notifications
 * page link and a one-click "stop all" (RFC 8058) in every one.
 *
 * The digest (owner, 2026-11-03) leads with what they did and what is asked of them: how
 * many of their suggestions are live, and the questions waiting on them with ONE button to
 * answer them; then the biggest changes as cards (the api's reader line and the live page it
 * landed on, never the closing note); then "and N more" on their contributions page.
 * Every URL it emits is absolute (a mail client has no base to resolve a path against).
 */
class ContributionNoticesMail extends Mailable
{
    /** The changes shown as cards; the rest are counted and linked. */
    public const CARDS = 5;
    /** Tasks made from their answers, listed by title. */
    public const PLANNED = 3;

    /**
     * @param array $projects [{site, url, made: [item], done: [item], moved: [moved]}], item (person_notices._email_item):
     *                        {ref, title, kind made|live|kept|combined|dropped, label, line, see_url, from {label, url},
     *                        combined_with, url}; moved (person_notices._moved_item: a question a task of
     *                        theirs waits on was answered or resolved): {ref, title, move, question, label,
     *                        question_url, url}
     * @param array $waiting  the digest's "still waiting on you" reminders (NoticesSend::remindersByEmail):
     *                        [{project, site, waiting, questions: [{number, short, text, url}], url, stop}]
     */
    public function __construct(public string $name, public array $projects, public string $settingsUrl, public string $stopUrl,
                                public bool $digest = true, public array $waiting = [], public ?string $contributionsUrl = null)
    {
    }

    /** Their first name, for the greeting. */
    public function firstName(): string
    {
        return trim((string) strtok(trim($this->name), ' '));
    }

    /** What the email says, worked out once for the subject, the preheader and both bodies. */
    public function summary(): array
    {
        $done = $made = $other = $moved = $resolved = $suggested = [];
        foreach ($this->projects as $p) {
            foreach ($p['suggested'] ?? [] as $i)
                $suggested[] = $i + ['site' => $p['site']];
            foreach ($p['resolved'] ?? [] as $i)
                $resolved[] = $i + ['site' => $p['site']];
            foreach ($p['moved'] ?? [] as $i)
                $moved[] = $i + ['site' => $p['site']];
            foreach ($p['done'] ?? [] as $i) {
                $i += ['site' => $p['site'], 'kind' => 'live'];
                if (in_array($i['kind'], ['live', 'kept'], true))
                    $done[] = $i;
                else
                    $other[] = $i;
            }
            foreach ($p['made'] ?? [] as $i)
                $made[] = $i + ['site' => $p['site']];
        }
        // A change with a page to see leads; the api's order (newest first) otherwise stands.
        $withPage = array_values(array_filter($done, fn ($i) => !empty($i['see_url'])));
        $without = array_values(array_filter($done, fn ($i) => empty($i['see_url'])));
        $ordered = array_merge($withPage, $without);
        $cards = array_slice($ordered, 0, self::CARDS);
        $planned = array_slice($made, 0, self::PLANNED);
        $questions = array_sum(array_map(fn ($w) => (int) ($w['waiting'] ?? 0), $this->waiting));
        $sites = array_values(array_unique(array_merge(array_column($this->projects, 'site'), array_column($this->waiting, 'site'))));
        return [
            // "N of your suggestions are live" counts only what has a page to see (owner, 2026-11-03).
            'live' => count($withPage), 'cards' => $cards, 'planned' => $planned,
            'more' => count($ordered) - count($cards) + count($other) + count($made) - count($planned),
            'questions' => $questions, 'site' => count($sites) === 1 ? $sites[0] : null,
            'answerUrl' => $this->waiting[0]['url'] ?? null,
            // A question a task they manage or have waits on moved (QUESTIONS-ANSWER-FLOW-PLAN §4.6): first, it is theirs to act on.
            'moved' => $moved,
            // A question they answered was resolved (§4.3): what was decided, linked.
            'resolved' => $resolved,
            // Someone they suggested answered (R3).
            'suggested' => $suggested,
        ];
    }

    /** "13 of your suggestions are live · 5 questions for you". */
    public function headline(bool $short = false): string
    {
        $s = $this->summary();
        $parts = [];
        if ($s['moved'])
            $parts[] = count($s['moved']) === 1 ? $s['moved'][0]['label'] : count($s['moved']) . ' questions your tasks wait on moved';
        if ($s['live'] > 0)
            $parts[] = $short ? "{$s['live']} live"
                : ($s['live'] === 1 ? 'One of your suggestions is live' : "{$s['live']} of your suggestions are live");
        if ($s['questions'] > 0)
            $parts[] = $s['questions'] === 1 ? '1 question for you' : "{$s['questions']} questions for you";
        if (!$parts && $s['suggested'])
            $parts[] = count($s['suggested']) === 1 ? 'Someone you suggested answered Q' . $s['suggested'][0]['question']
                                                     : count($s['suggested']) . ' people you suggested answered';
        if (!$parts && $s['resolved'])
            $parts[] = count($s['resolved']) === 1 ? "Q{$s['resolved'][0]['question']}, which you answered, is resolved"
                                                    : count($s['resolved']) . ' questions you answered are resolved';
        if (!$parts && $s['planned'])
            $parts[] = count($s['planned']) === 1 ? 'A task was made from your answer' : count($s['planned']) . ' tasks were made from your answers';
        return $parts ? implode(' · ', $parts) : 'What happened with your contributions on Databook';
    }

    public function envelope(): Envelope
    {
        $n = array_sum(array_map(fn ($p) => count($p['made'] ?? []) + count($p['done'] ?? []), $this->projects));
        $moved = array_sum(array_map(fn ($p) => count($p['moved'] ?? []) + count($p['resolved'] ?? []) + count($p['suggested'] ?? []), $this->projects));
        if (!$this->digest && $n === 0 && $moved === 1 && !$this->waiting && collect($this->projects)->contains(fn ($p) => !empty($p['suggested']))) {
            $p = collect($this->projects)->first(fn ($p) => !empty($p['suggested']));
            return new Envelope(subject: "Someone you suggested answered Q{$p['suggested'][0]['question']}: {$p['site']}");
        }
        if (!$this->digest && $n === 0 && $moved === 1 && !$this->waiting && collect($this->projects)->contains(fn ($p) => !empty($p['resolved']))) {
            $p = collect($this->projects)->first(fn ($p) => !empty($p['resolved']));
            return new Envelope(subject: "Q{$p['resolved'][0]['question']}, which you answered, is resolved: {$p['site']}");
        }
        if (!$this->digest && $n === 0 && $moved === 1 && !$this->waiting) {
            $p = collect($this->projects)->first(fn ($p) => !empty($p['moved']));
            return new Envelope(subject: "{$p['moved'][0]['label']}: {$p['site']}");
        }
        if (!$this->digest && $n === 1 && !$moved && !$this->waiting) {
            $p = $this->projects[0];
            $i = ($p['done'] ?? [])[0] ?? ($p['made'] ?? [])[0];
            $what = !empty($p['done']) ? "{$i['ref']} is " . ($i['label'] ?? $i['status_label'] ?? 'closed')
                                       : "{$i['ref']} was made from your answer";
            return new Envelope(subject: "{$what}: {$p['site']}");
        }
        return new Envelope(subject: $this->headline());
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
        return new Content(html: 'emails.contribution-notices', text: 'emails.contribution-notices-text',
                           with: ['s' => $this->summary(), 'first' => $this->firstName(), 'preheader' => $this->headline(true),
                                  'contributions' => $this->contributionsUrl ?? url('/my/contributions')]);
    }
}
