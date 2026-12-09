<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\ResendContacts;
use App\Identity\Subscriptions;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Log;

/**
 * Resend's webhook (docs/PROJECT-UPDATES-PLAN.md §5): what happened to an address in the
 * Sarapis account flows back to Databook's rows, the consent record.
 * - A bounce, a complaint or a suppression ends every row of the address (it can't be mailed).
 * - A contact's topics changed (its owner used Resend's preferences page): a Databook topic
 *   opted out ends that list's row. An opt-IN there changes nothing: only Databook's own
 *   signup opts anyone in.
 * - Anything else is acknowledged and ignored.
 * Signed with Svix; an unsigned or stale request is a 401 and changes nothing.
 *
 * ⚠ A 2xx tells Resend the event is handled, and it is never sent again. So an event whose work
 *   could not be done (a reply not fetched, not decided or not posted; a bounce the api did not
 *   record) is answered 503 and Resend redelivers it (review 2026-11-20 M3). Every step here is
 *   safe to repeat: stopAddress ends only live rows, the api's opt-out is an upsert, and a
 *   reply is held or posted once per message id (routers/site_questions.py).
 */
class ResendWebhook extends Controller
{
    public function handle(Request $request, Subscriptions $subs)
    {
        $body = $request->getContent();
        if (!ResendContacts::verifyWebhook($body, $request->header('svix-id'), $request->header('svix-timestamp'),
                                           $request->header('svix-signature'), (string) config('services.resend.webhook_secret')))
            return response()->json(['ok' => false], 401);
        $event = json_decode($body, true);
        $type = (string) ($event['type'] ?? '');
        $data = is_array($event['data'] ?? null) ? $event['data'] : [];
        $emails = array_filter(array_map(fn ($e) => Subscriptions::clean(is_string($e) ? $e : null),
            (array) ($data['to'] ?? $data['email'] ?? [])));
        $ended = 0;
        // A bounce Resend marks TRANSIENT (a full mailbox, a greylist) stops nothing: one such
        // bounce stopped every email to the address for good (review 2026-11-22 C10). A
        // permanent or unmarked bounce, a complaint and a suppression still stop the address.
        $transient = $type === 'email.bounced' && is_array($data['bounce'] ?? null)
            && strtolower((string) ($data['bounce']['type'] ?? '')) === 'transient';
        if ($transient) {
            Log::info('[resend] a transient bounce: the address is not stopped');
        } elseif (in_array($type, ['email.bounced', 'email.complained', 'suppression.added'], true)) {
            $complaint = $type === 'email.complained';
            $unrecorded = 0;
            foreach ($emails as $e) {
                // 'complaint', apart from 'resend' (a topic opted out on Resend's page): a form never
                // asks to re-subscribe a complaint (Subscriptions::request, review 2026-11-20 M5).
                $ended += $subs->stopAddress($e, $complaint ? 'complaint' : 'bounce');
                // ...and no one's suggestion reaches it again (QUESTIONS-ANSWER-FLOW-PLAN §4.5), nor any
                // notice: the api's /notices/due asks the same list (review 2026-11-20 M6).
                [$st] = DatabookAPI::adminReq('/project-sites/_recommendations/optout', 'post',
                    ['email' => $e, 'source' => $complaint ? 'complaint' : 'bounce'], 10);
                if ($st !== 200)
                    $unrecorded++;
            }
            if ($unrecorded) {
                Log::error('[resend] a ' . $type . ' was not recorded by the api for ' . $unrecorded . ' address(es): Resend sends it again');
                return response()->json(['ok' => false, 'retry' => true], 503);
            }
        } elseif ($type === 'email.received') {
            // A reply to a suggestion email (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §10): the api decides.
            if ((string) config('services.resend.reply_domain') !== '') {
                $outcome = app(\App\Custom\InboundReplies::class)->handle($data);
                if (in_array($outcome, \App\Custom\InboundReplies::RETRY, true))
                    return response()->json(['ok' => false, 'retry' => true], 503);
            }
        } elseif ($type === 'contact.topics.updated' || $type === 'contact.updated') {
            $topics = DB::connection('accounts')->table('email_list')->whereNotNull('resend_topic_id')->pluck('list', 'resend_topic_id');
            foreach ($emails as $e)
                foreach ((array) ($data['topics'] ?? []) as $t)
                    if (is_array($t) && ($t['subscription'] ?? '') === 'opt_out' && isset($topics[$t['id'] ?? '']))
                        foreach (DB::connection('accounts')->table('email_subscription')->where('email', $e)
                                     ->where('list', $topics[$t['id']])->whereNull('unsubscribed_at')->pluck('id') as $id) {
                            DB::connection('accounts')->table('email_subscription')->where('id', $id)
                                ->update(['unsubscribed_at' => now(), 'unsubscribe_via' => 'resend', 'confirm_hash' => null, 'requested_at' => null]);
                            $ended++;
                        }
        }
        return response()->json(['ok' => true, 'ended' => $ended]);
    }
}
