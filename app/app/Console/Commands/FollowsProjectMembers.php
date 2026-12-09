<?php

namespace App\Console\Commands;

use App\Custom\DatabookAPI;
use App\Custom\ProjectPosts;
use App\Identity\People;
use App\Identity\ProjectFollows;
use App\Identity\Subscriptions;
use Illuminate\Console\Command;
use Illuminate\Support\Facades\DB;

/**
 * Brings the membership follows in line with membership (owner, 2026-12-04: "always in your feed while you're a
 * member"; App\Identity\ProjectFollows). Two sides:
 *
 *   FOLLOW: every MEMBERSHIP, a (person, project) pair where the person's live grants (People::live: not revoked,
 *     not expired) make them a Member as App\Identity\Access reads them (projectsAt(1): member, manager or
 *     project-admin, legacy rows as Access reads them), the person's account not disabled, gets its follow.
 *     A site admin's reach over every project is not membership. A project whose live site is not public (or
 *     has none) is never followed: its memberships are listed and skipped. The api then leaves alone a person who
 *     already follows the project themselves, and refuses over their own stop (a stopped follow of it, Stop all).
 *   END: every live membership follow (the api's /restricted/follows/member-follows) whose person no longer holds
 *     a live grant on its project, or whose account is disabled, is ended (/restricted/follows/project-leave).
 *     Grants::revoke ends one at once; this catches what no revocation did: an expired grant, a disabled
 *     account, a revocation whose call failed. Project grants do not expire (Grants refuses an expiry on any
 *     role but pro) and nothing in the app disables an account, so both only happen by hand: no schedule.
 *
 * Without --apply it writes nothing (it reads accounts and the api's follow store) and prints every count the
 * --apply would act on. With --apply it fails when any call failed, or when there was work and the api answered
 * none. Re-runnable. Counts only, never an address.
 *
 *   docker compose exec -T -u www-data app php artisan follows:project-members [--apply] </dev/null
 */
class FollowsProjectMembers extends Command
{
    protected $signature = 'follows:project-members {--apply : make and end the follows; without it, count only}';
    protected $description = 'Give every project Member their follow of the project, and end the follows of people who are no longer Members';

