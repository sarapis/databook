<?php

namespace App\Identity;

use App\Custom\WorkspaceProjects;

/**
 * THE app's owner of what a person's grants mean (docs/ACCESS-MODEL-PLAN.md, owner
 * 2026-11-23); the api's twin is api/modules/access.py and both answer
 * project_access_cases.json (ProjectAccessTest, test_project_access.py).
 *
 *   site levels (no scope):        admin · moderator · ai        (+ pro, parked: D4)
 *   project ladder (project:<slug>): member (1) < manager (2) < project-admin (3)
 *
 * A Subscriber is an email_subscription row (Subscriptions), never a grant.
 *
 * LEGACY ROWS read as what `identity:migrate-roles` writes, so nobody's access changes on
 * migration day: volunteer → ai (+ member@p when scoped); reviewer@p → ai + manager@p; a scope-less
 * reviewer → ai + moderator + decides every queue, and one for a queue → ai + decides that queue
 * (no project level: what it opened before; the owner chooses their successor, D14);
 * trusted@p → ai + manager@p (D8); vendor-review → manager of the project governing Vendor HQ;
 * project-admin → ai too (it had /ask).
 */
final class Access
{
    public const SITE_ROLES = ['admin', 'moderator', 'ai'];
    public const PROJECT_ROLES = ['member', 'manager', 'project-admin'];
    public const LEGACY_ROLES = ['volunteer', 'reviewer', 'trusted', 'vendor-review'];
    public const RANK = ['member' => 1, 'manager' => 2, 'project-admin' => 3];

    /**
     * @param array<string,int> $levels slug => rank
     * @param list<string> $legacyQueues LEGACY ONLY: queues a reviewer grant decides outside the ladder ('*' = all)
     */
    private function __construct(public readonly array $site, public readonly array $levels,
                                 public readonly bool $pro, public readonly array $legacyQueues = [])
    {
    }

    /** @param list<array{role:string,scope:?string}>|null $grants live grants (People::live) */
    public static function of(?array $grants): self
    {
        $site = [];
        $levels = [];
        $pro = false;
        $queues = [];
        $lift = function (?string $project, int $rank) use (&$levels) {
            if ($project !== null && $project !== '')
                $levels[$project] = max($levels[$project] ?? 0, $rank);
        };
        foreach ($grants ?? [] as $g) {
            $role = $g['role'] ?? null;
            $scope = ($g['scope'] ?? null) ?: null;
            $project = WorkspaceProjects::scopeProject($scope);
            if (in_array($role, self::SITE_ROLES, true)) {
                if ($scope === null)
                    $site[$role] = true;
            } elseif (in_array($role, self::PROJECT_ROLES, true)) {
                if ($role === 'project-admin')
                    $site['ai'] = true;
                $lift($project, self::RANK[$role]);
            } elseif ($role === 'pro') {
                $pro = true;
            } elseif ($role === 'volunteer') {
                $site['ai'] = true;
                $lift($project, 1);
            } elseif ($role === 'reviewer' || $role === 'trusted') {
                $site['ai'] = true;
                if ($scope === null) {
                    if ($role === 'reviewer') {
                        $site['moderator'] = true;
                        $queues['*'] = true;
                    }
                } elseif ($project !== null) {
                    $lift($project, 2);
                } elseif ($role === 'reviewer') {
                    $queues[$scope] = true;
                }
            } elseif ($role === 'vendor-review') {
                $lift(WorkspaceProjects::projectOf('vendor-hq'), 2);
            }
        }
        ksort($levels);
        return new self(array_keys($site), $levels, $pro, array_keys($queues));
    }

    public function admin(): bool
    {
        return in_array('admin', $this->site, true);
    }

    public function moderator(): bool
    {
        return $this->admin() || in_array('moderator', $this->site, true);
    }

    public function ai(): bool
    {
        return $this->admin() || in_array('ai', $this->site, true);
    }

    public function pro(): bool
    {
        return $this->admin() || $this->pro;
    }

    public function level(?string $project): int
    {
        if ($this->admin())
            return 3;
        return $this->levels[(string) $project] ?? 0;
    }

