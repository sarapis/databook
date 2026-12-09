<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\WorkspaceNav;
use App\Identity\GrantScopes;
use App\Identity\Grants;
use App\Identity\Invitations;
use App\Identity\People;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Throwable;

/**
 * /admin/people: approve volunteers and grant or revoke roles
 * (docs/VOLUNTEER-ANNOTATION-PLAN.md §4.2, decisions 9 and 17).
 *
 * ⚠ THE LOCK. Every action needs a signed-in person holding the admin grant
 * (refuse()); nginx basic auth left /admin/ on 2026-10-01, so this is the gate
 * (test_every_admin_route_is_gated_by_the_admin_grant_in_the_app). The page
 * 404s while identity is off.
 */
class PeopleAdmin extends Controller
{
    /** How each role is named on /admin/people and its invite page (one list for both). */
    public const ROLE_LABELS = ['admin' => 'Databook admin', 'moderator' => 'Moderator', 'ai' => 'AI (Ask Databook)',
        'member' => 'Member', 'manager' => 'Manager', 'project-admin' => 'Project admin',
        'pro' => 'Pro (a year, complimentary)',
        // Legacy rows, shown until identity:migrate-roles rewrites them; never granted again.
        'volunteer' => 'Volunteer (legacy)', 'reviewer' => 'Reviewer (legacy)',
        'vendor-review' => 'Vendor HQ review (legacy)', 'trusted' => 'Trusted volunteer (legacy)'];

    public function __construct(private Grants $grants, private GrantScopes $scopes, private Invitations $invitations)
    {
    }

    /** GET /admin/people */
    public function index(Request $request)
    {
        if ($r = $this->refuse($request))
            return $r;
        $people = self::accounts();
        $aiRequests = AiRequests::open();
        $everyone = self::everyone($people, $aiRequests, self::openJoinRequests(), self::followers());
        $show = in_array($request->query('show'), self::FILTERS, true) ? $request->query('show') : 'all';
        // The track record (docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.5): what an admin
        // grants trust from. It lives with the answers, in the data database, so
        // it comes from the api; null when it cannot be read (the page says so
        // rather than showing a newcomer's empty record as "no answers").
        [$tStatus, $tBody] = DatabookAPI::adminReq('/review/track-record', 'get', null, 5);
        // Who may choose Gemini in Ask Databook (owner, 2026-10-11): a store of the
        // api's own (ask_model_grant), not an identity grant. Null when unreadable.
        $modelGrants = null;
        if (config('ask.enabled')) {
            [$mStatus, $mBody] = DatabookAPI::adminReq('/ask/model-grants', 'get', null, 5);
            $modelGrants = $mStatus === 200 && is_array($mBody['grants'] ?? null) ? $mBody['grants'] : null;
        }
        $overview = self::followingOverview();
        return response()->view('admin.people', [
            // Who follows what, in brief (the full counts are /admin/usage/following).
            'kindNames' => self::kindNames($overview),
            'overview' => $overview,
            'followerAccounts' => $everyone['followersReadable'] ? self::followerAccounts($everyone) : null,
            'track' => $tStatus === 200 && is_array($tBody['people'] ?? null) ? $tBody['people'] : null,
            'modelGrants' => $modelGrants,
            'show' => $show,
            'counts' => $everyone['counts'],
            'people' => self::filterPeople($everyone['people'], $show),
            'followersOnly' => in_array($show, ['all', 'followers'], true) ? $everyone['followersOnly'] : [],
            'followersReadable' => $everyone['followersReadable'],
            'roles' => People::GRANTABLE,
            // Requests for AI access waiting for an admin (D19: AiRequests decides them).
            'aiRequests' => $aiRequests,
            // The grant form's scope choices: none, a project, or one queue (GrantScopes).
            'scopeOptions' => $this->scopes->options(),
            'me' => $request->attributes->get('me'),
        ])->withHeaders(self::PRIVATE);
    }

    /** Pages naming people and their addresses: never stored by a browser, a proxy or the edge. */
    private const PRIVATE = ['Cache-Control' => 'private, no-store', 'X-Robots-Tag' => 'noindex, nofollow'];

