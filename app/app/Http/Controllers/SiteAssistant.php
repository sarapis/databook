<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use Illuminate\Http\Request;
use Illuminate\Support\Str;

/**
 * A project site's public assistant (owner, 2026-10-28): the corner chat on /sites/{project},
 * open to everyone, answered by the default model from the site's own pages with no lookups
 * (agent/site_answer.py). This only proxies the api's public ticket (routers/ask.py
 * public_ticket), which checks everything that matters: the switch, the site, the Turnstile
 * token (failing closed with no secret), the per-device, per-network and per-person caps,
 * and the site-wide daily ceiling. The device id is a random value in an encrypted,
 * first-party cookie; the api keeps only an HMAC of it per day.
 */
class SiteAssistant extends Controller
{
    const DEVICE_COOKIE = 'db_ask_device';
    const DEVICE_DAYS = 365;

    public static function enabled(): bool
    {
        return config('ask.enabled') && config('ask.public');
    }

    public function ticket(Request $request, string $project)
    {
        abort_unless(self::enabled(), 404);
        $device = (string) $request->cookie(self::DEVICE_COOKIE, '');
        if (!preg_match('/^[A-Za-z0-9_-]{16,128}$/', $device))
            $device = Str::random(32);
        $payload = ['device' => $device, 'ip' => (string) $request->ip(), 'project' => $project];
        $token = $request->textInput('turnstile', '');
        if ($token !== '')
            $payload['turnstile'] = substr($token, 0, 4096);
        [$status, $body] = DatabookAPI::adminReq('/ask/public/ticket', 'post', $payload, 15);
        $cookie = cookie(self::DEVICE_COOKIE, $device, self::DEVICE_DAYS * 24 * 60, '/', null, true, true, false, 'Lax');
        if ($status === 200 && is_array($body) && !empty($body['ticket']))
            return response()->json([
                'ticket' => $body['ticket'],
                'questions_left' => $body['questions_left'] ?? null,
            ])->header('Cache-Control', 'no-store')->withCookie($cookie);
        // The api's own refusals pass through with their reason (quota, Turnstile, ceiling).
        if (is_array($body) && isset($body['code']) && in_array($status, [400, 403, 404, 409, 429, 503], true))
            return response()->json(['code' => $body['code'], 'detail' => $body['detail'] ?? 'You cannot ask right now.'],
                $status)->header('Cache-Control', 'no-store')->withCookie($cookie);
        return response()->json(['code' => 'unavailable',
            'detail' => "The assistant can't be reached right now. Try again shortly."], 503)->header('Cache-Control', 'no-store');
    }
}
