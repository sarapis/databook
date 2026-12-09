<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use Illuminate\Http\Request;

/**
 * /workspace: the public face of the Databook Workspace (owner, 2026-10-11). A
 * project site's "← Workspace" leads here for someone signed out; signed in, it
 * leads (and this page sends them) straight to their own projects, /my/projects.
 * The page: what the Workspace is and what someone gets from it, the public
 * project sites as cards (GET /project-sites, which never lists a private one),
 * and sign in or create an account.
 *
 * ⚠ Every promise on the page is one the product keeps today: signing up is free
 * and passwordless; anyone signed in may answer and comment on project sites at
 * once; the research tasks, Ask Databook and personal AI keys open on approval.
 * Not cached, never a 404: an api that cannot answer says so on the page.
 */
class WorkspaceLanding extends Controller
{
    public function show(Request $request)
    {
        if (config('identity.enabled') && $request->attributes->get('me'))
            return redirect()->route('my.tasks');
        $list = DatabookAPI::reqOCE('/project-sites', 5);
        return view('workspace-landing', [
            'pagetitle' => 'Databook Workspace',
            'projects'  => is_array($list) && is_array($list['projects'] ?? null) ? $list['projects'] : null,
            'identity'  => (bool) config('identity.enabled'),
            'signupUrl' => (string) config('identity.signup_url'),
        ]);
    }
}
