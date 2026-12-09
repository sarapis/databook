<?php

namespace App\Identity;

use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Log;
use Throwable;

/**
 * View as (owner, 2026-11-13; the Grasp design): an admin sees Databook as one person
 * sees it, to answer "what does this person see?" without asking for their sign-in.
 *
 * - APP-SIDE ONLY. LoadIdentity swaps the request's `me` for the viewed person's, so
 *   every menu, Workspace page, button and gate (RequireWorkspaceRole) is theirs. The
 *   api is never told to act as them: calls still carry the ADMIN's own token, plus
 *   the `X-Databook-View-As` marker (DatabookAPI::userHeaders), on which the api
 *   refuses every write (api/main.py, refuse_writes_while_viewing_as). No one's token is ever forged.
 *   What the api returns for "mine" (follows, updates, contributions, keys, chats) is therefore the
 *   ADMIN's, shown inside the person's menus: deliberate (#1258). So a cache of such counts
 *   (WorkspaceNav, SiteNav's unseen) is keyed apart for a view (WorkspaceNav::viewedBy), never
 *   written under the person's own key (review 2026-11-20 L29).
 * - What the app reads about the person directly is what decides their view: their grants and
 *   roles, and their volunteer application's state. Their saved address (YourPlace), what they told About Me (AboutMe) and the email
 *   lists their address is on (Subscriptions, on /my/notifications) are private and never shown in
 *   a view. One exception, a yes/no: a project site's "Keep me updated" button shows whether the
 *   person gets that project's updates (Subscriptions::isSubscribed).
 * - READ-ONLY. ViewAsReadOnly refuses every request but GET/HEAD while viewing,
 *   except ending the view and signing out.
 * - SHORT. An hour at most, and it ends the moment the admin stops being one, or the
 *   person is disabled or becomes an admin. Never as another admin, never as yourself.
 * - RECORDED. Every view is a `view_as_log` row: who, as whom, from when to when, and
 *   how it ended; /admin/view-as lists them.
 *
 * The session holds `identity.view_as` = [person_id, log_id, by, expires_at]. It lives
 * inside `identity`, so a fresh sign-in (which replaces `identity`) cannot carry it over.
 */
class ViewAs
{
    public const MINUTES = 60;
    public const KEY = 'identity.view_as';

    /** The view in progress for this session, or null. */
    public static function current(Request $request): ?array
    {
        if (!$request->hasSession())
            return null;
        $v = $request->session()->get(self::KEY);
        return is_array($v) && isset($v['person_id'], $v['by'], $v['expires_at']) ? $v : null;
    }

    /** Whether this request is being made while viewing as someone. */
    public static function active(?Request $request = null): bool
    {
        $request ??= request();
        return (bool) ($request->attributes->get('me')['viewing_as'] ?? null);
    }

    /** Why this person cannot be viewed as, or null when they can. */
    public static function whyNot(?object $person, array $roles, int $adminId): ?string
    {
        if (!$person)
            return 'No such account';
        if ($person->disabled_at !== null)
            return 'Turned off';
        if ((int) $person->id === $adminId)
            return 'You';
        if (in_array('admin', $roles, true))
            return 'Admin';
        return null;
    }

    /**
     * Start viewing as $targetId. Returns null on success, or the reason it was refused.
     * The caller has already checked that $admin is a signed-in admin (the route's gate).
     */
    public function start(Request $request, array $admin, int $targetId): ?string
    {
        if (self::current($request))
            return 'Stop viewing first.';
        $db = DB::connection('accounts');
        $person = $db->table('person')->where('id', $targetId)->first();
        $roles = $person ? self::roles($targetId) : [];
        if ($why = self::whyNot($person, $roles, (int) $admin['id']))
            return $why === 'Admin' ? 'Admins see everything already: there is nothing to view as.'
                : ($why === 'You' ? 'That is you.' : "That account cannot be viewed as ($why).");
        $logId = $db->table('view_as_log')->insertGetId([
            'admin_person_id' => (int) $admin['id'],
            'target_person_id' => $targetId,
            'target_roles' => substr(implode(',', $roles), 0, 200),
            'started_at' => now(),
        ]);
        $request->session()->put(self::KEY, [
            'person_id' => $targetId,
            'log_id' => $logId,
            'by' => ['id' => (int) $admin['id'], 'name' => (string) $admin['name']],
            'expires_at' => time() + self::MINUTES * 60,
        ]);
        Log::info("[view-as] person:{$admin['id']} started viewing as person:$targetId (log $logId)");
        return null;
    }