    /** Every account, disabled last, newest first, with its live grants and volunteer application. */
    private static function accounts()
    {
        $db = DB::connection('accounts');
        return $db->table('person')->orderByRaw('disabled_at IS NOT NULL')->orderByDesc('created_at')
            ->get()->map(function ($p) use ($db) {
                $p->grants = People::live($db->table('grants')->where('person_id', $p->id))
                    ->orderBy('id')->get(['id', 'role', 'scope', 'granted_at', 'expires_at', 'source']);
                $p->application = VolunteerApply::forPerson((int) $p->id);
                return $p;
            });
    }

    /**
     * GET /admin/usage/following: who follows what (owner, 2026-12-07). The counts come from the
     * api (/restricted/follows/overview: counts and the follows' labels, never an address); the split
     * of followers by account is the accounts database's, so it is made here (followerAccounts).
     */
    public function following(Request $request)
    {
        if ($r = $this->refuse($request, '/admin/usage/following'))
            return $r;
        $everyone = self::everyone(self::accounts(), [], [], self::followers());
        return response()->view('admin.usage.following', [
            'overview' => self::followingOverview(),
            'followerAccounts' => $everyone['followersReadable'] ? self::followerAccounts($everyone) : null,
        ])->withHeaders(self::PRIVATE);
    }

    /** Who follows what, counted, from the api (a signed-in admin's). Null when unreadable. */
    public static function followingOverview(): ?array
    {
        [$status, $body] = DatabookAPI::adminReq('/restricted/follows/overview', 'get', null, 5);
        return $status === 200 && is_array($body['overview'] ?? null) ? $body['overview'] : null;
    }

    /** kind => the admin page's name for it, from the overview (the api names kinds once: follows.kind_name). */
    public static function kindNames(?array $overview): array
    {
        $out = [];
        foreach ($overview['kinds'] ?? [] as $k)
            $out[$k['kind']] = $k['name'];
        return $out;
    }

    /**
     * Readers (an address with a confirmed follow) by account (pure, from everyone()): signed in at
     * least once; an account never signed in (most are made by confirming a follow by email, since
     * 2026-11-25); no account. Only addresses with an active follow count.
     */
    public static function followerAccounts(array $everyone): array
    {
        $out = ['signed_in' => 0, 'never_signed_in' => 0, 'no_account' => 0];
        foreach ($everyone['people'] as $p)
            if (($p->following['active'] ?? 0) > 0)
                $out[empty($p->last_sign_in_at) ? 'never_signed_in' : 'signed_in']++;
        foreach ($everyone['followersOnly'] as $f)
            if (($f['active'] ?? 0) > 0)
                $out['no_account']++;
        return $out;
    }

    /** /admin/people's filters (owner, 2026-11-24: one list of everyone who has signed up). */
    public const FILTERS = ['all', 'accounts', 'followers', 'waiting'];

    /**
     * Every follower address, grouped, from the api (admin only: the request carries the
     * signed-in admin). Null when unreadable, so the page says so instead of "no followers".
     */
    public static function followers(): ?array
    {
        [$status, $body] = DatabookAPI::adminReq('/restricted/follows/followers', 'get', null, 5);
        return $status === 200 && is_array($body['followers'] ?? null) ? $body['followers'] : null;
    }

    /** Open "Ask to join" requests, any project (a project's Managers decide them). */
    public static function openJoinRequests(): array
    {
        try {
            return DB::connection('accounts')->table('project_join_request')->whereNull('outcome')
                ->orderBy('id')->get(['id', 'project', 'person_id', 'requested_at'])->all();
        } catch (Throwable $e) {
            return [];          // before the access-model migration: no requests
        }
    }

