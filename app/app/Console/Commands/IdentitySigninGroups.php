<?php

namespace App\Console\Commands;

use App\Identity\AuthentikGroups;
use App\Identity\People;
use App\Identity\SigninStrength;
use Illuminate\Console\Command;
use Illuminate\Support\Facades\DB;
use Throwable;

/**
 * Takes people out of a strong-sign-in group no live grant of theirs needs any more.
 * Written for 2026-11-06 (owner: "only site admins should need a passkey"): reviewers,
 * project admins and trusted volunteers were put in databook-reviewers or
 * databook-strong-signin, and SigninStrength now says only admins need a group. Grants
 * and the /admin/access page keep the groups in step from then on; this is the catch-up.
 * Run it AFTER the 2026_11_06 accounts migration.
 *
 *   docker compose exec -T -u www-data app php artisan identity:signin-groups            # dry run
 *   docker compose exec -T -u www-data app php artisan identity:signin-groups --apply
 *
 * ONLY REMOVES, and only from a group none of the person's live grants needs
 * (SigninStrength::needsGroup), so an admin keeps databook-admins. It never adds, so a
 * mistake here can only leave someone stricter than needed. A dry run reads Authentik
 * and writes nothing. People with no live grant are not looked at.
 */
class IdentitySigninGroups extends Command
{
    protected $signature = 'identity:signin-groups {--apply : remove them (default: list only)}';
    protected $description = 'Take people out of strong-sign-in groups none of their grants needs';

    public function handle(SigninStrength $strength, AuthentikGroups $groups): int
    {
        $apply = (bool) $this->option('apply');
        $groupNames = array_values(array_unique([
            ...array_values((array) config('identity.privileged_groups')),
            'databook-strong-signin',      // the retired per-role switch's group (until 2026-11-23)
            'databook-reviewers',          // reviewers' group until 2026-11-06
        ]));
        $people = People::live(DB::connection('accounts')->table('grants'))
            ->distinct()->orderBy('person_id')->pluck('person_id')->map(fn ($p) => (int) $p)->all();

        $removed = $kept = $failed = 0;
        foreach ($people as $pid) {
            foreach ($groupNames as $group) {
                if ($strength->needsGroup($pid, $group))
                    continue;
                try {
                    if (!$groups->isMember($pid, $group))
                        continue;
                    if ($apply)
                        $groups->set($pid, $group, false);
                    $this->line(($apply ? 'removed' : 'would remove') . " person:$pid from $group");
                    $removed++;
                } catch (Throwable $e) {
                    $this->error("person:$pid, $group: " . $e->getMessage());
                    $failed++;
                }
            }
            if ($strength->personIsStrong($pid)) {
                $this->line("person:$pid still signs in strongly");
                $kept++;
            }
        }
        $this->info(sprintf('%d people checked; %s %d group memberships; %d still strong; %d failed.',
            count($people), $apply ? 'removed' : 'would remove', $removed, $kept, $failed));
        return $failed ? self::FAILURE : self::SUCCESS;
    }
}
