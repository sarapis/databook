<?php

namespace App\Identity;

use App\Custom\WorkspaceProjects;
use RuntimeException;

/**
 * What a grant may be scoped to (docs/ACCESS-MODEL-PLAN.md §5), checked BEFORE a grant is
 * written, so a typo can never write a grant that silently covers nothing:
 *
 *   (none)             the site levels: admin, moderator, ai, and pro (parked)
 *   project:<slug>     the project ladder: member, manager, project-admin, ALWAYS one project
 *
 * Queue scopes are retired (D11: a project's Managers decide every queue it owns), and the
 * legacy roles are never written again (Grants refuses them).
 */
class GrantScopes
{
    /** The roles that always name one project (the accounts DB refuses them otherwise too). */
    public const PROJECT_ROLES = ['member', 'manager', 'project-admin'];
    public const PROJECT_ONLY = self::PROJECT_ROLES;
    /** No role names a queue any more. */
    public const QUEUE_ROLES = [];

    /** For the grant form: [projects => [scope => label], queues => []]. */
    public function options(): array
    {
        $projects = [];
        foreach (WorkspaceProjects::labels() as $slug => $label)
            $projects[WorkspaceProjects::SCOPE_PREFIX . $slug] = $label;
        return ['projects' => $projects, 'queues' => []];
    }

    /** How a grant's scope reads to a person: "Project: Digital Services", or a legacy queue name. */
    public static function describe(?string $scope): string
    {
        if ($scope === null || $scope === '')
            return '';
        $project = WorkspaceProjects::scopeProject($scope);
        if ($project !== null)
            return 'Project: ' . (WorkspaceProjects::labels()[$project] ?? $project);
        return $scope;
    }

    /** Throws (with the reason an admin is shown) unless `$role` may carry `$scope`. */
    public function check(string $role, ?string $scope): void
    {
        if (in_array($role, self::PROJECT_ROLES, true)) {
            if ($scope === null || $scope === '')
                throw new RuntimeException("a $role grant must name the project it covers");
            $project = WorkspaceProjects::scopeProject($scope);
            if (!str_starts_with($scope, WorkspaceProjects::SCOPE_PREFIX))
                throw new RuntimeException("a $role grant names a project, never one queue");
            if ($project === null || !WorkspaceProjects::isProject($project))
                throw new RuntimeException("there is no project called " . substr($scope, strlen(WorkspaceProjects::SCOPE_PREFIX))
                    . '; expected one of ' . implode(', ', array_keys(WorkspaceProjects::labels())));
            return;
        }
        if ($scope !== null && $scope !== '')
            throw new RuntimeException("a $role grant covers the whole site and names no project or queue");
    }
}
