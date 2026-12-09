<?php

namespace App\Custom;

use RuntimeException;

/**
 * The Workspace's PROJECTS (owner, 2026-10-08): the menu's grouping of tasks AND a
 * permission scope. A grant may name `project:<slug>` as its scope: reviewer, trusted,
 * or volunteer (= ACCESS to the project's tasks closed to ordinary volunteers).
 *
 * ⚠ ONE owner: resources/data/workspace_projects.json, a byte-identical copy of
 * api/seed/workspace_projects.json (the app image cannot read api/), which the api
 * enforces grants from (modules/workspaceprojects.py). test_workspace_projects.py
 * fails if the two copies differ. Edit both, together.
 */
class WorkspaceProjects
{
    public const SCOPE_PREFIX = 'project:';

    private static ?array $data = null;

    private static function data(): array
    {
        if (self::$data === null) {
            $raw = json_decode((string) file_get_contents(resource_path('data/workspace_projects.json')), true);
            if (!is_array($raw) || !is_array($raw['projects'] ?? null))
                throw new RuntimeException('resources/data/workspace_projects.json is not readable');
            $units = [];
            foreach ($raw['projects'] as $p)
                foreach ($p['tasks'] as $t) {
                    $named = $t['governs'] ?? [];
                    if (str_starts_with($t['key'], 'queue:'))
                        array_unshift($named, substr($t['key'], 6));
                    foreach ($named as $u)
                        $units[$u] = $p['slug'];
                }
            self::$data = ['raw' => $raw, 'units' => $units];
        }
        return self::$data;
    }

    /**
     * slug => [label, icon, intro, tasks]: the shape WorkspaceNav groups the menu by.
     * A task is ['key' => menu link key, 'status' => active|done, 'label' => optional].
     */
    public static function definitions(): array
    {
        $out = [];
        foreach (self::data()['raw']['projects'] as $p)
            $out[$p['slug']] = [$p['label'], $p['icon'], $p['intro'],
                array_map(fn ($t) => array_intersect_key($t, array_flip(['key', 'status', 'label'])), $p['tasks'])];
        return $out;
    }

    /**
     * slug => ['purpose' => one sentence, 'first_task' => a task key]: what /my offers
     * someone who has not started yet (owner, 2026-10-08).
     */
    public static function starts(): array
    {
        $out = [];
        foreach (self::data()['raw']['projects'] as $p)
            $out[$p['slug']] = ['purpose' => (string) ($p['purpose'] ?? $p['intro']),
                                'first_task' => $p['first_task'] ?? null];
        return $out;
    }

    /**
     * The menu TASK a queue's work is listed under: a task that names the queue in its
     * `governs` (the Open-source and AI-coding assessments task folds three queues;
     * docs/OPPORTUNITIES-PLAN.md §4.4), else the queue's own `queue:<name>` task. The
     * api's workspaceprojects.task_of is the same rule (test_opportunities_workspace.py).
     */
    public static function taskOf(string $queue): string
    {
        foreach (self::data()['raw']['projects'] as $p)
            foreach ($p['tasks'] as $t)
                if (!str_starts_with($t['key'], 'queue:') && in_array($queue, $t['governs'] ?? [], true))
                    return $t['key'];
        return 'queue:' . $queue;
    }

    /**
     * Whether a task FOLDS the moderation queues it governs (`folds_moderation`, Ask Databook
     * feedback): they are listed under it, never under the project's Moderation
     * (docs/WORKSPACE-REGROUP-PLAN.md §2).
     */
    public static function foldsModeration(string $task): bool
    {
        foreach (self::data()['raw']['projects'] as $p)
            foreach ($p['tasks'] as $t)
                if ($t['key'] === $task)
                    return (bool) ($t['folds_moderation'] ?? false);
        return false;
    }

    /** Where a data queue no project names lands, in the menu and for permissions. */
    public static function unassigned(): string
    {
        return self::data()['raw']['unassigned'];
    }

    /** slug => label. */
    public static function labels(): array
    {
        return array_map(fn ($d) => $d[0], self::definitions());
    }

    public static function isProject(string $slug): bool
    {
        return isset(self::definitions()[$slug]);
    }

    /**
     * Whether this person is a MANAGER of a project (docs/ACCESS-MODEL-PLAN.md §4.2; App\Identity\Access
     * decides): it reviews task work, decides the project's queues, edits the SITE and moderates it. Only decides what to OFFER (tabs, links); the api checks it again on
     * every read and save (projectsites.project_access), and both answer the same cases:
     * resources/data/project_access_cases.json (ProjectAccessTest).
     */
    public static function manager(?array $me, string $project): bool
    {
        return \App\Identity\Access::of($me['grants'] ?? null)->manager($project);
    }

    /**
     * Whether this person is a PROJECT ADMIN of a project (App\Identity\Access): a Manager
     * who also runs the project's people and settings (ProjectMembers). The api's twin is
     * projectsites.project_access()["project_admin"]; the truth table holds both.
     */
    public static function projectAdmin(?array $me, string $project): bool
    {
        return \App\Identity\Access::of($me['grants'] ?? null)->projectAdmin($project);
    }

    /**
     * Whether this person is a MEMBER of a project (App\Identity\Access): a member, manager or
     * project admin of it, or a Databook admin. The menu shows a member the project's View site and
     * Your work, and no one else; it decides what to OFFER, never a gate (the pages and the
     * api keep their own).
     */
    public static function member(?array $me, string $project): bool
    {
        return \App\Identity\Access::of($me['grants'] ?? null)->member($project);
    }

    /** The project a grant's scope names, or null (a scope-less or single-queue grant). */
    public static function scopeProject(?string $scope): ?string
    {
        if (is_string($scope) && str_starts_with($scope, self::SCOPE_PREFIX))
            return substr($scope, strlen(self::SCOPE_PREFIX)) ?: null;
        return null;
    }

    /** The project a unit (a queue, `queue#target`, `vendor-hq`, `opinions`) is in. */
    public static function projectOf(string $unit): string
    {
        $units = self::data()['units'];
        if (isset($units[$unit]))
            return $units[$unit];
        $queue = explode('#', $unit, 2)[0];
        $target = explode('#', $unit, 2)[1] ?? '';
        // A `by_project` queue (site-comments) has one unit per project, `queue#<slug>`.
        if ($target !== '' && in_array($queue, self::data()['raw']['by_project'] ?? [], true) && self::isProject($target))
            return $target;
        if (str_contains($unit, '#') && isset($units[$queue]))
            return $units[$queue];
        return self::unassigned();
    }

    /** Every project that may hold an item of `$queue` (the api's projects_touching). */
    public static function projectsTouching(string $queue): array
    {
        $d = self::data();
        if (in_array($queue, $d['raw']['item_scoped'] ?? [], true))
            return array_keys(self::definitions());
        $out = [];
        foreach ($d['units'] as $u => $p)
            if (explode('#', $u, 2)[0] === $queue)
                $out[] = $p;
        return $out ? array_values(array_unique($out)) : [self::projectOf($queue)];
    }


    /**
     * Does this person review `$unit`: a Manager of the unit's project (admin included), or,
     * for content (`opinions`), a site Moderator too (D1; the api decides the same in
     * annotations._opinion_moderator). `$queue` is unused, kept for callers.
     */
    public static function reviews(array $grants, string $unit, ?string $queue = null): bool
    {
        $a = \App\Identity\Access::of($grants);
        if ($unit === 'opinions')       // content (D1): annotations._opinion_moderator's rule
            return $a->moderator() || $a->manager(self::projectOf($unit));
        return $a->decides($queue ?? $unit, self::projectOf($unit));
    }
}
