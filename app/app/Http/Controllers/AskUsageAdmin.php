<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;

/**
 * Ask Databook usage, for ADMINS ONLY: who asks, what it costs, what was refused, and what
 * people said about the answers (the Administration menu, owner 2026-12-02).
 *
  *   /admin/usage/ask               totals by week and day, people, refusals, feedback, and the
 *                                  project sites' public assistants
 *   /admin/usage/ask/people/{id}   one person: every conversation turn by turn (a refused turn
 *                                  included), their tickets, days and ratings
 *
 * PRIVATE: people's questions and answers. Gated twice: the routes carry workspace:admin and
 * the api checks the person's admin grant itself (routers/ask_usage.py, /restricted/, never
 * edge-cached). The health-check probe (scripts/ask-health.sh) and the launch's test ids are
 * the api's to tell apart; this page shows them on their own lines, never in real use.
 */
class AskUsageAdmin extends Controller
{
    private const HEADERS = ['Cache-Control' => 'private, no-store', 'X-Robots-Tag' => 'noindex, nofollow'];

    public function index()
    {
        abort_unless(config('identity.enabled') && config('ask.enabled'), 404);
        [$s, $b] = DatabookAPI::adminReq('/restricted/ask-usage', 'get', null, 20);
        $ok = $s === 200 && is_array($b) && is_array($b['totals'] ?? null);
        return response()->view('admin.ask-usage', [
            'u' => $ok ? $b : null,
            'apiStatus' => $s,
            'pagetitle' => 'Ask Databook usage | Admin',
        ])->withHeaders(self::HEADERS);
    }

    public function person(string $id)
    {
        abort_unless(config('identity.enabled') && config('ask.enabled'), 404);
        [$s, $b] = DatabookAPI::adminReq('/restricted/ask-usage/people/' . $id, 'get', null, 20);
        abort_if($s === 404, 404);
        $ok = $s === 200 && is_array($b) && is_array($b['conversations'] ?? null);
        return response()->view('admin.ask-usage-person', [
            'p' => $ok ? $b : null,
            'id' => (int) $id,
            'apiStatus' => $s,
            'pagetitle' => 'Ask Databook usage: person ' . (int) $id . ' | Admin',
        ])->withHeaders(self::HEADERS);
    }

    /** "$0.0095" under a dollar, "$7.58" from one up: the chat's costs are fractions of a cent. */
    public static function usd($v): string
    {
        $v = (float) $v;
        return '$' . number_format($v, abs($v) >= 1 ? 2 : 4);
    }

    /** An api timestamp as New York time; a bare date as itself. */
    public static function when($v, bool $time = true): string
    {
        if (!is_string($v) || $v === '')
            return '—';
        try {
            $d = \Carbon\Carbon::parse($v);
        } catch (\Throwable $e) {
            return '—';
        }
        if (strlen($v) === 10)
            return \App\Custom\DateText::date($v);
        return $time ? \App\Custom\DateText::dateTime($d) : \App\Custom\DateText::date($d);
    }

    /** How a person is named on these pages: the probe and test ids by what they are. */
    public static function who(int $id, ?string $kind, ?array $names): string
    {
        if ($kind === 'probe')
            return 'Health-check probe (' . $id . ')';
        if ($kind === 'test')
            return 'Test id ' . $id;
        $n = trim((string) ($names[$id] ?? ''));
        return $n !== '' ? $n : 'Person ' . $id;
    }
}
