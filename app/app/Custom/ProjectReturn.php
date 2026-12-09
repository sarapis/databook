<?php

namespace App\Custom;

/**
 * The way back to a project site from a page it links out to.
 *
 * A project's top menu can list pages that are not under /sites/{project}/: Civil
 * Service Reform's "Titles explorer", "Compare titles", "Exams" and "Jobs" are
 * /titles, /titles/compare, /jobs-exams and /jobs, shared with every other reader.
 * Opened from the project they had no way back to it ("add breadcrumbs to nav back",
 * reviewer, 2026-10-22). The frame (project-site/_frame) marks those links with
 * ?from={project}; a page opened that way leads its breadcrumbs with the project.
 *
 * ⚠ Only a REAL project slug counts (WorkspaceProjects): the value is a query
 * string anyone can type, so it never names a page, an href or any text of its own.
 * Opened any other way the page is unchanged.
 */
class ProjectReturn
{
    /** [href, name] of the project this request came from, or null. */
    public static function project(): ?array
    {
        $slug = request()->query('from');
        if (!is_string($slug) || !WorkspaceProjects::isProject($slug)) {
            return null;
        }
        return [route('project-site', ['project' => $slug]), WorkspaceProjects::labels()[$slug]];
    }

    /** The slug of the project this request came from (?from=), or null. */
    public static function slug(): ?string
    {
        return self::project() ? request()->query('from') : null;
    }

    /**
     * ['from' => slug] when this request came from a project, else []. A page's own
     * forms and links (filters, sort, paging, Clear) merge it in, so the way back
     * survives the reader's first click there.
     */
    public static function query(): array
    {
        return self::project() ? ['from' => request()->query('from')] : [];
    }

    /** The page's own breadcrumbs, led by the project when it came from one. */
    public static function crumbs(?array $crumbs): ?array
    {
        $p = self::project();
        return $p ? array_merge([$p], $crumbs ?? []) : $crumbs;
    }
}
