<?php

namespace App\Custom;

use App\Mail\FollowUpdateMail;
use App\Mail\FollowWelcomeMail;
use App\Mail\TitleFollowConfirmMail;
use Illuminate\Mail\Mailable;

/**
 * The follow emails with fixed sample data, for /admin/emails (App\Http\Controllers\FollowEmailsAdmin).
 * The same Mailables and views the real sends use; the updates are what the api's
 * /restricted/follows/due answered in test_follow_journey.py (the real detector and handlers on
 * Postgres), the fixtures FollowTest sends too: tests/fixtures/follow-journey/due-*.json.
 *
 * ⚠ No real address, no working link: every stop and manage link is a sample one that the app
 * refuses (a signature of "sample" never verifies), and the fixtures' readers are example.org.
 */
class FollowEmailSamples
{
    /** type => [label, when it is sent]; the page's order. */
    public const TYPES = [
        'confirm' => ['Confirmation', 'When someone asks to follow by email. Nothing is sent to the address again unless they press its button.'],
        'welcome' => ['Welcome', 'Once, when that button is pressed: what they follow, what they chose, and what happened lately.'],
        'digest' => ['Daily email', 'One a day at most (or on Mondays for a weekly reader), with everything new on what they follow.'],
        // "Right away" is gone (FOLLOWING-EXPANSION-PLAN §3b, 2026-12-01): no sample, since none is sent.
    ];

    public const SAMPLE_SIG = '0000000000000000';
    public const SAMPLE_HASH = '00000000000000000000000000000000';

    public static function make(string $type): ?Mailable
    {
        return match ($type) {
            'confirm' => self::confirm(),
            'welcome' => self::welcome(),
            'digest' => self::update($type),
            default => null,
        };
    }

    /** What the reader chose, in the follow panel's own words (api modules/follows OPTIONS): all but one, as a reader might. */
    private const CHOSEN = ["An exam's application window is announced", 'A new eligible list is established',
        'Names are certified from one of its lists'];

    private static function due(string $mode): array
    {
        return json_decode((string) file_get_contents(base_path('tests/fixtures/follow-journey/due-' . $mode . '.json')), true) ?: [];
    }

    /** The digest fixture's reader and follow: the title every sample is about. */
    private static function digestFollow(): array
    {
        $r = self::due('digest')['readers'][0] ?? [];
        return [$r, $r['follows'][0] ?? ['id' => 0, 'label' => 'Sample title', 'url' => url('/'), 'kind' => 'title', 'events' => []]];
    }

    private static function stopUrl(int $id): string
    {
        return route('follow.off', ['id' => $id, 'sig' => self::SAMPLE_SIG]);
    }

    private static function manageUrl(): string
    {
        return route('follow.manage', ['h' => self::SAMPLE_HASH, 'sig' => self::SAMPLE_SIG]);
    }

    private static function confirm(): Mailable
    {
        [, $f] = self::digestFollow();
        $code = basename(parse_url((string) $f['url'], PHP_URL_PATH) ?: 'sample');
        return new TitleFollowConfirmMail(route('follow.confirm', ['token' => 'sample-token-0000', 'from' => '/t/' . $code]),
            (string) $f['label'], $code, 'title', self::CHOSEN, 'digest', 'weekly');
    }

    private static function welcome(): Mailable
    {
        [$r, $f] = self::digestFollow();
        // "Lately": the fixture's events as dated context, as the api's `lately` gives them.
        $lately = array_map(fn ($e) => ['sentence' => (string) $e['sentence'], 'record_url' => $e['record_url'] ?? null,
            'source_url' => $e['source_url'] ?? null, 'on' => $e['occurred_on'] ?? null], (array) ($f['events'] ?? []));
        return new FollowWelcomeMail((string) $f['label'], (string) $f['url'], (string) ($f['kind'] ?? 'title'), self::CHOSEN,
            'digest', (string) ($r['cadence'] ?? 'weekly'), $lately, self::manageUrl(), self::stopUrl((int) $f['id']));
    }

    /** As follows:send builds it (App\Console\Commands\FollowsSend), with sample links. */
    private static function update(string $mode): Mailable
    {
        $r = self::due($mode)['readers'][0] ?? ['follows' => []];
        $follows = array_map(fn ($f) => ['label' => (string) $f['label'], 'url' => (string) $f['url'], 'events' => (array) $f['events'],
            'stop_url' => self::stopUrl((int) $f['id'])], (array) $r['follows']);
        return new FollowUpdateMail($mode, $follows, self::manageUrl(), (string) ($r['cadence'] ?? 'weekly'),
            route('follow.stopall', ['h' => self::SAMPLE_HASH, 'sig' => self::SAMPLE_SIG]));
    }

    /** The plain-text part, rendered from the Mailable's own text view and data. */
    public static function text(Mailable $m): string
    {
        $content = $m->content();
        return view($content->text, $m->buildViewData())->render();
    }
}
