<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\WorkspaceProjects;
use App\Identity\Access;
use App\Identity\People;
use App\Identity\SigninStrength;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;

/**
 * /admin/access: the access model at a glance (docs/ACCESS-MODEL-PLAN.md §4): every review
 * queue with the project whose Managers decide it and who they are, and every level with
 * what it opens, who holds it and how it signs in. Only admins sign in strongly (D13), so
 * there is nothing to switch here; grants are made on /admin/people and each project's
 * Members page.
 *
 * ⚠ THE LOCK is `workspace:admin` on the route
 * (test_every_admin_route_is_gated_by_the_admin_grant_in_the_app), and the page 404s while
 * identity is off: without sign-in there are no grants to show.
 */
class AccessAdmin extends Controller
{
    /** What each level opens (the matrix, §4.3). Legacy roles read as what they will become. */
    public const OPENS = [
        'admin' => 'Everything: every project at every level, /admin, People, view-as, this page. Signs in strongly (Google, GitHub or a passkey)',
        'moderator' => 'Content moderation on every project: comments, opinions, page reports, suspending commenters. Decides no data queue',
        'ai' => 'Ask Databook (/ask): 200 questions a day; chats about the projects they are a member of',
        'project-admin' => 'One project: everything a Manager does, plus its people (Members, Managers, Project admins) and settings',
        'manager' => 'One project: reviews task work, decides every queue the project owns, edits and moderates its site',
        'member' => 'One project: works its tasks, closed ones too, and reads what is for members',
        'pro' => 'Parked (docs/PRODUCT-TIERS-PLAN.md): opens nothing yet',
    ];

    public const LABELS = ['admin' => 'Admin', 'moderator' => 'Moderator', 'ai' => 'AI',
        'project-admin' => 'Project admin', 'manager' => 'Manager', 'member' => 'Member', 'pro' => 'Pro',
        'volunteer' => 'Volunteer (legacy)', 'reviewer' => 'Reviewer (legacy)', 'vendor-review' => 'Vendor HQ review (legacy)',
        'trusted' => 'Trusted volunteer (legacy)'];

    public function __construct(private SigninStrength $strength)
    {
    }

    /** GET /admin/access */
    public function index(Request $request)
    {
        abort_unless(config('identity.enabled'), 404);
        $holders = $this->holders();
        $admins = $holders['admin'] ?? [];
        $people = $this->people();

        // The /review queues, as the api counts them (an admin sees every one), and Vendor HQ.
        list($rs, $rb) = DatabookAPI::adminReq('/review/queues');
        $rows = [];
        foreach (($rs === 200 ? ($rb['queues'] ?? []) : []) as $q)
            $rows[] = ['name' => (string) ($q['queue'] ?? ''), 'href' => route('review.queue', ['queue' => (string) ($q['queue'] ?? '')]),
                       'question' => $q['question'] ?? '', 'awaiting' => $q['awaiting'] ?? null, 'error' => $q['error'] ?? null];
        $reviewDown = $rs !== 200 ? ($rb['detail'] ?? "HTTP $rs") : null;
        list($vs, $vb) = DatabookAPI::adminReq('/admin/vendor-hq');
        $rows[] = ['name' => 'vendor-hq', 'href' => route('admin.vendor-hq'),
                   'question' => 'Where is this Digital Services vendor headquartered?',
                   'awaiting' => $vs === 200 ? count($vb['queue'] ?? []) : null,
                   'error' => $vs === 200 ? null : ($vb['detail'] ?? "HTTP $vs")];
        $labels = WorkspaceProjects::labels();
        $queues = [];
        foreach ($rows as $q) {
            $projects = $q['name'] === 'vendor-hq' ? [WorkspaceProjects::projectOf('vendor-hq')]
                : WorkspaceProjects::projectsTouching($q['name']);
            $q['projects'] = array_map(fn ($p) => $labels[$p] ?? $p, $projects);
            // Who decides it besides admins: the owning projects' Managers and Project admins, and a
            // legacy reviewer grant naming it (or every queue) until the migration.
            $q['people'] = array_values(array_filter($people, fn ($p) => !$p['access']->admin()
                && (array_filter($projects, fn ($pr) => ($p['access']->levels[$pr] ?? 0) >= 2)
                    || in_array('*', $p['access']->legacyQueues, true) || in_array($q['name'], $p['access']->legacyQueues, true))));
            $queues[] = $q;
        }

        $levels = [];
        foreach (array_keys(self::OPENS) as $role)
            $levels[] = ['role' => $role, 'label' => self::LABELS[$role], 'opens' => self::OPENS[$role],
                         'holders' => count(array_unique(array_column($holders[$role] ?? [], 'id'))),
                         'strong' => $this->strength->isStrong($role)];
        $legacy = [];
        foreach (Access::LEGACY_ROLES as $role)
            foreach ($holders[$role] ?? [] as $h)
                $legacy[] = $h + ['label' => self::LABELS[$role]];

        return view('admin.access', [
            'pagetitle' => 'Access | Admin',
            'queues' => $queues,
            'reviewDown' => $reviewDown,
            'admins' => $admins,
            'levels' => $levels,
            'legacy' => $legacy,
            'me' => $request->attributes->get('me'),
        ]);
    }

    /** role => [{id, name, email, scope}], live grants of active people only. */
    private function holders(): array
    {
        $out = [];
        foreach ($this->rows() as $r)
            $out[$r->role][] = ['id' => (int) $r->id, 'name' => $r->display_name ?: $r->email,
                'email' => $r->email, 'scope' => $r->scope];
        return $out;
    }

    /** [{id, name, access: Access}] for every active person holding a live grant. */
    private function people(): array
    {
        $by = [];
        foreach ($this->rows() as $r) {
            $by[$r->id]['id'] = (int) $r->id;
            $by[$r->id]['name'] = $r->display_name ?: $r->email;
            $by[$r->id]['grants'][] = ['role' => $r->role, 'scope' => $r->scope];
        }
        return array_values(array_map(fn ($p) => $p + ['access' => Access::of($p['grants'])], $by));
    }

    private ?\Illuminate\Support\Collection $rowsCache = null;

    private function rows()
    {
        return $this->rowsCache ??= People::live(DB::connection('accounts')->table('grants')
            ->join('person', 'person.id', '=', 'grants.person_id'), 'grants')
            ->whereNull('person.disabled_at')
            ->orderBy('person.display_name')
            ->get(['grants.role', 'grants.scope', 'person.id', 'person.display_name', 'person.email']);
    }
}
