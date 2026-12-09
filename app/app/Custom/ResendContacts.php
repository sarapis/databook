<?php

namespace App\Custom;

use Illuminate\Http\Client\RequestException;
use Illuminate\Support\Facades\Http;
use RuntimeException;
use stdClass;

/**
 * The Sarapis Resend account's contacts (docs/PROJECT-UPDATES-PLAN.md §5, D7): where the
 * Databook list is sent from. Only App\Identity\Subscriptions calls it; Databook's own rows
 * are the consent record and win any disagreement (the nightly `subscriptions:reconcile`).
 *
 * ⚠ Contacts are shared by the WHOLE Sarapis account, so this opts a contact in and out of
 *   DATABOOK'S OWN topics only (one per list), and NEVER sets a contact's account-wide
 *   `unsubscribed` flag: that would stop every other Sarapis mailing to them.
 * ⚠ Off (a no-op) until RESEND_API_KEY is set: a key with full access to the account, in
 *   secrets/app-mail.env, never in a commit. The SMTP password that sends mail is not it.
 */
class ResendContacts
{
    private const BASE = 'https://api.resend.com';

    public function enabled(): bool
    {
        return (string) config('services.resend.key') !== '';
    }

    /**
     * Whether ONE list syncs: Databook Updates by its own key (RESEND_UPDATES_KEY), every other list
     * by RESEND_API_KEY. So the account holders' list can be in Resend while the newsletter and the
     * projects' lists stay out, and the other way round.
     */
    public function enabledFor(string $list): bool
    {
        return $this->keyFor($list) !== '';
    }

    private function keyFor(string $list): string
    {
        return (string) config($list === \App\Identity\Subscriptions::UPDATES ? 'services.resend.updates_key' : 'services.resend.key');
    }

    /** The segment a list's live contacts are in: Databook Updates its own, the rest RESEND_SEGMENT_ID. */
    private function segmentFor(string $list): string
    {
        return (string) config($list === \App\Identity\Subscriptions::UPDATES ? 'services.resend.updates_segment' : 'services.resend.segment');
    }

    /** Attempts per call when Resend answers 429 (its API allows a few calls a second per key). */
    public const TRIES = 4;

    /** The longest wait honoured from a Retry-After header, in seconds: a nightly job must not stall. */
    public const MAX_WAIT = 10;

    /**
     * Every call waits and tries again on a 429, ONLY a 429: a bulk push (`Subscriptions::push`,
     * the nightly reconcile) makes 2–4 calls a row and would otherwise mark most rows `sync_error`.
     * After the last try the 429 comes back as the response, and each caller's failure path runs.
     */
    private function http(string $list = '')
    {
        return Http::withToken($this->keyFor($list))->acceptJson()->timeout(8)
            ->retry(self::TRIES, fn (int $attempt, $e) => self::waitMs($attempt, $e),
                fn ($e) => $e instanceof RequestException && $e->response->status() === 429, throw: false);
    }

    /** Milliseconds before the next try: Resend's Retry-After (seconds) when it sends one, else 1s, 2s, 3s. */
    public static function waitMs(int $attempt, $e): int
    {
        $after = $e instanceof RequestException ? trim((string) $e->response->header('Retry-After')) : '';
        $seconds = ctype_digit($after) ? max(1, (int) $after) : $attempt;
        return min($seconds, self::MAX_WAIT) * 1000;
    }

