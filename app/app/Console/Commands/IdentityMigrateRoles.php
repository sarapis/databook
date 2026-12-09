<?php

namespace App\Console\Commands;

use App\Identity\Access;
use App\Identity\Grants;
use App\Identity\People;
use Illuminate\Console\Command;
use Illuminate\Support\Facades\DB;
use Throwable;

/**
 * Rewrite every live LEGACY grant into the access model (docs/ACCESS-MODEL-PLAN.md §6, Phase 4).
 * A DRY RUN by default: it prints one line per person (id and display name, never an email)
 * with what they hold, what they will hold, and what needs the owner's choice, and writes
 * nothing. With --apply it writes, person by person:
 *
 *   1. every row of their TARGET (Access::of(their grants): site levels + highest level per
 *      project, plus each --map row) that they do not hold yet, through Grants (the one writer);
 *   2. then revokes each legacy row (note "migrated to …"), never deletes it.
 *
 * A person holding a scope-less or single-queue `reviewer` row is the owner's call (D14): they
 * are SKIPPED, whole, unless a --map names them. `--map=7:moderator,manager@ops` gives person 7
 * those grants (scope `project:<slug>` for a project level) and lets their legacy rows go.
 * Pro rows are left as they are (D4). Run it again: a migrated person has nothing left to do.
 *
 *   docker compose run --rm --no-deps -u www-data app php artisan identity:migrate-roles
 *   docker compose run --rm --no-deps -u www-data app php artisan identity:migrate-roles --map=7:moderator --apply
 */
class IdentityMigrateRoles extends Command
{
    protected $signature = 'identity:migrate-roles {--apply : write; without it nothing is written}
        {--map=* : PERSON_ID:role[@project],... for a person whose reviewer grant needs the owner\'s choice}';
    protected $description = 'Rewrite legacy grants (volunteer, reviewer, trusted, vendor-review) into the access model';

    public function handle(Grants $grants): int
    {
        try {
            $maps = self::parseMaps((array) $this->option('map'));
        } catch (\InvalidArgumentException $e) {
            $this->error($e->getMessage());
            return self::FAILURE;
        }
        $db = DB::connection('accounts');
        $rows = People::live($db->table('grants'))->orderBy('person_id')->orderBy('id')
            ->get(['id', 'person_id', 'role', 'scope']);
        $byPerson = $rows->groupBy('person_id');
        $names = $db->table('person')->whereIn('id', $byPerson->keys()->all())->pluck('display_name', 'id');
        $apply = (bool) $this->option('apply');
        $this->line($apply ? 'APPLYING.' : 'DRY RUN: nothing is written (add --apply).');

        $todo = $skipped = $done = $failed = 0;
        foreach ($byPerson as $pid => $held) {
            $legacy = $held->filter(fn ($g) => in_array($g->role, Access::LEGACY_ROLES, true));
            // A project admin had /ask through the legacy rule; until this run it is IMPLIED
            // (Access::of), afterwards it is an explicit `ai` row like everyone else's.
            $impliedAi = $held->contains(fn ($g) => $g->role === 'project-admin')
                && !$held->contains(fn ($g) => $g->role === 'ai' || $g->role === 'admin');
            if ($legacy->isEmpty() && !$impliedAi)
                continue;
            $todo++;
            $who = "person:$pid (" . ($names[$pid] ?? '?') . ')';
            $plan = self::plan($held->map(fn ($g) => ['role' => $g->role, 'scope' => $g->scope])->all(), $maps[$pid] ?? null);
            $now = implode(', ', $held->map(fn ($g) => $g->role . ($g->scope ? "@$g->scope" : ''))->all());
            if ($plan === null) {
                $skipped++;
                $this->warn("$who holds [$now]: NEEDS YOUR CHOICE (a scope-less or single-queue reviewer); "
                    . "pass --map=$pid:<role[@project]>,… to migrate them. Skipped.");
                continue;
            }
            $add = array_values(array_filter($plan, fn ($t) => !$held->contains(
                fn ($g) => $g->role === $t[0] && ($g->scope ?: null) === $t[1])));
            $this->line("$who holds [$now] → adds [" . implode(', ', array_map(fn ($t) => $t[0] . ($t[1] ? "@$t[1]" : ''), $add))
                . '], revokes [' . implode(', ', $legacy->map(fn ($g) => $g->role . ($g->scope ? "@$g->scope" : ''))->all()) . ']');
            if (!$apply)
                continue;
            try {
                foreach ($add as [$role, $scope])
                    $grants->grant((int) $pid, $role, $scope, null, 'identity:migrate-roles');
                foreach ($legacy as $g) {
                    $grants->revoke((int) $g->id, null);
                    $db->table('grants')->where('id', $g->id)->update(['note' => DB::raw(
                        "coalesce(note || ' · ', '') || 'migrated to the access model (docs/ACCESS-MODEL-PLAN.md)'")]);
                }
                $done++;
            } catch (Throwable $e) {
                // Grants added stay (they only widen to what the legacy rows already meant); the
                // legacy rows stay live, so the next run finishes this person.
                $failed++;
                $this->error("$who: " . $e->getMessage());
            }
        }
        $this->line("$todo people hold legacy grants or an implied ai: " . ($apply ? "$done migrated, " : '')
            . "$skipped need your choice" . ($failed ? ", $failed failed" : '') . '.');
        return $failed ? self::FAILURE : self::SUCCESS;
    }

    /**
     * What a person should hold after the migration, as [role, scope] pairs, or null when a
     * legacy reviewer grant needs the owner's choice and no map was given. Pure (tested).
     *
     * @param list<array{role:string,scope:?string}> $grants their live grants
     * @param list<array{0:string,1:?string}>|null $map the owner's choice for them, if any
     */
    public static function plan(array $grants, ?array $map): ?array
    {
        $a = Access::of($grants);
        if ($a->legacyQueues !== [] && $map === null)
            return null;
        $out = [];
        foreach (Access::SITE_ROLES as $r)
            if (in_array($r, $a->site, true) && !($map !== null && $r === 'moderator' && self::onlyFromReviewer($grants)))
                $out[] = [$r, null];
        $names = array_flip(Access::RANK);
        foreach ($a->levels as $project => $rank)
            $out[] = [$names[$rank], 'project:' . $project];
        foreach ($map ?? [] as $pair)
            if (!in_array($pair, $out, true))
                $out[] = $pair;
        return $out;
    }

    /** True when the person's moderator level comes only from a scope-less reviewer row: with a
     *  map, the owner's choice replaces it (they may choose moderator explicitly). */
    private static function onlyFromReviewer(array $grants): bool
    {
        foreach ($grants as $g)
            if (($g['role'] ?? null) === 'moderator')
                return false;
        return true;
    }

    /** --map=7:moderator,manager@ops → [7 => [['moderator', null], ['manager', 'project:ops']]] */
    public static function parseMaps(array $opts): array
    {
        $out = [];
        foreach ($opts as $opt) {
            if (!preg_match('/^(\d+):([a-z@,\-]+)$/', (string) $opt, $m))
                throw new \InvalidArgumentException("--map=$opt: expected PERSON_ID:role[@project],…");
            foreach (explode(',', $m[2]) as $item) {
                [$role, $project] = array_pad(explode('@', $item, 2), 2, null);
                $allowed = $project === null ? Access::SITE_ROLES : Access::PROJECT_ROLES;
                if (!in_array($role, $allowed, true))
                    throw new \InvalidArgumentException("--map=$opt: $item is not a site level or role@project");
                $out[(int) $m[1]][] = [$role, $project === null ? null : 'project:' . $project];
            }
        }
        return $out;
    }
}