    public function handle(ProjectFollows $follows): int
    {
        $db = DB::connection('accounts');
        $grants = People::live($db->table('grants')->join('person', 'person.id', '=', 'grants.person_id'), 'grants')
            ->get(['grants.person_id', 'grants.role', 'grants.scope', 'person.disabled_at', 'person.email']);
        $members = $disabled = $emails = [];
        foreach ($grants->groupBy('person_id') as $pid => $rows) {
            $projects = \App\Identity\Access::of($rows->map(fn ($g) => ['role' => $g->role, 'scope' => $g->scope])->all())->projectsAt(1);
            foreach ($projects as $project) {
                if ($rows->first()->disabled_at !== null)
                    $disabled[$project][] = (int) $pid;
                else
                    $members[$project][] = (int) $pid;
            }
            $emails[(int) $pid] = Subscriptions::clean($rows->first()->email);
        }
        ksort($members);
        $nMembers = array_sum(array_map('count', $members));
        $nDisabled = array_sum(array_map('count', $disabled));

        $all = array_unique(array_merge(array_keys($members), array_keys($disabled)));
        [$st, $store] = DatabookAPI::adminReq('/restricted/follows/member-follows?' . http_build_query(['projects' => implode(',', $all)]), 'get', null, 20);
        if ($st !== 200 || !is_array($store['follows'] ?? null) || !is_array($store['followable'] ?? null)) {
            $this->error("The follow store could not be read (HTTP $st): nothing counted, nothing written.");
            return self::FAILURE;
        }
        $live = [];
        foreach ($store['follows'] as $f)
            $live[$f['project']][(int) $f['person_id']] = true;

        // FOLLOW side.
        $private = array_values(array_filter(array_keys($members), fn ($p) => empty($store['followable'][$p])));
        $have = $subStopped = $noAddress = 0;
        $todo = [];
        foreach ($members as $project => $ids) {
            if (in_array($project, $private, true))
                continue;
            foreach ($ids as $pid) {
                if (isset($live[$project][$pid]))
                    $have++;
                elseif ($emails[$pid] === null)
                    $noAddress++;
                elseif (ProjectFollows::subscriptionStopped($emails[$pid], $project))
                    $subStopped++;
                else
                    $todo[] = [$project, $pid];
            }
        }
        $nPrivate = array_sum(array_map(fn ($p) => count($members[$p]), $private));

        // END side.
        $end = [];
        $endRevoked = $endDisabled = 0;
        foreach ($live as $project => $pids)
            foreach (array_keys($pids) as $pid) {
                if (in_array($pid, $members[$project] ?? [], true))
                    continue;
                $end[] = [$project, $pid];
                in_array($pid, $disabled[$project] ?? [], true) ? $endDisabled++ : $endRevoked++;
            }

        $this->line('Project membership follows' . ($this->option('apply') ? '' : ': DRY RUN, nothing is written') . '.');
        $this->line(sprintf('Memberships: %d (person × project: a live member, manager or project-admin grant, not revoked, not expired) in %d project(s).',
            $nMembers, count($members)));
        $this->line(sprintf('  Not counted: %d membership(s) of disabled accounts; a site admin\'s reach over every project (not membership).', $nDisabled));
        foreach ($members as $project => $ids)
            $this->line(sprintf('  %-28s %4d member(s) · %s · followers now: %s', $project, count($ids),
                in_array($project, $private, true) ? 'PRIVATE or no live site: skipped' : 'followable', self::shown($project)));
        $this->line(sprintf('To follow: %d membership(s) in followable projects.', $nMembers - $nPrivate));
        $this->line(sprintf('  already have their membership follow: %d', $have));
        $this->line(sprintf('  stopped their subscription to the project (kept stopped): %d', $subStopped));
        $this->line(sprintf('  no email address on the account: %d', $noAddress));
        $this->line(sprintf('  to ask the api: %d (each is followed unless it already follows the project itself, or stopped a follow of it, or used Stop all)', count($todo)));
        $this->line(sprintf('Skipped, private or no live site: %d membership(s) in %d project(s)%s', $nPrivate, count($private),
            $private ? ': ' . implode(', ', $private) : '.'));
        $this->line(sprintf('To end: %d membership follow(s) whose person is no longer a Member of the project.', count($end)));
        $this->line(sprintf('  no live grant on it (revoked or expired): %d', $endRevoked));
        $this->line(sprintf('  disabled account: %d', $endDisabled));
        if (!$this->option('apply')) {
            $this->line('Dry run: nothing written. Run with --apply to make and end these.');
            return self::SUCCESS;
        }

        $out = ['made' => 0, 'had' => 0, 'kept_stop' => 0, 'private' => 0, 'no_address' => 0, 'failed' => 0];
        foreach ($todo as [$project, $pid])
            $out[$follows->follow($pid, $project)]++;
        $ended = ['stopped' => 0, 'none' => 0, 'failed' => 0];
        foreach ($end as [$project, $pid])
            $ended[$follows->leave($pid, $project)]++;
        $this->line(sprintf('Followed: %d made, %d already followed, %d kept stopped by their own stop, %d private, %d with no address, %d failed.',
            $out['made'], $out['had'], $out['kept_stop'], $out['private'], $out['no_address'], $out['failed']));
        $this->line(sprintf('Ended: %d stopped, %d already gone, %d failed.', $ended['stopped'], $ended['none'], $ended['failed']));
        foreach (array_keys($members) as $project)
            $this->line(sprintf('  %-28s followers after: %s', $project, self::shown($project)));
        $work = count($todo) + count($end);
        $answered = $work - $out['failed'] - $out['no_address'] - $ended['failed'];
        if ($work > 0 && $answered === 0) {
            $this->error("There were $work follow(s) to make or end and the api answered none: nothing changed.");
            return self::FAILURE;
        }
        return $out['failed'] || $ended['failed'] ? self::FAILURE : self::SUCCESS;
    }

    private static function shown(string $project): string
    {
        $f = ProjectPosts::followers($project);
        return $f === null ? 'unreadable' : "{$f['following']} ({$f['by_email']} by email)";
    }
}
