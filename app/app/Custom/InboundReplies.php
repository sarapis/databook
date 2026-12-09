<?php

namespace App\Custom;

use App\Identity\People;
use App\Mail\ReplyReceiptMail;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Facades\Log;
use Illuminate\Support\Facades\Mail;
use Throwable;

/**
 * A reply to a suggestion email (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §10), from Resend's signed
 * `email.received` webhook (ResendWebhook verified it). This fetches the message from Resend, asks
 * the api what happens to it (routers/site_questions.py /_replies/received: every §10.3 check
 * there), and for a reply to be posted finds or makes the person for the address (E1,
 * People::forReplyAddress) and has the api post it. Then the receipt, to whom the api says.
 *
 * ⚠ Never posts anything itself: the api decides and writes. A message it could not fetch, have
 *   decided, find a person for or have posted returns one of RETRY: the webhook then answers 503
 *   and Resend sends it again (review 2026-11-20 M3); the api holds and posts once per message id.
 * ⚠ Logs ids and outcomes, never an address or a body.
 */
class InboundReplies
{
    /** The outcomes that did nothing for good, so the webhook asks Resend to send it again. */
    public const RETRY = ['not fetched', 'not decided', 'no person', 'not posted'];

    public function __construct(private People $people)
    {
    }

    /** @param array $data the webhook's `data` ({email_id, ...}) */
    public function handle(array $data): string
    {
        $id = (string) ($data['email_id'] ?? $data['id'] ?? '');
        if (!preg_match('/^[A-Za-z0-9_\-]{8,80}$/', $id))
            return 'no email id';
        $msg = $this->fetch($id);
        if ($msg === null)
            return 'not fetched';
        [$st, $d] = DatabookAPI::adminReq('/project-sites/_replies/received', 'post', $msg, 15);
        if ($st !== 200 || !is_array($d)) {
            Log::error('[replies] the api did not decide reply ' . $id . " ($st)");
            return 'not decided';
        }
        $action = (string) ($d['action'] ?? '');
        $receipt = $d['receipt'] ?? null;
        $extra = [];
        if ($action === 'post') {
            $person = $this->people->forReplyAddress((string) $d['receipt_to']);
            if ($person === null) {
                // The address's account is disabled, or two people hold it: a retry finds the same.
                // Held for the managers instead (review 2026-11-22 C9); retried only if THAT fails.
                [$sth, $h] = DatabookAPI::adminReq('/project-sites/_replies/hold', 'post', [
                    'recommendation_id' => (int) $d['recommendation_id'], 'answer' => (string) $d['answer'],
                    'message_id' => $msg['message_id'],
                ], 15);
                if ($sth !== 200 || !is_array($h)) {
                    Log::error('[replies] no person for reply ' . $id . ", and it was not held ($sth)");
                    return 'no person';
                }
                Log::warning('[replies] no person could be made for reply ' . $id . ': held for the managers');
                return (string) ($h['action'] ?? 'hold');
            }
            [$st2, $p] = DatabookAPI::adminReq('/project-sites/_replies/post', 'post', [
                'recommendation_id' => (int) $d['recommendation_id'], 'person_id' => (int) $person->id,
                'answer' => (string) $d['answer'], 'message_id' => $msg['message_id'],
            ], 20);
            if ($st2 !== 200 || !is_array($p)) {
                Log::error('[replies] reply ' . $id . " was not posted ($st2)");
                return 'not posted';
            }
            $action = (string) ($p['action'] ?? '');
            if ($action === 'duplicate')
                return 'duplicate';
            $receipt = $p['receipt'] ?? ($action === 'posted' ? 'posted' : null);
            if ($action === 'posted')
                $extra = ['takedown' => route('reply.takedown', ['token' => $p['takedown_token']])];
            $d['site'] = $p['site'] ?? $d['site'];
        }
        $domain = (string) config('services.resend.reply_domain');
        $extra['reply_to'] = $domain === '' ? null : collect(array_merge($msg['to'], $msg['cc']))
            ->map(fn ($a) => preg_match('/[A-Za-z0-9._\-]+@' . preg_quote($domain, '/') . '/i', (string) $a, $m) ? $m[0] : null)->filter()->first();
        if ($receipt && !empty($d['receipt_to']))
            $this->receipt((string) $d['receipt_to'], (string) $receipt, $d, $extra);
        Log::info('[replies] reply ' . $id . ': ' . $action . ' (' . ($d['reason'] ?? 'ok') . ')');
        return $action;
    }

    /** The message as Resend received it: {message_id, from, to, cc, headers, text, html}, or null. */
    private function fetch(string $id): ?array
    {
        // Its own key (RESEND_RECEIVING_KEY), never RESEND_API_KEY: that one also turns on the contact sync.
        $key = (string) config('services.resend.receiving_key');
        if ($key === '') {
            // The reply domain is on and its key is not: every reply would be lost unsaid. Loud, and
            // tried again once the key is set (review 2026-11-20 M3).
            Log::error('[replies] RESEND_RECEIVING_KEY is not set while the reply domain is: reply ' . $id . ' was not fetched');
            return null;
        }
        try {
            $r = Http::withToken($key)->acceptJson()->timeout(10)->get('https://api.resend.com/emails/receiving/' . rawurlencode($id));
        } catch (Throwable $e) {
            report($e);
            return null;
        }
        if (!$r->successful()) {
            Log::error('[replies] Resend did not give reply ' . $id . ' (' . $r->status() . ')');
            return null;
        }
        $j = $r->json();
        $headers = $j['headers'] ?? [];
        if (array_is_list($headers)) {   // [{name, value}] → {name: value}, a repeated name → [values], top first
            // ⚠ Never last-one-wins (review 2026-11-20 M2): the api trusts only the FIRST
            // Authentication-Results, the receiving server's; the ones below are the sender's.
            $byName = [];
            foreach ($headers as $h) {
                if (!is_array($h) || !isset($h['name']))
                    continue;
                $byName[(string) $h['name']][] = (string) ($h['value'] ?? '');
            }
            $headers = array_map(fn ($v) => count($v) === 1 ? $v[0] : $v, $byName);
        }
        $one = fn (string $n) => is_array($headers[$n] ?? null) ? ($headers[$n][0] ?? null) : ($headers[$n] ?? null);
        return ['message_id' => (string) ($j['message_id'] ?? $one('Message-ID') ?? $one('Message-Id') ?? $id),
                'from' => (string) ($j['from'] ?? ''), 'to' => array_values((array) ($j['to'] ?? [])),
                'cc' => array_values((array) ($j['cc'] ?? [])), 'headers' => $headers,
                'text' => (string) ($j['text'] ?? ''), 'html' => (string) ($j['html'] ?? '')];
    }

    public function receipt(string $to, string $kind, array $d, array $extra = []): void
    {
        $number = (int) ($d['number'] ?? 0);
        $question = $number && !empty($d['project'])
            ? route('project-site.question', ['project' => $d['project'], 'number' => $number]) : null;
        try {
            Mail::to($to)->send(new ReplyReceiptMail($kind, $number, (string) ($d['site'] ?? ''), $d['answer'] ?? null,
                $question, $extra['takedown'] ?? null, route('identity.account'), $extra['reply_to'] ?? null));
        } catch (Throwable $e) {
            Log::error('[replies] a ' . $kind . ' receipt was not sent: ' . get_class($e));
        }
    }
}
