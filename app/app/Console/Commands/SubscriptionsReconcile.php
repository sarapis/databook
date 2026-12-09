<?php

namespace App\Console\Commands;

use App\Custom\ResendContacts;
use App\Identity\Subscriptions;
use Illuminate\Console\Command;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;

/**
 * Nightly: make the Sarapis Resend account agree with Databook's rows, the consent record
 * (docs/PROJECT-UPDATES-PLAN.md §5). It pushes every row not yet pushed or whose last push
 * failed, then checks a sample of the rest topic by topic and pushes any that disagree.
 * Each difference is logged at ERROR (row ids only). It pings its healthcheck
 * (SUBSCRIPTIONS_RECONCILE_HC) only after it looked, so one that stops running is noticed.
 *
 *   docker compose exec -T -u www-data app php artisan subscriptions:reconcile </dev/null
 *
 * Resend off (neither RESEND_API_KEY nor RESEND_UPDATES_KEY): it says so and exits 0 without a
 * ping, so the check goes red until Resend is on, which is the truth. Only the lists whose sync is on
 * are pushed or checked.
 */
class SubscriptionsReconcile extends Command
{
    protected $signature = 'subscriptions:reconcile {--sample=200 : rows checked against Resend each run}';
    protected $description = 'Push email subscriptions to Resend and repair what disagrees';

    public function handle(Subscriptions $subs, ResendContacts $resend): int
    {
        // Each list syncs by its own switch (ResendContacts::enabledFor): Databook Updates by
        // RESEND_UPDATES_KEY, the newsletter and the projects' lists by RESEND_API_KEY.
        $db = DB::connection('accounts');
        $lists = $db->table('email_subscription')->distinct()->pluck('list')
            ->filter(fn ($l) => $resend->enabledFor((string) $l))->values()->all();
        if (!$resend->enabled() && !$resend->enabledFor(Subscriptions::UPDATES)) {
            $this->line('Resend is off (RESEND_API_KEY and RESEND_UPDATES_KEY unset): nothing to reconcile.');
            return self::SUCCESS;
        }
        $pending = $db->table('email_subscription')->whereIn('list', $lists ?: [''])->whereNotNull('subscribed_at')
            ->where(fn ($q) => $q->whereNull('synced_at')->orWhereNotNull('sync_error'))->pluck('id')->all();
        $subs->push($pending);
        $failed = $db->table('email_subscription')->whereIn('id', $pending ?: [0])->whereNotNull('sync_error')->count();
        $drift = 0;
        $sample = $db->table('email_subscription')->whereIn('list', $lists ?: [''])->whereNotNull('synced_at')->whereNull('sync_error')
            ->inRandomOrder()->limit((int) $this->option('sample'))->get();
        foreach ($sample as $r) {
            $topic = $db->table('email_list')->where('list', $r->list)->value('resend_topic_id');
            if (!$topic)
                continue;
            try {
                $there = $resend->topicsOf($r->email, (string) $r->list);
            } catch (\Throwable $e) {
                report($e);
                continue;
            }
            $want = $r->subscribed_at && !$r->unsubscribed_at ? 'opt_in' : 'opt_out';
            if (($there[$topic] ?? null) !== $want) {
                logger()->error('[subscriptions] Resend disagrees with row ' . $r->id . ': pushed again');
                $drift++;
                $subs->push([$r->id]);
            }
        }
        $this->line(count($pending) . ' pushed (' . $failed . ' failed), ' . $sample->count() . ' checked, ' . $drift . ' repaired.');
        if ($failed === 0 && ($hc = (string) env('SUBSCRIPTIONS_RECONCILE_HC', '')) !== '')
            Http::timeout(10)->get($hc);
        return $failed ? self::FAILURE : self::SUCCESS;
    }
}
