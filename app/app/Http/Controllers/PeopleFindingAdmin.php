<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use Illuminate\Http\Request;

/**
 * Who might answer a project site's questions, in the Workspace, for ADMINS ONLY
 * (owner, 2026-10-20; docs/CIVIL-SERVICE-PEOPLE-FINDING.md §4).
 *
 *   /admin/people-finding/{project}                 the candidates, by addressee
 *   POST /admin/people-finding/{project}            record one, with its public source
 *   POST /admin/people-finding/{project}/{id}/status  approve, invite, record the answer
 *
 * Every read and write goes through the api's one reader (routers/people_finding.py),
 * which checks the person's admin grant again and holds the rules: one public source per
 * candidate, a contact only through a published channel, and nobody invited who was not
 * approved first. Recording "invited" sends nothing. Nothing here is cached.
 */
class PeopleFindingAdmin extends Controller
{
    private const NO_STORE = ['Cache-Control' => 'private, no-store', 'X-Robots-Tag' => 'noindex, nofollow'];

    public function index($project)
    {
        abort_unless(config('identity.enabled'), 404);
        [$status, $body] = DatabookAPI::adminReq('/restricted/people-finding/' . $project, 'get', null, 30);
        abort_if($status === 404, 404);
        $ok = $status === 200 && is_array($body);
        return response()->view('admin.people-finding', [
            'project' => $project,
            'data' => $ok ? $body : null,
            'apiStatus' => $status,
            'pagetitle' => 'People finding (restricted)',
        ])->withHeaders(self::NO_STORE);
    }

    public function add(Request $request, $project)
    {
        abort_unless(config('identity.enabled'), 404);
        $fields = ['addressee', 'kind', 'name', 'role', 'source_url', 'questions', 'contact', 'note'];
        $payload = [];
        foreach ($fields as $f)
            $payload[$f] = $request->textInput($f, '');
        [$status, $body] = DatabookAPI::adminReq('/restricted/people-finding/' . $project, 'post', $payload, 30);
        $back = redirect()->route('admin.people-finding', ['project' => $project]);
        if ($status !== 200)
            return $back->withInput($request->only($fields))->with('pf_error', 'Not recorded: ' . self::detail($body, $status));
        return $back->with('pf_ok', 'Recorded ' . $payload['name'] . ' as a candidate.');
    }

    public function move(Request $request, $project, $id)
    {
        abort_unless(config('identity.enabled'), 404);
        $to = $request->textInput('to', '');
        [$status, $body] = DatabookAPI::adminReq('/restricted/people-finding/' . $project . '/' . (int) $id . '/status',
            'post', ['to' => $to, 'note' => $request->textInput('note', '')], 30);
        $back = redirect()->route('admin.people-finding', ['project' => $project]);
        if ($status !== 200)
            return $back->with('pf_error', 'Not changed: ' . self::detail($body, $status));
        return $back->with('pf_ok', 'Marked ' . $to . '.');
    }

    private static function detail($body, int $status): string
    {
        $d = is_array($body) ? ($body['detail'] ?? null) : null;
        if (is_array($d))       // a validation error from the api: its first message
            $d = $d[0]['msg'] ?? null;
        return is_string($d) && $d !== '' ? $d : "the api answered {$status}";
    }
}
