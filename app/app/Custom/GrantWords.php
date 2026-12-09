<?php

namespace App\Custom;

/**
 * A person's standing in words, never the grant strings (design review 2026-12-03, m4): the account
 * menu showed "manager" and "pro", and Account "pro · manager (Project: Improve Databook AI)".
 * What a grant MEANS stays App\Identity\Access's; this only names it for the person themself.
 * `pro` opens nothing yet (AccessAdmin: parked, docs/PRODUCT-TIERS-PLAN.md) and `ai` is the Chat
 * icon in the bar, so neither is shown as a badge.
 */
final class GrantWords
{
    /** The menu's badges, from Access::labels() (site levels, then the highest project level). */
    public const BADGES = ['admin' => 'Databook admin', 'moderator' => 'Moderator',
        'project-admin' => 'Project admin', 'manager' => 'Project manager', 'member' => 'Project member',
        // Legacy roles, read until identity:migrate-roles rewrites them (none on prod since 11-23).
        'volunteer' => 'Volunteer', 'reviewer' => 'Reviewer', 'trusted' => 'Trusted volunteer', 'vendor-review' => 'Vendor HQ reviewer'];

    /** What each site-wide grant lets the person do, for the Account page. */
    public const SITE = ['admin' => 'Databook admin: every project, at every level',
        'moderator' => 'Moderator: content on every project',
        'ai' => 'Ask Databook: the Chat'];

    public const PROJECT = ['project-admin' => 'Project admin of', 'manager' => 'Manager of', 'member' => 'Member of'];

    /** @param list<string> $labels */
    public static function badges(array $labels): array
    {
        $out = [];
        foreach ($labels as $l)
            if (isset(self::BADGES[$l]))
                $out[] = self::BADGES[$l];
        return array_values(array_unique($out));
    }

    /**
     * One line per grant: "Manager of Improve Databook AI", "Databook admin: every project, at every level".
     * A legacy queue grant keeps its queue's name. Pro is left out (it opens nothing).
     *
     * @param list<array{role:string, scope:?string}> $grants
     */
    public static function lines(array $grants): array
    {
        $out = [];
        foreach ($grants as $g) {
            $role = (string) ($g['role'] ?? '');
            $scope = $g['scope'] ?? null;
            if ($role === 'pro' || $role === '')
                continue;
            if (!$scope) {
                $out[] = self::SITE[$role] ?? (self::BADGES[$role] ?? ucfirst($role));
                continue;
            }
            $project = WorkspaceProjects::scopeProject($scope);
            if ($project !== null) {
                // A legacy role on a project reads the same way ("Reviewer of Digital Services").
                $out[] = (self::PROJECT[$role] ?? ((self::BADGES[$role] ?? ucfirst($role)) . ' of')) . ' '
                    . (WorkspaceProjects::labels()[$project] ?? $project);
                continue;
            }
            $out[] = (self::BADGES[$role] ?? ucfirst($role)) . ': the ' . $scope . ' queue';
        }
        return array_values(array_unique($out));
    }
}