    public function member(?string $project): bool
    {
        return $this->level($project) >= 1;
    }

    public function manager(?string $project): bool
    {
        return $this->level($project) >= 2;
    }

    public function projectAdmin(?string $project): bool
    {
        return $this->level($project) >= 3;
    }

    /**
     * Decide a queue / review task work (D11): the owning project's Managers, or a legacy
     * reviewer grant naming the queue (or every queue). The api's twin is access.decides.
     */
    public function decides(string $queue, ?string $project = null): bool
    {
        if ($this->admin() || in_array('*', $this->legacyQueues, true) || in_array($queue, $this->legacyQueues, true))
            return true;
        return $this->manager($project ?? WorkspaceProjects::projectOf($queue));
    }

    /** Projects held at `$rank` or more BY GRANT (an admin's everywhere is not listed). */
    public function projectsAt(int $rank): array
    {
        return array_keys(array_filter($this->levels, fn ($r) => $r >= $rank));
    }

    public function managesAny(): bool
    {
        return $this->admin() || $this->projectsAt(2) !== [];
    }

    public function memberAny(): bool
    {
        return $this->admin() || $this->projectsAt(1) !== [];
    }

    /**
     * What `me['roles']` holds: the site levels, plus the highest project level held anywhere
     * and the levels below it (so a view can ask "a Manager somewhere?"), plus `vendor-review`
     * for a Manager of the project governing Vendor HQ, plus `pro`. For menus and gates only.
     */
    public function roles(): array
    {
        // An admin holds everything (RequireWorkspaceRole::holds returns at 'admin'): one name.
        if ($this->admin())
            return ['admin'];
        $roles = $this->site;
        $top = $this->levels === [] ? 0 : max($this->levels);
        foreach (self::RANK as $name => $rank)
            if ($top >= $rank)
                $roles[] = $name;
        if ($this->manager(WorkspaceProjects::projectOf('vendor-hq')))
            $roles[] = 'vendor-review';
        if ($this->pro)
            $roles[] = 'pro';
        // A legacy reviewer grant decides queues outside the ladder: it opens /review.
        if ($this->legacyQueues !== [])
            $roles[] = 'reviewer';
        return array_values(array_unique($roles));
    }

    /**
     * What to SHOW as a person's standing (the account menu, the view-as bar): their site levels,
     * then their highest project level, e.g. ['admin'], ['ai', 'manager'], ['member'].
     */
    public function labels(): array
    {
        $out = array_values(array_intersect(self::SITE_ROLES, $this->site));
        $top = $this->levels === [] ? 0 : max($this->levels);
        if ($top > 0 && !$this->admin())
            $out[] = array_search($top, self::RANK, true);
        if ($this->pro && !$this->admin())
            $out[] = 'pro';
        return $out;
    }

    /**
     * The grants a LEGACY (role, scope) becomes (docs/ACCESS-MODEL-PLAN.md §6), as [role, scope]
     * pairs, or null when the owner must choose (a scope-less or single-queue reviewer: D14). A
     * new role maps to itself. For identity:migrate-roles and for an invitation sent before the
     * change; the api's twin is modules/access.successors.
     *
     * @return list<array{0:string,1:?string}>|null
     */
    public static function successors(string $role, ?string $scope): ?array
    {
        $project = WorkspaceProjects::scopeProject($scope);
        if (in_array($role, [...self::SITE_ROLES, ...self::PROJECT_ROLES, 'pro'], true))
            return [[$role, $scope]];
        return match ($role) {
            'volunteer' => $project !== null ? [['ai', null], ['member', $scope]] : [['ai', null]],
            'trusted' => $project !== null ? [['ai', null], ['manager', $scope]] : [['ai', null]],
            'reviewer' => $project !== null ? [['ai', null], ['manager', $scope]] : null,
            'vendor-review' => [['manager', WorkspaceProjects::SCOPE_PREFIX . WorkspaceProjects::projectOf('vendor-hq')]],
            default => [],
        };
    }
}
