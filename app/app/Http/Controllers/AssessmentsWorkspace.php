<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\WorkspaceProjects;
use App\Http\Middleware\RequireWorkspaceRole;
use Illuminate\Http\Request;

/**
 * The Workspace's Open-source and AI-coding assessments task (docs/OPPORTUNITIES-PLAN.md
 * §4.4, step 6). It replaced Open-source alternatives and License replacements. Each
 * judgement is made per PRODUCT LINE, or per publisher when it has one line or none
 * (owner ruling 5, modules/assessmentunit), and applies live, as the other data queues'
 * decisions do. Its work is the data queues the task governs in workspace_projects.json
 * (license-replacements, ai-coding, assessment-rehome: WorkspaceProjects::taskOf), each
 * worked at /review/{queue}; below them, the reviewed open-source alternatives as the
 * public Products page computes them.
 *
 * Reads `/review/queues` (the person's own queues and their counts, as the menu does) and
 * `/oce/licenses` (the open-source bands: candidates read through assessmentunit's
 * rendered reader, never the table).
 */
class AssessmentsWorkspace extends Controller
{
    /** What each queue of the task is for, in the order the page shows them. */
    public const QUEUES = [
        'license-replacements' => ['Open-source replacements', 'Judge whether an open-source project can replace a licensed product line: a real substitute, a partial one, or none. What you accept is named on the product\'s public page.'],
        'ai-coding' => ['AI-coding assessments', 'Confirm or correct the AI\'s answer: could a small City team build and maintain this with AI coding tools, fresh or by customising an open-source base? Forms, case tracking, dashboards and simple workflows can be; platforms and regulated systems of record are not.'],
        'assessment-rehome' => ['Assessments to re-home', 'A reviewed assessment made about a whole publisher whose publisher now has more than one product line: choose the line it is about. It shows nowhere until you do.'],
    ];

    public function index(Request $request)
    {
        $me = $request->attributes->get('me');
        $identity = (bool) config('identity.enabled');
        // These queues are Digital Services' tasks: its Members work them (docs/ACCESS-MODEL-PLAN.md
        // §4.2); anyone else is offered the way in.
        $volunteer = !$identity || ($me && \App\Custom\WorkspaceProjects::member($me, \App\Custom\WorkspaceNav::DS_PROJECT));
        $queues = [];
        foreach (self::QUEUES as $name => [$label, $blurb])
            $queues[$name] = ['queue' => $name, 'label' => $label, 'blurb' => $blurb, 'awaiting' => null, 'open' => false];
        $queuesRead = false;
        if ($identity && $me && $volunteer) {
            [$s, $b] = DatabookAPI::adminReq('/review/queues', 'get', null, 5);
            if ($s === 200 && is_array($b['queues'] ?? null)) {
                $queuesRead = true;
                foreach ($b['queues'] as $q) {
                    $name = (string) ($q['queue'] ?? '');
                    if (WorkspaceProjects::taskOf($name) !== 'assessments')
                        continue;
                    $queues[$name] = ($queues[$name] ?? ['queue' => $name, 'label' => $name, 'blurb' => ''])
                        + ['awaiting' => null, 'open' => false];
                    $queues[$name]['awaiting'] = is_int($q['awaiting'] ?? null) ? $q['awaiting'] : null;
                    $queues[$name]['open'] = true;
                }
            }
        }
        $lic = DatabookAPI::reqOCE('/oce/licenses', 15);
        if (!is_array($lic))
            $lic = ['available' => false, 'reason' => 'the API could not be reached'];
        return view('review.assessments', [
            'pagetitle'  => 'Open-source and AI-coding assessments - Workspace',
            'queues'     => array_values($queues),
            'queuesRead' => $queuesRead,
            'volunteer'  => $volunteer,
            'lic'        => $lic,
        ]);
    }
}