    /**
     * One list of everyone (pure, so a test can drive it): each account gets `following`
     * (its follower entry, matched by the follow's person id or, failing that, the same
     * address) and `waiting` (what it asked for that needs a decision: AI access, a
     * volunteer application, joining a project). Follower addresses that match no account
     * come back on their own. `$followers` null = unreadable: no follower is shown or counted.
     */
    public static function everyone($people, array $aiRequests, array $joinRequests, ?array $followers): array
    {
        $byId = [];
        $byEmail = [];
        foreach ($people as $p) {
            $p->following = null;
            $p->waiting = [];
            $byId[(int) $p->id] = $p;
            $byEmail[mb_strtolower(trim((string) $p->email))] = $p;
        }
        foreach ($aiRequests as $ar)
            if (isset($byId[(int) $ar->person_id]))
                $byId[(int) $ar->person_id]->waiting[] = ['what' => 'AI access', 'project' => null];
        foreach ($people as $p)
            if (self::applicationWaiting($p))
                $p->waiting[] = ['what' => 'Volunteer application', 'project' => null];
        foreach ($joinRequests as $jr)
            if (isset($byId[(int) $jr->person_id]))
                $byId[(int) $jr->person_id]->waiting[] = ['what' => 'To join ' . $jr->project, 'project' => $jr->project];
        $followersOnly = [];
        foreach ($followers ?? [] as $f) {
            $p = $byId[(int) ($f['person_id'] ?? 0)] ?? $byEmail[mb_strtolower(trim((string) ($f['email'] ?? '')))] ?? null;
            if ($p && $p->following === null)
                $p->following = $f;
            elseif (!$p)
                $followersOnly[] = $f;
        }
        $list = collect($people)->values();
        return [
            'people' => $list,
            'followersOnly' => $followersOnly,
            'followersReadable' => $followers !== null,
            'counts' => [
                'all' => $list->count() + count($followersOnly),
                'accounts' => $list->count(),
                'followers' => $list->filter(fn ($p) => $p->following !== null)->count() + count($followersOnly),
                'waiting' => $list->filter(fn ($p) => $p->waiting && !$p->disabled_at)->count(),
            ],
        ];
    }

    /**
     * Grants that make a volunteer application moot (owner, 2026-11-24): an admin, or someone
     * already working in a project (a project level, or a legacy role read as one). Pro and AI
     * do not: neither is working in a project. WorkspaceNav's "waiting" count uses the same list.
     */
    public const SETTLES_APPLICATION = ['admin', 'member', 'manager', 'project-admin', 'volunteer', 'reviewer', 'trusted'];

    /** Whether a person's volunteer application still needs a decision: still pending, and
     *  nothing they hold already settles it. `$p->grants` are live grants (People::live). */
    public static function applicationWaiting($p): bool
    {
        if (empty($p->application) || ($p->application->status ?? null) !== 'pending')
            return false;
        foreach ($p->grants ?? [] as $g)
            if (in_array($g->role, self::SETTLES_APPLICATION, true))
                return false;
        return true;
    }

    /** The accounts a filter shows (followers-only addresses are added by the view). */
    public static function filterPeople($people, string $show)
    {
        return match ($show) {
            'followers' => $people->filter(fn ($p) => $p->following !== null)->values(),
            'waiting' => $people->filter(fn ($p) => $p->waiting && !$p->disabled_at)->values(),
            default => $people,
        };
    }

    /**
     * GET /admin/people/invite: invite people and follow their invitations (owner,
     * 2026-10-16: its own page, reached from a button on /admin/people).
     */
    public function invitePage(Request $request)
    {
        if ($r = $this->refuse($request, '/admin/people/invite'))
            return $r;
        return view('admin.people-invite', [
            'invitations' => $this->invitations->recent(),
            'inviteRoles' => Invitations::ROLES,
            'inviteMax' => Invitations::MAX_PER_SEND,
            'inviteMessageMax' => Invitations::MAX_MESSAGE,
            'roleLabels' => self::ROLE_LABELS,
            'scopeOptions' => $this->scopes->options(),
        ]);
    }

