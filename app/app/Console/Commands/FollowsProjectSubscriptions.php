<?php

namespace App\Console\Commands;

use App\Custom\ProjectPosts;
use App\Identity\Subscriptions;
use Illuminate\Console\Command;
use Illuminate\Support\Facades\DB;

/**
 * Phase 4 (docs/TASKS-PLAN.md §4; owner, 2026-12-03): every LIVE project subscription gets its
 * `project` follow, so a post published after the deploy reaches the people who signed up before it.
 * Run once after the deploy, before the next daily follow run (13:20 UTC); re-runnable, since a grant
 * leaves an active follow as it is. It also repairs a sync that failed (Subscriptions::syncFollows).
 * Ended rows are left alone: their people have no follow to stop. Counts only, never an address.
 *
 *   docker compose exec -T -u www-data app php artisan follows:project-subscriptions [--dry-run] </dev/null
 */
class FollowsProjectSubscriptions extends Command
{
    protected $signature = 'follows:project-subscriptions {--dry-run : count, change nothing}';
    protected $description = 'Give every live project subscription its project follow (Phase 4)';

    public function handle(Subscriptions $subs): int
    {
        $db = DB::connection('accounts');
        if (!$db->getSchemaBuilder()->hasTable('email_subscription')) {
            $this->error('email_subscription does not exist: run the accounts migrations first.');
            return self::FAILURE;
        }
        $rows = $db->table('email_subscription')->where('list', 'like', 'project:%')
            ->whereNotNull('subscribed_at')->whereNull('unsubscribed_at')->orderBy('id')->get(['id', 'list']);
        $byProject = $rows->groupBy(fn ($r) => (string) Subscriptions::projectOf((string) $r->list));
        $this->line($rows->count() . ' live project subscription(s) in ' . $byProject->count() . ' project(s).');
        foreach ($byProject as $project => $list)
            $this->line(sprintf('  %-28s %4d subscribed · followers before: %s', $project, $list->count(), self::shown($project)));
        if ($this->option('dry-run'))
            return self::SUCCESS;
        $out = $subs->syncFollows($rows->pluck('id')->all());
        $this->line("{$out['granted']} follow(s) made, {$out['failed']} failed (a private project's rows are skipped).");
        foreach ($byProject->keys() as $project)
            $this->line(sprintf('  %-28s followers after: %s', $project, self::shown($project)));
        return $out['failed'] ? self::FAILURE : self::SUCCESS;
    }

    private static function shown(string $project): string
    {
        $f = ProjectPosts::followers($project);
        return $f === null ? 'unreadable' : "{$f['following']} ({$f['by_email']} by email)";
    }
}