    /** One row's state in Resend: the contact (with its source), Databook's segment, its list's topic. */
    public function sync(stdClass $row, ?string $topic): void
    {
        $email = (string) $row->email;
        $live = $row->subscribed_at && !$row->unsubscribed_at;
        $list = (string) $row->list;
        // Where the contact came from, visible when sending from Resend: the newsletter's first source,
        // and Databook Updates' (`account` or `follower`; owner 2026-11-25: mark the followers). Each
        // contact property must exist in Resend before it is sent (docs/FOLLOW-ACCOUNTS-PLAN.md §7).
        $props = match ($list) {
            \App\Identity\Subscriptions::DATABOOK => ['databook_source' => (string) $row->source],
            \App\Identity\Subscriptions::UPDATES => ['databook_updates_source' => (string) $row->source],
            default => [],
        };
        $segment = $this->segmentFor($list);
        $r = $this->http($list)->post(self::BASE . '/contacts', array_filter([
            'email' => $email,
            'properties' => $props ?: null,
            'segments' => $segment !== '' && $live ? [['id' => $segment]] : null,
        ]));
        if (!$r->successful() && !in_array($r->status(), [409, 422], true))
            throw new RuntimeException('resend contact ' . $r->status());
        if ($props && !$r->successful()) {
            $u = $this->http($list)->patch(self::BASE . '/contacts/' . rawurlencode($email), ['properties' => $props]);
            if (!$u->successful())
                throw new RuntimeException('resend contact update ' . $u->status());
        }
        // An existing contact joins the segment; a failure is the row's sync_error, never "synced"
        // (review 2026-11-20 L7). 409/422 read as "already in it", as for the contact itself above.
        if ($segment !== '' && $live && !$r->successful()) {
            $s = $this->http($list)->post(self::BASE . '/contacts/' . rawurlencode($email) . '/segments/' . rawurlencode($segment));
            if (!$s->successful() && !in_array($s->status(), [409, 422], true))
                throw new RuntimeException('resend segment add ' . $s->status());
        }
        // Databook Updates is a segment they can leave (owner, 2026-11-15): a stopped row leaves it.
        if ($segment !== '' && !$live && $list === \App\Identity\Subscriptions::UPDATES) {
            $d = $this->http($list)->delete(self::BASE . '/contacts/' . rawurlencode($email) . '/segments/' . rawurlencode($segment));
            if (!$d->successful() && $d->status() !== 404)
                throw new RuntimeException('resend segment remove ' . $d->status());
        }
        // The list's topic is what opts the contact in or out: without one (it could not be made)
        // the row is NOT synced, so an unsubscribe is never marked done in Resend when it is not
        // (review 2026-11-20 L7); the nightly reconcile tries the topic again.
        if ($topic === null)
            throw new RuntimeException('resend topic unavailable');
        $t = $this->http($list)->patch(self::BASE . '/contacts/' . rawurlencode($email) . '/topics',
            [['id' => $topic, 'subscription' => $live ? 'opt_in' : 'opt_out']]);
        if (!$t->successful())
            throw new RuntimeException('resend topics ' . $t->status());
    }

    /** Make a topic (opt-out by default: only Databook's rows opt anyone in). Its id, or null. */
    public function makeTopic(string $list, string $name): ?string
    {
        if (!$this->enabledFor($list))
            return null;
        $r = $this->http($list)->post(self::BASE . '/topics', ['name' => mb_substr($name, 0, 50), 'default_subscription' => 'opt_out']);
        return $r->successful() && is_string($r->json('id')) ? $r->json('id') : null;
    }

    /** A contact's topic subscriptions: [topic id => 'opt_in'|'opt_out'], or null when it is not in Resend. */
    public function topicsOf(string $email, string $list = ''): ?array
    {
        $r = $this->http($list)->get(self::BASE . '/contacts/' . rawurlencode($email) . '/topics');
        if ($r->status() === 404)
            return null;
        if (!$r->successful())
            throw new RuntimeException('resend topics read ' . $r->status());
        $out = [];
        foreach ((array) ($r->json('data') ?? []) as $t)
            if (is_array($t) && isset($t['id']))
                $out[$t['id']] = (string) ($t['subscription'] ?? '');
        return $out;
    }

    /**
     * A webhook's signature (Resend signs with Svix): `svix-id`, `svix-timestamp` and
     * `svix-signature` over "id.timestamp.body", HMAC-SHA256 with the base64 secret after
     * `whsec_`. Within five minutes, so a replay of an old one is refused.
     */
    public static function verifyWebhook(string $body, ?string $id, ?string $timestamp, ?string $signature, string $secret): bool
    {
        if ($secret === '' || !$id || !$timestamp || !$signature || !ctype_digit($timestamp) || abs(time() - (int) $timestamp) > 300)
            return false;
        $key = base64_decode(str_starts_with($secret, 'whsec_') ? substr($secret, 6) : $secret, true);
        if ($key === false)
            return false;
        $expected = base64_encode(hash_hmac('sha256', $id . '.' . $timestamp . '.' . $body, $key, true));
        foreach (preg_split('/\s+/', trim($signature)) as $part) {
            [$v, $sig] = array_pad(explode(',', $part, 2), 2, '');
            if ($v === 'v1' && hash_equals($expected, $sig))
                return true;
        }
        return false;
    }
}