    /** POST /admin/people/{id}/grants */
    public function grant(Request $request, $id)
    {
        if ($r = $this->refuse($request))
            return $r;
        $role = $request->textInput('role');
        $scope = trim($request->textInput('scope')) ?: null;
        try {
            // Pro from this page is the owner's hand grant until checkout exists
            // (docs/PRODUCT-TIERS-PLAN.md §6): a year, `complimentary`.
            $pro = $role === 'pro';
            $this->grants->grant((int) $id, $role, $scope, $request->attributes->get('me')['id'],
                trim($request->textInput('note')),
                $pro ? now()->addYear()->toIso8601String() : null, $pro ? 'complimentary' : null);
        } catch (Throwable $e) {
            return redirect()->route('admin.people')->with('people_error', 'Not granted: ' . $e->getMessage());
        }
        WorkspaceNav::forget($request->attributes->get('me'));   // the sidebar's "waiting" count
        if ($role === 'member' && VolunteerApply::forPerson((int) $id))
            DB::connection('accounts')->table('volunteer_application')->where('person_id', (int) $id)
                ->update(['status' => 'approved', 'decided_at' => now()]);
        $where = GrantScopes::describe($scope);
        return redirect()->route('admin.people')->with('people_ok', "Granted $role" . ($where !== '' ? " ($where)" : '') . '.');
    }

    /**
     * POST /admin/people/{id}/application/close: an admin closes a volunteer application
     * without granting anything (owner, 2026-11-24: a test application waited for ever).
     * The person can apply again; that reopens it (VolunteerApply::store).
     */
    public function closeApplication(Request $request, $id)
    {
        if ($r = $this->refuse($request))
            return $r;
        $n = DB::connection('accounts')->table('volunteer_application')->where('person_id', (int) $id)
            ->where('status', 'pending')->update(['status' => 'closed', 'decided_at' => now()]);
        WorkspaceNav::forget($request->attributes->get('me'));   // the sidebar's "waiting" count
        return redirect()->route('admin.people')->with($n ? 'people_ok' : 'people_error',
            $n ? 'Volunteer application closed.' : 'No waiting volunteer application to close.');
    }

    /** POST /admin/people/grants/{grant}/revoke */
    public function revoke(Request $request, $grant)
    {
        if ($r = $this->refuse($request))
            return $r;
        try {
            $this->grants->revoke((int) $grant, $request->attributes->get('me')['id']);
        } catch (Throwable $e) {
            return redirect()->route('admin.people')->with('people_error', 'Not revoked: ' . $e->getMessage());
        }
        WorkspaceNav::forget($request->attributes->get('me'));
        return redirect()->route('admin.people')->with('people_ok', 'Revoked.');
    }

    /**
     * POST /admin/people/{id}/ask/forget: delete a person's Ask Databook records, the
     * step taken when someone asks for their account to be deleted (privacy page).
     */
    public function forgetAsk(Request $request, $id)
    {
        if ($r = $this->refuse($request))
            return $r;
        [$status, $body] = \App\Custom\DatabookAPI::adminReq('/ask/people/' . (int) $id . '/forget', 'post', null, 15);
        if ($status !== 200 || !is_array($body))
            return redirect()->route('admin.people')->with('people_error', "Ask Databook records not deleted (api answered {$status}).");
        return redirect()->route('admin.people')->with('people_ok', sprintf(
            'Ask Databook: %d private answers deleted, %d published unlinked.', $body['deleted'] ?? 0, $body['unlinked'] ?? 0));
    }

    /**
     * POST /admin/people/{id}/ask/model: let a person choose Gemini 3.8 Flash in Ask
     * Databook, or take it away (owner, 2026-10-11). Admins may always choose it. The
     * api writes ask_model_grant and enforces it on every question.
     */
    public function askModel(Request $request, $id)
    {
        if ($r = $this->refuse($request))
            return $r;
        abort_unless(config('ask.enabled'), 404);
        $model = $request->textInput('model');
        $action = $request->textInput('action');
        abort_unless($model === 'gemini' && in_array($action, ['grant', 'revoke'], true), 422);
        [$status] = DatabookAPI::adminReq('/ask/people/' . (int) $id . '/models/' . $model . '/' . $action, 'post', null, 10);
        if ($status !== 200)
            return redirect()->route('admin.people')->with('people_error', "Ask Databook model not changed (api answered {$status}).");
        return redirect()->route('admin.people')->with('people_ok',
            $action === 'grant' ? 'Gemini 3.8 Flash allowed in Ask Databook.' : 'Gemini 3.8 Flash taken away in Ask Databook.');
    }

