<?php

namespace App\Http\Controllers;

use App\Custom\WorkspaceProjects;
use App\Identity\Grants;
use App\Identity\Invitations;
use App\Identity\ProjectMembership;
use App\Identity\People;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Throwable;

/**
 * A project's Members page, /my/projects/{project}/members (owner, 2026-10-30: a project
 * has Members, Managers and Project admins, and its Project admin manages the members).
 *
 * ⚠ THE GATE is WorkspaceProjects::projectAdmin (a Databook admin, or a `project-admin`
 * grant scoped to THIS project), checked on every action; the api's twin answers the same
 * truth table (projectsites.project_access). A Project admin adds and removes Members,
 * Managers and other Project admins of THIS project (docs/ACCESS-MODEL-PLAN.md D9; a site
 * admin names the first). The last Project admin of a project can be removed only by a
 * Databook admin, so a project is never left without one by accident. Every write goes through App\Identity\Grants, the
 * one writer (a Manager's Authentik group is set there first); someone with no account
 * is invited (Invitations), and the grant is made when they first sign in.
 */
class ProjectMembers extends Controller
{
    /** The levels a Project admin gives (D9: Project admin too), as the grant each one is. */
    public const LEVELS = ['member' => 'member', 'manager' => 'manager', 'project-admin' => 'project-admin'];
    /** How every project grant reads on this page; legacy rows read as what they now mean. */
    public const LABELS = ['member' => 'Member', 'manager' => 'Manager', 'project-admin' => 'Project admin',
                           'volunteer' => 'Member (legacy)', 'reviewer' => 'Manager (legacy)', 'trusted' => 'Manager (legacy)'];

    public function __construct(private Grants $grants, private Invitations $invitations)
    {
    }

    /** 404 for no such project, 403 for anyone but its Project admin (or a Databook admin). With
     *  `$managers`, its Managers pass too: they read the page and decide join requests (D7). */
    private function gate(Request $request, string $project, bool $managers = false): array
    {
        abort_unless(config('identity.enabled') && WorkspaceProjects::isProject($project), 404);
        $me = $request->attributes->get('me');
        abort_unless($managers ? WorkspaceProjects::manager($me, $project) : WorkspaceProjects::projectAdmin($me, $project), 403);
        return $me;
    }

    private static function scope(string $project): string
    {
        return WorkspaceProjects::SCOPE_PREFIX . $project;
    }

    /** GET /my/projects/{project}/members */
    public function index(Request $request, string $project)
    {
        $me = $this->gate($request, $project, managers: true);
        $db = DB::connection('accounts');
        $rows = People::live($db->table('grants')->where('scope', self::scope($project)))
            ->whereIn('role', array_keys(self::LABELS))->orderBy('id')
            ->get(['id', 'person_id', 'role', 'granted_at']);
        $people = $db->table('person')->whereIn('id', $rows->pluck('person_id')->unique()->all())
            ->get(['id', 'display_name', 'email', 'disabled_at'])->keyBy('id');
        $members = [];
        foreach ($rows as $g) {
            $p = $people[$g->person_id] ?? null;
            if (!$p || $p->disabled_at !== null)
                continue;
            $members[$g->person_id] ??= ['id' => $p->id, 'name' => $p->display_name, 'email' => $p->email, 'grants' => []];
            $members[$g->person_id]['grants'][] = ['id' => $g->id, 'role' => $g->role,
                'label' => self::LABELS[$g->role], 'removable' => true];
        }
        $invited = $db->getSchemaBuilder()->hasTable('invitation')
            ? $db->table('invitation')->where('scope', self::scope($project))->whereNull('revoked_at')
                ->whereNull('applied_at')->orderByDesc('id')->get(['id', 'email', 'role', 'created_at'])
            : collect();
        $label = WorkspaceProjects::labels()[$project] ?? $project;
        return view('workspace.members', [
            'pagetitle' => \App\Custom\TabTitle::project('Members', $label), 'project' => $project, 'name' => $label, 'tab' => 'members',
            'siteUrl' => route('project-site', ['project' => $project]),
            'members' => array_values($members), 'invited' => $invited,
            'canManage' => WorkspaceProjects::projectAdmin($me, $project),
            'policy' => ProjectMembership::policy($project), 'requests' => ProjectMembership::requests($project),
            // The Updates tab in the shared head, where the site posts them (the live site, cached 60s).
            'postsOn' => ($live = \App\Http\Middleware\SiteArtifact::live($project)) !== null && ProjectSite::updatesOn($live)['posts'],
        ]);
    }

