<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use Illuminate\Http\Request;
use Illuminate\Support\Str;

/**
 * AI helpers (docs/AI-HELPERS-PLAN.md): small AI features placed around the site, the job finder
 * first. One box, <x-db.ai-helper key="job-finder">, used on Joining the City, /jobs-exams, /titles.
 *
 *   POST /titles/by-work {q, min_pay?}      titles matching a description of the work, as cards;
 *                                          no model (H0: the box's plain search, open to everyone).
 *                                          A body, never a query string: what a reader types and
 *                                          their pay floor stay out of every URL and access log
 *   POST /helpers/{key}/ticket             a one-time ticket for one AI run, proxied so the device
 *                                          cookie and Turnstile stay first-party; the run streams
 *                                          from /chat/run, as the site assistant's does
 *   POST /helpers/{key}/rate               👍/👎 on a run or one of its cards
 *
 * The api checks everything that matters (routers/helpers.py): the switches, who may use the
 * helper, the caps, Turnstile (failing closed), the ceiling. This only forwards.
 */
class Helpers extends Controller
{
    const DEVICE_COOKIE = SiteAssistant::DEVICE_COOKIE;
    const DEVICE_DAYS = SiteAssistant::DEVICE_DAYS;
    const KEYS = ['job-finder'];

    /** Whether THIS viewer may run the helper's AI: signed in with HELPERS on, or signed out with
     *  HELPERS_PUBLIC on and a Turnstile key. Off, the box still searches titles (no model). */
    public static function aiFor(Request $request): bool
    {
        if (!config('ask.helpers'))
            return false;
        if ($request->attributes->get('me'))
            return true;
        return config('ask.helpers_public') && (string) config('services.turnstile.site_key') !== '';
    }

    private static function device(Request $request): string
    {
        $device = (string) $request->cookie(self::DEVICE_COOKIE, '');
        return preg_match('/^[A-Za-z0-9_-]{16,128}$/', $device) ? $device : Str::random(32);
    }

    private static function cookieFor(string $device)
    {
        return cookie(self::DEVICE_COOKIE, $device, self::DEVICE_DAYS * 24 * 60, '/', null, true, true, false, 'Lax');
    }

    /** POST /titles/by-work: the plain search, no model. */
    public function byWork(Request $request)
    {
        $q = mb_substr(trim($request->textInput('q', '')), 0, 200);
        $params = ['q' => $q, 'limit' => 8];
        $pay = preg_replace('/[^0-9]/', '', $request->textInput('min_pay', ''));
        if ($pay !== '' && (int) $pay <= 1000000)
            $params['min_pay'] = (int) $pay;
        if ($request->textInput('has_postings', '') === '1')
            $params['has_postings'] = true;
        [$status, $got] = DatabookAPI::adminReq('/get/titles/by-work', 'post', $params, 8);
        if ($status !== 200 || !is_array($got) || !array_key_exists('cards', $got))
            return response()->json(['detail' => "Titles can't be searched just now. Try again shortly."], 503)
                ->header('Cache-Control', 'no-store');
        return response()->json(['cards' => $got['cards'], 'words' => $got['words'] ?? [], 'note' => $got['note'] ?? null,
            'available' => $got['available'] ?? true])->header('Cache-Control', 'no-store');
    }

    /** POST /helpers/{key}/ticket {request?, inputs?, refine_of?, turnstile?} */
    public function ticket(Request $request, string $key)
    {
        abort_unless(in_array($key, self::KEYS, true) && config('ask.helpers'), 404);
        $device = self::device($request);
        $payload = ['device' => $device, 'ip' => (string) $request->ip()];
        $inputs = [];
        $pay = preg_replace('/[^0-9]/', '', $request->textInput('min_pay', ''));
        if ($pay !== '')
            $inputs['min_pay'] = (int) $pay;
        $edu = $request->textInput('education', '');
        if ($edu !== '')
            $inputs['education'] = mb_substr($edu, 0, 20);
        $exam = $request->input('exam_ok');
        if ($exam !== null && $exam !== '')
            $inputs['exam_ok'] = in_array($exam, [true, 1, '1', 'true', 'yes'], true);
        if ($inputs)
            $payload['inputs'] = $inputs;
        $refine = $request->input('refine_of');
        if (is_numeric($refine) && (int) $refine > 0)
            $payload['refine_of'] = (int) $refine;
        $token = $request->textInput('turnstile', '');
        if ($token !== '')
            $payload['turnstile'] = substr($token, 0, 4096);
        [$status, $body] = DatabookAPI::adminReq('/helpers/' . $key . '/ticket', 'post', $payload, 15);
        $cookie = self::cookieFor($device);
        if ($status === 200 && is_array($body) && !empty($body['ticket']))
            return response()->json(['ticket' => $body['ticket'], 'runs_left' => $body['runs_left'] ?? null])
                ->header('Cache-Control', 'no-store')->withCookie($cookie);
        if (is_array($body) && isset($body['code']) && in_array($status, [400, 403, 404, 409, 422, 429, 503], true))
            return response()->json(['code' => $body['code'], 'detail' => $body['detail'] ?? 'This cannot run right now.'],
                $status)->header('Cache-Control', 'no-store')->withCookie($cookie);
        return response()->json(['code' => 'unavailable',
            'detail' => "This can't be reached right now. Try again shortly."], 503)->header('Cache-Control', 'no-store');
    }

    /** POST /helpers/{key}/rate {run_id, target?, rating, reasons[], comment} */
    public function rate(Request $request, string $key)
    {
        abort_unless(in_array($key, self::KEYS, true) && config('ask.helpers'), 404);
        $rating = in_array($request->input('rating'), ['up', 'down'], true) ? $request->input('rating') : null;
        $run = $request->input('run_id');
        if (!$rating || !is_numeric($run) || (int) $run < 1)
            return response()->json(['detail' => 'Choose 👍 or 👎.'], 422);
        $reasons = array_values(array_intersect(array_keys(AskFeedback::REASONS),
            array_filter((array) $request->input('reasons', []), 'is_string')));
        $payload = ['kind' => 'helper', 'helper_run_id' => (int) $run, 'rating' => $rating, 'reasons' => $reasons,
                    'comment' => mb_substr(trim($request->textInput('comment', '')), 0, 2000)];
        $target = strtoupper(preg_replace('/[^0-9A-Za-z]/', '', $request->textInput('target', '')));
        if ($target !== '' && strlen($target) <= 8)
            $payload['target_key'] = $target;
        if (!$request->attributes->get('me'))
            $payload['device'] = self::device($request);
        [$s, $b] = DatabookAPI::adminReq('/ask/feedback', 'post', $payload, 10);
        if ($s === 201)
            return response()->json(['ok' => true])->header('Cache-Control', 'no-store');
        return response()->json(['detail' => is_array($b) ? ($b['detail'] ?? 'That rating could not be saved.') : 'That rating could not be saved.'],
            in_array($s, [404, 422, 429], true) ? $s : 503)->header('Cache-Control', 'no-store');
    }
}
