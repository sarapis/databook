<?php

namespace App\Custom;

use App\Identity\Subscriptions;
use App\Mail\UpdatesConfirmMail;
use Illuminate\Support\Facades\Mail;

/**
 * The footer's "Get Databook's newsletter" (/api/newsletter_subscription). Since
 * docs/PROJECT-UPDATES-PLAN.md (owner, 2026-11-02, D9/D10/Q2): a signup waits for its owner's
 * click on the emailed link, like every list's, and lives in App\Identity\Subscriptions with
 * source `footer`. No account is made. The old JSON file in the app's storage and the
 * Airtable push are retired; `php artisan subscriptions:import-footer` moved what they held.
 *
 * ⚠ Turnstile first (review 2026-11-14 L14, owner): the site-wide cap (Subscriptions::LIMITS
 * 'site') was one bucket a single bot could empty for everyone. A signup now needs a Cloudflare
 * Turnstile token, checked by the api (POST /turnstile/check, action `newsletter`; it holds
 * TURNSTILE_SECRET) and failing CLOSED, BEFORE the caps are counted, so a request without a good
 * token never spends them. The caps stay as the backstop. Tests\Feature\NewsletterTest.
 */
class NewsletterAPI
{
    public const CHECK_EMAIL = 'Check your email: we sent a link to confirm. Nothing is sent until you click it.';
    public const TURNSTILE_ACTION = 'newsletter';
    public const NOT_A_PERSON = 'We could not confirm you are a person. Please try again.';
    public const UNAVAILABLE = 'Signing up by email is not available right now. Please try again later.';

    public static function subscribe(array $params): string
    {
        $email = Subscriptions::clean($params['email'] ?? null);
        if ($email === null)
            return json_encode(['success' => false, 'error' => 'Invalid email address']);
        $ts = (string) ($params['turnstile'] ?? '');
        if ($ts === '')
            return json_encode(['success' => false, 'error' => self::NOT_A_PERSON]);
        [$st, $body] = DatabookAPI::adminReq('/turnstile/check', 'post',
            ['token' => mb_substr($ts, 0, 4096), 'ip' => (string) ($params['ip'] ?? ''), 'action' => self::TURNSTILE_ACTION], 10);
        if ($st !== 200 || ($body['ok'] ?? false) !== true)
            return json_encode(['success' => false,
                'error' => ($body['reason'] ?? '') === 'not_configured' ? self::UNAVAILABLE : self::NOT_A_PERSON]);
        $subs = app(Subscriptions::class);
        if ($subs->overLimit($email, (string) ($params['ip'] ?? '')))
            return json_encode(['success' => false, 'error' => 'Several requests have come recently. Please try again later.']);
        $detail = array_filter(['page' => mb_substr((string) ($params['page'] ?? ''), 0, 300)]);
        $token = $subs->request(null, $email, 'footer', $detail);
        if ($token !== null) {
            try {
                Mail::to($email)->send(new UpdatesConfirmMail(route('updates.confirm', ['token' => $token]), null, url('/')));
            } catch (\Throwable $e) {
                report($e);
                return json_encode(['success' => false, 'error' => 'We could not send the confirmation email. Please try again later.']);
            }
        }
        // The same answer whether or not the address was on the list: it never tells who is.
        return json_encode(['success' => true, 'message' => self::CHECK_EMAIL]);
    }
}