    /** POST /my/projects/{project}/members: add people by email, as Members or Managers. */
    public function add(Request $request, string $project)
    {
        $me = $this->gate($request, $project);
        $role = self::LEVELS[$request->textInput('level')] ?? null;
        $back = redirect()->route('my.project.members', ['project' => $project]);
        if ($role === null)
            return $back->with('siteError', 'Choose Member, Manager or Project admin.');
        [$emails, $invalid] = Invitations::parse($request->textInput('emails'));
        if ($invalid)
            return $back->withInput()->with('siteError', 'Not an email address: ' . implode(', ', $invalid));
        if (!$emails || count($emails) > Invitations::MAX_PER_SEND)
            return $back->withInput()->with('siteError', 'Give one to ' . Invitations::MAX_PER_SEND . ' email addresses.');
        $scope = self::scope($project);
        $db = DB::connection('accounts');
        $added = $had = $failed = $toInvite = [];
        foreach ($emails as $email) {
            $person = $db->table('person')->whereRaw('lower(email) = ?', [$email])->first();
            if (!$person) {
                $toInvite[] = $email;
                continue;
            }
            if ($person->disabled_at !== null) {
                $failed[] = "$email (account disabled)";
                continue;
            }
            if (People::live($db->table('grants')->where('person_id', $person->id)->where('role', $role)->where('scope', $scope))->exists()) {
                $had[] = $email;
                continue;
            }
            try {
                $this->grants->grant((int) $person->id, $role, $scope, (int) $me['id'], 'added on the project Members page');
                $added[] = $email;
                // D3 (docs/PROJECT-UPDATES-PLAN.md): a Member added from now on gets the project's
                // updates, where it collects subscribers; their address is proved by their account.
                if (\App\Identity\Subscriptions::collects($project))
                    app(\App\Identity\Subscriptions::class)->subscribePerson($person, $project, 'member');
            } catch (Throwable $e) {
                $failed[] = "$email (" . $e->getMessage() . ')';
            }
        }
        $sent = [];
        if ($toInvite) {
            try {
                $this->invitations->checkRole($role, $scope);
                $out = $this->invitations->invite($toInvite, trim($request->textInput('message')), $me, $role, $scope);
                $sent = $out['sent'];
                foreach ($out['failed'] as $e)
                    $failed[] = "$e (the invitation email could not be sent)";
                foreach ($out['already_invited'] as $e)
                    $had[] = "$e (already invited)";
            } catch (Throwable $e) {
                foreach ($toInvite as $x)
                    $failed[] = "$x (" . $e->getMessage() . ')';
            }
        }
        $level = self::LABELS[$role];
        $parts = array_filter([
            $added ? "Added as $level: " . implode(', ', $added) . '.' : null,
            $sent ? 'Invited (they join as ' . $level . ' when they first sign in): ' . implode(', ', $sent) . '.' : null,
            $had ? 'Already there: ' . implode(', ', $had) . '.' : null,
        ]);
        $r = $back->with('siteNotice', implode(' ', $parts) ?: null);
        return $failed ? $r->with('siteError', 'Not added: ' . implode('; ', $failed)) : $r;
    }

    /** POST /my/projects/{project}/members/grants/{grant}/remove */
    public function remove(Request $request, string $project, $grant)
    {
        $me = $this->gate($request, $project);
        $back = redirect()->route('my.project.members', ['project' => $project]);
        $g = People::live(DB::connection('accounts')->table('grants')->where('id', (int) $grant))->first();
        // Only a level of THIS project (legacy rows included), never anything another project
        // or the whole site holds.
        if (!$g || $g->scope !== self::scope($project) || !isset(self::LABELS[$g->role]))
            return $back->with('siteError', 'That is not a grant of this project.');
        if ($g->role === 'project-admin' && !in_array('admin', $me['roles'] ?? [], true)
            && People::live(DB::connection('accounts')->table('grants')->where('role', 'project-admin')
                ->where('scope', self::scope($project)))->count() <= 1)
            return $back->with('siteError', 'This is the project\'s last Project admin; add another first, or ask a Databook admin.');
        try {
            $this->grants->revoke((int) $g->id, (int) $me['id']);
        } catch (Throwable $e) {
            return $back->with('siteError', 'Not removed: ' . $e->getMessage());
        }
        return $back->with('siteNotice', 'Removed ' . self::LABELS[$g->role] . '.');
    }

