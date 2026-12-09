<?php

namespace App\Console\Commands;

use App\Custom\DatabookAPI;
use App\Custom\MyFollows;
use App\Identity\People;
use App\Identity\Subscriptions;
use Illuminate\Console\Command;

/**
 * The followers from before accounts get one too (owner, 2026-11-25: "They gave us their email
 * address so they got an account. Do we need to ask them again?"). For each address with a confirmed
 * follow and no account on it (the api's /restricted/follows/without-account): its Databook account
 * is made or found (People::forFollowAddress, as a confirm does), the follows are put on it, and it
 * joins Databook Updates marked `follower` (Subscriptions::onFollowAccount). Nothing is emailed.
 * Run once after the deploy; a second run finds nothing left. Dry run by default. Counts only,
 * never an address.
 *
 *   docker compose exec -T -u www-data app php artisan follows:make-accounts [--apply] </dev/null
 */
class FollowsMakeAccounts extends Command
{
    protected $signature = 'follows:make-accounts {--apply : make the accounts; without it, count only}';
    protected $description = 'Give every follower from before accounts their Databook account (no email is sent)';
    /** Resend refuses a burst: each new Databook Updates row is pushed to it. */
    public const GAP_MS = 300;

    public function handle(People $people, Subscriptions $subs): int
    {
        if (!config('identity.enabled')) {
            $this->error('Identity is off (IDENTITY_ENABLED): no accounts can be made.');
            return self::FAILURE;
        }
        [$status, $body] = DatabookAPI::adminReq('/restricted/follows/without-account', 'get', null, 30);
        if ($status !== 200 || !is_array($body['emails'] ?? null)) {
            $this->error("The api did not list the followers without an account ($status); nothing was made.");
            return self::FAILURE;
        }
        $emails = array_values(array_filter($body['emails'], 'is_string'));
        if (!$this->option('apply')) {
            $this->line(count($emails) . ' follower address(es) without an account; nothing made (dry run).');
            return self::SUCCESS;
        }
        $made = $found = $skipped = $unattached = 0;
        foreach ($emails as $i => $email) {
            if ($i > 0)
                usleep(self::GAP_MS * 1000);
            try {
                $r = $people->forFollowAddress($email);
            } catch (\Throwable $e) {
                report(new \RuntimeException('follows:make-accounts: an account failed (' . get_class($e) . ')'));
                $r = null;
            }
            if ($r === null) {
                $skipped++;                         // not an address, disabled, or held by two people
                continue;
            }
            [$person, $new] = $r;
            $new ? $made++ : $found++;
            if (MyFollows::attach((int) $person->id, $email) === null)
                $unattached++;
            $subs->onFollowAccount($person);
        }
        $this->line(sprintf('follows:make-accounts: %d made, %d already had one, %d skipped, of %d; %d could not be attached.',
            $made, $found, $skipped, count($emails), $unattached));
        return $unattached ? self::FAILURE : self::SUCCESS;
    }
}
