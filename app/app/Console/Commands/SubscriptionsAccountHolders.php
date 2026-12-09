<?php

namespace App\Console\Commands;

use App\Identity\Subscriptions;
use Illuminate\Console\Command;
use Illuminate\Support\Facades\DB;

/**
 * Databook Updates (owner, 2026-11-15): every account holder on it, once; nobody else. Run once
 * when it ships (the accounts made before it) and nightly after (scripts/databook-updates.sh):
 * - every person with a sign-in, or whose account a confirmed follow made (made_by 'follow', source
 *   `follower`; owner 2026-11-25), who is not disabled and has no row yet joins (Subscriptions::
 *   onAccount / onFollowAccount; a row they stopped stays stopped);
 * - a live row whose person is disabled, gone, or neither (a reply address's, E1) is ended.
 *
 *   docker compose exec -T -u www-data app php artisan subscriptions:account-holders [--dry-run] </dev/null
 */
class SubscriptionsAccountHolders extends Command
{
    protected $signature = 'subscriptions:account-holders {--dry-run : count, change nothing}';
    protected $description = 'Put every Databook account holder on Databook Updates, and take off those who are not';

    public function handle(Subscriptions $subs): int
    {
        $db = DB::connection('accounts');
        if (!$db->getSchemaBuilder()->hasTable('email_subscription')) {
            $this->error('email_subscription does not exist: run the accounts migrations first.');
            return self::FAILURE;
        }
        // An account holder: a sign-in, or an account a confirmed follow made (made_by 'follow'; owner
        // 2026-11-25: followers are on Databook Updates too, source `follower`).
        $followMade = $db->getSchemaBuilder()->hasColumn('person', 'made_by');
        $holders = $db->table('person')->whereNull('disabled_at')
            ->where(fn ($w) => $w->whereExists(fn ($q) => $q->from('identity')->whereColumn('identity.person_id', 'person.id'))
                ->when($followMade, fn ($w2) => $w2->orWhere('made_by', 'follow')))->get();
        $signedIn = $db->table('identity')->whereIn('person_id', $holders->pluck('id')->all() ?: [0])->pluck('person_id')->flip();
        $have = $db->table('email_subscription')->where('list', Subscriptions::UPDATES)->pluck('email')->flip();
        $join = $holders->filter(fn ($p) => ($e = Subscriptions::clean($p->email)) !== null && !isset($have[$e]));
        $holderIds = $holders->pluck('id')->flip();
        $end = $db->table('email_subscription')->where('list', Subscriptions::UPDATES)->whereNotNull('subscribed_at')
            ->whereNull('unsubscribed_at')->get()->filter(fn ($r) => !$r->person_id || !isset($holderIds[$r->person_id]));
        $this->line($holders->count() . ' account holder(s); ' . $join->count() . ' to join, ' . $end->count() . ' to take off.');
        if ($this->option('dry-run'))
            return self::SUCCESS;
        foreach ($join as $p)
            isset($signedIn[$p->id]) ? $subs->onAccount($p) : $subs->onFollowAccount($p);
        foreach ($end as $r)
            $subs->stop((int) $r->id, 'not_an_account');
        $joined = $db->table('email_subscription')->where('list', Subscriptions::UPDATES)->whereIn('person_id', $join->pluck('id')->all() ?: [0])->count();
        $this->line($joined . ' joined, ' . $end->count() . ' taken off.');
        if ($joined !== $join->count())
            return self::FAILURE;
        return self::SUCCESS;
    }
}