    /** POST /my/projects/{project}/members/invitations/{id}/withdraw */
    public function withdraw(Request $request, string $project, $id)
    {
        $this->gate($request, $project);
        $back = redirect()->route('my.project.members', ['project' => $project]);
        $row = DB::connection('accounts')->table('invitation')->where('id', (int) $id)->first();
        if (!$row || $row->scope !== self::scope($project) || !in_array($row->role, self::LEVELS, true))
            return $back->with('siteError', 'That is not an invitation to this project.');
        $this->invitations->revoke((int) $row->id);
        return $back->with('siteNotice', 'Invitation withdrawn.');
    }

    /** POST /my/projects/{project}/members/policy: open | request | invite (Project admins, D18). */
    public function policy(Request $request, string $project)
    {
        $me = $this->gate($request, $project);
        $back = redirect()->route('my.project.members', ['project' => $project]);
        try {
            ProjectMembership::setPolicy($project, $request->textInput('policy'), (int) $me['id']);
        } catch (Throwable $e) {
            return $back->with('siteError', 'Not changed: ' . $e->getMessage());
        }
        return $back->with('siteNotice', 'Membership: ' . self::POLICY_LABELS[ProjectMembership::policy($project)] . '.');
    }

    public const POLICY_LABELS = ['open' => 'anyone signed in may join', 'request' => 'people ask, and a Manager approves',
                                  'invite' => 'by invitation only'];

    /** POST /my/projects/{project}/members/requests/{id}/{approve|decline} (Managers, D7). */
    public function decide(Request $request, string $project, $id, string $verdict)
    {
        $me = $this->gate($request, $project, managers: true);
        $back = redirect()->route('my.project.members', ['project' => $project]);
        try {
            $r = app(ProjectMembership::class)->decide((int) $id, $project, $verdict === 'approve', (int) $me['id']);
        } catch (Throwable $e) {
            return $back->with('siteError', 'Not decided: ' . $e->getMessage());
        }
        if ($verdict === 'approve' && \App\Identity\Subscriptions::collects($project)
            && ($person = DB::connection('accounts')->table('person')->where('id', $r->person_id)->first()))
            try {
                app(\App\Identity\Subscriptions::class)->subscribePerson($person, $project, 'member');
            } catch (Throwable $e) {
                report($e);
            }
        return $back->with('siteNotice', $verdict === 'approve' ? 'Approved: they are a Member now.' : 'Declined.');
    }

    /** POST /my/projects/{project}/join: become a Member as the project's policy allows (D7). */
    public function join(Request $request, string $project)
    {
        abort_unless(config('identity.enabled') && WorkspaceProjects::isProject($project), 404);
        $me = $request->attributes->get('me');
        $back = redirect()->route('my.project', ['project' => $project]);
        try {
            $out = app(ProjectMembership::class)->join($me, $project, $request->boolean('release'), $request->textInput('note'));
        } catch (Throwable $e) {
            return $back->with('siteError', $e->getMessage());
        }
        if ($out === 'member') {
            \App\Custom\WorkspaceNav::forget($me);
            if (\App\Identity\Subscriptions::collects($project))
                try {
                    app(\App\Identity\Subscriptions::class)->subscribePerson(
                        DB::connection('accounts')->table('person')->where('id', $me['id'])->first(), $project, 'member');
                } catch (Throwable $e) {
                    report($e);
                }
        }
        return $back->with('siteNotice', match ($out) {
            'member' => 'Welcome: you are a Member of this project.',
            'requested' => 'Thanks: a Manager of this project will look at your request.',
            default => 'You are a Member already, or your request is waiting.',
        });
    }
}