    /**
     * POST /admin/people/invite: email one or more addresses (comma separated) an
     * invitation to create an account, with the admin's message. Skips an address that
     * already has an account or an open invitation, and says so.
     */
    public function invite(Request $request)
    {
        if ($r = $this->refuse($request))
            return $r;
        [$emails, $invalid] = Invitations::parse($request->textInput('emails'));
        $message = $request->textInput('message');
        // ⚠ withInput() flashes the moment it is CALLED: only a refusal keeps the form
        // filled; a send returns to an empty form (owner, 2026-10-16).
        $back = fn () => redirect()->route('admin.people.invitePage')->withInput($request->only('emails', 'message', 'invite_role', 'invite_scope'));
        if ($invalid)
            return $back()->with('people_error', 'Not sent: not an email address: ' . implode(', ', array_slice($invalid, 0, 10)) . '.');
        if (!$emails)
            return $back()->with('people_error', 'Not sent: enter at least one email address.');
        if (count($emails) > Invitations::MAX_PER_SEND)
            return $back()->with('people_error', 'Not sent: at most ' . Invitations::MAX_PER_SEND . ' addresses at a time.');
        if (mb_strlen(trim($message)) > Invitations::MAX_MESSAGE)
            return $back()->with('people_error', 'Not sent: the message is longer than ' . Invitations::MAX_MESSAGE . ' characters.');
        // A role to grant at their first sign-in (never admin), checked BEFORE anything is
        // sent, with the same scope rules as a grant (Invitations::checkRole).
        try {
            [$role, $scope] = $this->invitations->checkRole($request->input('invite_role'), $request->input('invite_scope'));
        } catch (Throwable $e) {
            return $back()->with('people_error', 'Not sent: ' . $e->getMessage() . '.');
        }
        $r = $this->invitations->invite($emails, $message, $request->attributes->get('me'), $role, $scope);
        // Strings only in the flash: L13's session is json (test_l13_unserialization).
        $parts = [];
        $as = $role !== null ? ' as ' . $role . (($w = GrantScopes::describe($scope)) !== '' ? " ($w)" : '') . ', granted when they first sign in' : '';
        if ($r['sent'])
            $parts[] = 'Invited ' . implode(', ', $r['sent']) . $as . '.';
        if ($r['has_account'])
            $parts[] = 'Already have an account: ' . implode(', ', $r['has_account']) . '.';
        if ($r['already_invited'])
            $parts[] = 'Already invited (use Resend below): ' . implode(', ', $r['already_invited']) . '.';
        $redirect = redirect()->route('admin.people.invitePage')->with('people_ok', implode(' ', $parts) ?: 'Nobody new to invite.');
        if ($r['failed'])
            $redirect = $redirect->with('people_error', 'The email could not be sent to ' . implode(', ', $r['failed'])
                . '. They are listed below as not sent; try Resend.');
        return $redirect;
    }

    /** POST /admin/people/invitations/{id}/resend: send again, with a new link. */
    public function resendInvite(Request $request, $id)
    {
        if ($r = $this->refuse($request))
            return $r;
        return $this->invitations->resend((int) $id, $request->attributes->get('me'))
            ? redirect()->route('admin.people.invitePage')->with('people_ok', 'Invitation sent again, with a new link.')
            : redirect()->route('admin.people.invitePage')->with('people_error', 'Not sent: the invitation is withdrawn, or the email could not be sent.');
    }

    /** POST /admin/people/invitations/{id}/revoke: withdraw; its link stops working. */
    public function revokeInvite(Request $request, $id)
    {
        if ($r = $this->refuse($request))
            return $r;
        return $this->invitations->revoke((int) $id)
            ? redirect()->route('admin.people.invitePage')->with('people_ok', 'Invitation withdrawn: its link no longer works.')
            : redirect()->route('admin.people.invitePage')->with('people_error', 'Already withdrawn.');
    }

    /** 404 while identity is off; sign-in if signed out; 403 unless an admin. */
    private function refuse(Request $request, string $return = '/admin/people')
    {
        abort_unless(config('identity.enabled'), 404);
        $me = $request->attributes->get('me');
        if (!$me)
            return redirect()->route('identity.signin', ['return' => $return]);
        abort_unless(in_array('admin', $me['roles'], true), 403);
        return null;
    }
}