    /** End the view in progress, if any, and record how it ended. Never throws. */
    public static function end(Request $request, string $reason): void
    {
        $v = self::current($request);
        if (!$v)
            return;
        $request->session()->forget(self::KEY);
        try {
            DB::connection('accounts')->table('view_as_log')->where('id', (int) ($v['log_id'] ?? 0))
                ->whereNull('ended_at')->update(['ended_at' => now(), 'end_reason' => $reason]);
        } catch (Throwable $e) {
            Log::error('[view-as] could not record the end of a view: ' . $e->getMessage());
        }
        Log::info("[view-as] person:{$v['by']['id']} stopped viewing as person:{$v['person_id']} ($reason)");
    }

    /** A person's live roles (the grants alone; WorkspaceProjects adds what they imply). */
    public static function roles(int $personId): array
    {
        return array_values(array_unique(People::live(DB::connection('accounts')->table('grants')
            ->where('person_id', $personId))->pluck('role')->all()));
    }

    /**
     * People matching a search, for the picker: every match is listed, so a search
     * never comes back empty without saying why; `why_not` says why one cannot be picked.
     */
    public function candidates(string $q, int $adminId, int $limit = 25): array
    {
        $db = DB::connection('accounts');
        $q = mb_strtolower(trim($q));
        $query = $db->table('person');
        if ($q !== '') {
            $like = '%' . str_replace(['\\', '%', '_'], ['\\\\', '\\%', '\\_'], $q) . '%';
            $query->where(fn ($w) => $w->whereRaw('lower(display_name) like ?', [$like])
                ->orWhereRaw('lower(email) like ?', [$like]));
        }
        $people = $query->orderByRaw('disabled_at IS NOT NULL')->orderBy('display_name')->limit($limit)
            ->get(['id', 'display_name', 'email', 'disabled_at']);
        $grants = People::live($db->table('grants')->whereIn('person_id', $people->pluck('id')))
            ->orderBy('id')->get(['person_id', 'role', 'scope'])->groupBy('person_id');
        return $people->map(function ($p) use ($grants, $adminId) {
            $g = $grants->get($p->id, collect());
            $roles = array_values(array_unique($g->pluck('role')->all()));
            return [
                'id' => (int) $p->id,
                'name' => $p->display_name,
                'email' => $p->email,
                'about' => self::describe($g->all()),
                'why_not' => self::whyNot($p, $roles, $adminId),
            ];
        })->all();
    }

    /** What an account is, in a few words: its grants, or "Registered, no grant". */
    public static function describe(array $grants): string
    {
        if (!$grants)
            return 'Registered, no grant';
        return implode(' · ', array_map(fn ($g) => ucfirst(str_replace('-', ' ', $g->role))
            . ($g->scope ? " ($g->scope)" : ''), $grants));
    }

    /** The most recent views, newest first, with names, for /admin/view-as. */
    public function recent(int $limit = 20): array
    {
        $db = DB::connection('accounts');
        $rows = $db->table('view_as_log')->orderByDesc('id')->limit($limit)->get();
        $names = $db->table('person')->whereIn('id', $rows->pluck('admin_person_id')
            ->merge($rows->pluck('target_person_id'))->unique()->all())->pluck('display_name', 'id');
        return $rows->map(fn ($r) => [
            'admin' => $names[$r->admin_person_id] ?? "person $r->admin_person_id",
            'target' => $names[$r->target_person_id] ?? "person $r->target_person_id",
            'target_roles' => $r->target_roles,
            'started_at' => $r->started_at,
            'ended_at' => $r->ended_at,
            'end_reason' => $r->end_reason,
        ])->all();
    }
}
