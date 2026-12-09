<?php

namespace Tests\Feature;

use App\Custom\WorkspaceProjects;
use Tests\TestCase;

/**
 * The app's twin of the api's one project-access rule (projectsites.project_access; owner,
 * 2026-10-30: Members, Managers and Project admins; a Databook admin all three everywhere). Both answer every case
 * in resources/data/project_access_cases.json, the api's copy byte-pinned by
 * test_project_access.py, so the menu never offers what the api would refuse.
 */
class ProjectAccessTest extends TestCase
{
    public function test_member_and_manager_answer_every_case_in_the_truth_table(): void
    {
        $table = json_decode((string) file_get_contents(resource_path('data/project_access_cases.json')), true);
        $this->assertGreaterThan(10, count($table['cases']), 'the table was read');
        foreach ($table['cases'] as $c) {
            $me = $c['grants'] === null ? null : ['grants' => $c['grants']];
            $this->assertSame($c['member'], WorkspaceProjects::member($me, $table['project']), "member: {$c['name']}");
            $this->assertSame($c['manager'], WorkspaceProjects::manager($me, $table['project']), "manager: {$c['name']}");
            $this->assertSame($c['project_admin'], WorkspaceProjects::projectAdmin($me, $table['project']), "project admin: {$c['name']}");
        }
    }
}
