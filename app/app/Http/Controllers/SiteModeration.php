<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\WorkspaceProjects;
use Illuminate\Http\Request;

/**
 * /review/site-comments/people: a project's reviewers suspend one person's answering
 * and commenting on that project's site, and lift it (docs/PROJECT-SITES-PLAN.md
 * decision 11: without disabling the account). Hiding ONE answer is the
 * site-comments review queue's job (Review::item), which links here from each item.
 *
 * ⚠ A pure client of the api (/project-sites/{project}/suspensions), which checks the
 * reviewer's grant for THIS project. The route's workspace:reviewer only keeps
 * non-reviewers off the page.
 */
class SiteModeration extends Controller
{
    public function people(Request $request)
    {
        $project = $request->textQuery('project', '');
        if (!WorkspaceProjects::isProject($project))
            return view('review.site-people', ['pagetitle' => 'Project commenting', 'project' => null,
                'projects' => WorkspaceProjects::labels(), 'rows' => [], 'person' => null, 'error' => null]);
        [$status, $body] = DatabookAPI::adminReq('/project-sites/' . rawurlencode($project) . '/suspensions');
        $person = $request->query('person');
        return view('review.site-people', [
            'pagetitle' => 'Project commenting',
            'project'   => $project,
            'label'     => WorkspaceProjects::labels()[$project] ?? $project,
            'projects'  => WorkspaceProjects::labels(),
            'rows'      => $status === 200 ? ($body['suspensions'] ?? []) : [],
            'error'     => $status === 200 ? null : (is_array($body) && is_string($body['detail'] ?? null)
                ? $body['detail'] : 'Suspensions could not be loaded just now.'),
            'person'    => is_numeric($person) ? (int) $person : null,
        ]);
    }

    public function act(Request $request, string $action)
    {
        $project = $request->textInput('project', '');
        abort_unless(WorkspaceProjects::isProject($project), 404);
        $payload = ['person_id' => (int) $request->input('person_id', 0)];
        if ($action === 'suspend')
            $payload['reason'] = $request->textInput('reason', '');
        [$status, $body] = DatabookAPI::adminReq('/project-sites/' . rawurlencode($project) . '/suspensions'
            . ($action === 'lift' ? '/lift' : ''), 'post', $payload);
        $back = route('review.site-people', ['project' => $project]);
        if ($status !== 200)
            return redirect($back)->with('error', is_array($body) && is_string($body['detail'] ?? null)
                ? $body['detail'] : 'That did not save. Please try again.');
        $msg = $action === 'lift' ? (!empty($body['lifted']) ? 'Lifted: they can comment again.' : 'They were not suspended.')
            : (!empty($body['already']) ? 'They were already suspended.' : 'Suspended: they can no longer answer or comment here.');
        return redirect($back)->with('recorded', $msg);
    }
}
