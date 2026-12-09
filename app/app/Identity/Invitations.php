<?php

namespace App\Identity;

use App\Custom\SiteReminders;
use App\Mail\InvitationMail;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Mail;
use RuntimeException;
use stdClass;
use Throwable;

/**
 * Invitations to create a Databook account (owner, 2026-10-16; /admin/people). One owner
 * for every rule: which addresses are accepted, who is skipped, how the link is made and
 * read, and what the list shows. PeopleAdmin and InviteLink only call it.
 *
 * ⚠ The link carries a random token; the table keeps only its sha256, so neither the
 *   database nor a backup holds a working link.
 * ⚠ Sign-up stays open to anyone (Authentik's databook-enrollment flow): the link
 *   records the click and opens it.
 * ⚠ An invitation may carry a ROLE (and scope), granted at the person's FIRST sign-in by
 *   applyOnSignIn() through Grants::grant, so every rule of a grant holds (a strong role
 *   joins its Authentik group first; a failure writes no grant). Never admin: the role
 *   goes to whoever proves they own the inbox, so a mistyped address must not make a
 *   stranger an admin. Without a role, an admin approves the person here as for anyone.
 * ⚠ "Joined" is read from person.email when the list is shown, so it is true however the
 *   person signed up, through the link or not.
 * ⚠ Each one has an Authentik invitation behind it (AuthentikInvitations, owner
 *   2026-10-16): the link opens sign-up with ?itoken=, which prefills the email and lets
 *   that exact address skip the confirmation email. Best effort: when Authentik refuses,
 *   the email still goes out and the link opens the ordinary sign-up (ak_error says why).
 * ⚠ An invitation may be to ANSWER a project's questions (decision 46, owner 2026-10-16):
 *   inviteToAnswer(), from the project's Questions tab, to the people an addressee is
 *   (decision 45). Its email names the project and the questions waiting; at the first
 *   sign-in the person lands on them (landingOnSignIn). Someone who already has an
 *   account gets a sign-in link to the same page instead: an invitation cannot reach an
 *   existing account (databook-enrollment.yaml, p-invited).
 */
class Invitations
{
    /** At most this many addresses in one submission. */
    public const MAX_PER_SEND = 50;
    /** A message longer than this is refused, not cut. */
    public const MAX_MESSAGE = 2000;
    /** The roles an invitation may carry: every role but admin and Pro (see the class note). */
    public const ROLES = ['ai', 'moderator', 'member', 'manager', 'project-admin'];
    /** The questions an invitation to answer lists; the rest are counted, not listed. */
    public const MAX_LISTED = 5;
    /** One "questions waiting" email per address and project in this many seconds. */
    public const NOTIFY_EVERY = 86400;

    public function __construct(private Grants $grants, private GrantScopes $scopes, private AuthentikInvitations $ak)
    {
    }

    /**
     * Refuse a role or scope an invitation may not carry, BEFORE anything is sent: the
     * same check a grant makes (GrantScopes), so the grant at sign-in cannot fail on it.
     * Returns [role|null, scope|null].
     */
    public function checkRole(?string $role, ?string $scope): array
    {
        $role = trim((string) $role) ?: null;
        $scope = trim((string) $scope) ?: null;
        if ($role === null) {
            if ($scope !== null)
                throw new RuntimeException('a scope needs a role');
            return [null, null];
        }
        if (!in_array($role, self::ROLES, true))
            throw new RuntimeException($role === 'admin' ? 'admin cannot be given by invitation; grant it after they sign up' : "unknown role $role");
        $this->scopes->check($role, $scope);
        return [$role, $scope];
    }

    private function db()
    {
        return DB::connection('accounts');
    }

    /**
     * Narrow an invitation query to the ones not yet expired. An invitation lasts as long as
     * the Authentik invitation behind it (AuthentikInvitations::DAYS), made again at every
     * send (resend()), so it is counted from the last send, or from its creation if none.
     */
    public static function unexpired($query)
    {
        $since = now()->subDays(AuthentikInvitations::DAYS);
        return $query->where(fn ($q) => $q->where('sent_at', '>', $since)
            ->orWhere(fn ($q) => $q->whereNull('sent_at')->where('created_at', '>', $since)));
    }

    public static function hash(string $token): string
    {
        return hash('sha256', $token);
    }

    /**
     * The addresses in what an admin typed: split on commas, semicolons, spaces and new
     * lines; lower-cased; duplicates dropped. Returns [valid, invalid].
     */
    public static function parse(string $raw): array
    {
        $valid = $invalid = [];
        foreach (preg_split('/[\s,;]+/', $raw, -1, PREG_SPLIT_NO_EMPTY) as $part) {
            $email = mb_strtolower(trim($part, " \t\n\r\0\x0B<>\"'"));
            if ($email === '')
                continue;
            if (filter_var($email, FILTER_VALIDATE_EMAIL) && mb_strlen($email) <= 320)
                $valid[$email] = true;
            else
                $invalid[$part] = true;
        }
        return [array_keys($valid), array_keys($invalid)];
    }

    /**
     * Invite each address: skip one that already has an account or an open invitation,
     * create a row and send the email. Returns counts and the addresses in each outcome.
     *
     * @param array $inviter the signed-in admin (LoadIdentity's `me`)
     */
    public function invite(array $emails, string $message, array $inviter, ?string $role = null, ?string $scope = null,
                           ?array $project = null): array
    {
        $out = ['sent' => [], 'failed' => [], 'has_account' => [], 'already_invited' => []];
        $message = trim($message);
        foreach ($emails as $email) {
            if ($this->db()->table('person')->whereRaw('lower(email) = ?', [$email])->exists()) {
                $out['has_account'][] = $email;
                continue;
            }
            // ⚠ An open invitation skips the address only when it already carries what this one
            // does: a ROLE invitation is not swallowed by an open one without that role and scope
            // (a role-less one is made when someone confirms a subscription), or the person joined
            // with no grant while the admin read "already invited" (review 2026-11-14 M21). Both
            // stay open; each sign-in applies every role invitation (applyOnSignIn).
            $open = $this->db()->table('invitation')->where('email', $email)->whereNull('revoked_at');
            if ($role !== null)
                $open->whereNull('applied_at')->where('role', $role)
                     ->where(fn ($q) => $scope !== null ? $q->where('scope', $scope) : $q->whereNull('scope'));
            // ⚠ ...and only while it has not EXPIRED (review 2026-11-14 M21, owner ruling): an
            // expired one blocked a fresh invitation behind "already invited".
            if (self::unexpired(clone $open)->exists()) {
                $out['already_invited'][] = $email;
                continue;
            }
            // The expired ones carrying exactly this role and scope are superseded by the new one:
            // withdrawn, so a list shows one invitation. Never one carrying something else (a role
            // the new one lacks would be lost at sign-in).
            $stale = $this->db()->table('invitation')->where('email', $email)->whereNull('revoked_at')
                ->whereNull('applied_at')->where(fn ($q) => $role !== null ? $q->where('role', $role) : $q->whereNull('role'))
                ->where(fn ($q) => $role !== null && $scope !== null ? $q->where('scope', $scope) : $q->whereNull('scope'))->get();
            foreach ($stale as $old) {
                $this->db()->table('invitation')->where('id', $old->id)->update(['revoked_at' => now()]);
                $this->detachAuthentik($old);
            }
            $token = bin2hex(random_bytes(24));
            $id = $this->db()->table('invitation')->insertGetId([
                'email' => $email,
                'message' => $message !== '' ? $message : null,
                'token_hash' => self::hash($token),
                'invited_by' => $inviter['id'] ?? null,
                'created_at' => now(),
                'role' => $role,
                'scope' => $role !== null ? $scope : null,
            ] + ($project !== null ? ['project' => $project['project'], 'project_context' => json_encode($project)] : []));
            $this->attachAuthentik($id, $email);
            $out[$this->send($id, $email, $token, $message, $inviter, $project) ? 'sent' : 'failed'][] = $email;
        }
        return $out;
    }

    /**
     * A sign-up link for an address whose owner JUST proved the inbox (an emailed link they
     * clicked: App\Http\Controllers\ProjectUpdates::confirm), sent no email: an invitation
     * without a role, so Authentik's sign-up takes the address as proved (?itoken=). Null
     * when the address already has an account (they sign in instead). Never throws.
     */
    public function linkFor(string $email): ?string
    {
        try {
            if ($this->db()->table('person')->whereRaw('lower(email) = ?', [$email])->exists())
                return null;
            $token = bin2hex(random_bytes(24));
            // ⚠ Only one linkFor itself made (no inviter, no role, no project, not used; its link was
            // never emailed) gets the new token: never someone's invitation, a role's, a project's or
            // one already used, whose emailed link would stop working (review 2026-11-20 L2).
            $open = self::unexpired($this->db()->table('invitation')->where('email', $email)->whereNull('revoked_at')
                ->whereNull('applied_at')->whereNull('invited_by')->whereNull('role')->whereNull('project'))
                ->orderByDesc('id')->first();
            if ($open) {
                $this->db()->table('invitation')->where('id', $open->id)->update(['token_hash' => self::hash($token)]);
                $id = $open->id;
            } else {
                $id = $this->db()->table('invitation')->insertGetId(['email' => $email, 'token_hash' => self::hash($token),
                    'created_at' => now(), 'sent_at' => now()]);
            }
            if (!$open || !$open->ak_invitation)
                $this->attachAuthentik($id, $email);
            return $this->open($token);
        } catch (Throwable $e) {
            report($e);
            return null;
        }
    }

    /**
     * Send (again) an open invitation with a NEW link: the old link stops working, since
     * only one token's hash is kept. Returns false when it is not open or sending failed.
     */
    public function resend(int $id, array $inviter): bool
    {
        $row = $this->db()->table('invitation')->where('id', $id)->whereNull('revoked_at')->first();
        if (!$row)
            return false;
        $token = bin2hex(random_bytes(24));
        $this->db()->table('invitation')->where('id', $id)->update(['token_hash' => self::hash($token)]);
        $this->detachAuthentik($row);
        $this->attachAuthentik($id, $row->email);
        return $this->send($id, $row->email, $token, (string) $row->message, $inviter, self::context($row));
    }

    /**
     * Whether this invitation is a suggestion to answer ONE question (linkToAnswer: its context names
     * the page it lands on), so its sign-up is the short one titled "Answer a question on Databook"
     * (R1). Both the Authentik invitation (attachAuthentik) and the link (open) follow it, so they
     * always agree on the flow.
     */
    private static function isToAnswer(stdClass $row): bool
    {
        return isset(self::context($row)['landing']);
    }

    /** The project an invitation to answer is for (decision 46), or null. */
    private static function context(stdClass $row): ?array
    {
        $c = isset($row->project_context) && is_string($row->project_context) ? json_decode($row->project_context, true) : null;
        return is_array($c) && isset($c['project']) ? $c : null;
    }

    /**
     * Invite the people an addressee is to answer the questions waiting on it (decision 46).
     * $project: {project, site, addressee, waiting (a count), questions: [{number, text, url}]}.
     * An address with no account gets an invitation that names the project; one with an
     * account gets a sign-in link to the same questions, at most once a day per project.
     * Returns the invite() outcomes plus `notified` and `notified_recently`.
     */
    public function inviteToAnswer(array $emails, array $project, array $inviter): array
    {
        $project['questions'] = array_slice(array_values($project['questions'] ?? []), 0, self::MAX_LISTED);
        $out = $this->invite($emails, '', $inviter, null, null, $project) + ['notified' => [], 'notified_recently' => []];
        foreach ($out['has_account'] as $email) {
            if (!Cache::add('answer_notice:' . $project['project'] . ':' . hash('sha256', $email), 1, self::NOTIFY_EVERY)) {
                $out['notified_recently'][] = $email;
                continue;
            }
            try {
                Mail::to($email)->send(new InvitationMail(
                    route('identity.signin', ['return' => self::landing($project['project'])]), '',
                    (string) ($inviter['name'] ?? ''), (string) ($inviter['email'] ?? ''), $project, true,
                    SiteReminders::stopUrl($project['project'], $email)));
                $out['notified'][] = $email;
            } catch (Throwable $e) {
                report($e);
                Cache::forget('answer_notice:' . $project['project'] . ':' . hash('sha256', $email));
                $out['failed'][] = $email;
            }
        }
        $out['has_account'] = [];
        return $out;
    }

    /**
     * A reminder to someone invited to answer who has not joined yet (decision 48): their
     * invitation again, with a NEW link (the old one stops working) and today's questions.
     * False when they hold no open invitation to this project, or sending failed.
     */
    public function remindInvited(string $email, array $project, array $inviter): bool
    {
        if (!$this->db()->getSchemaBuilder()->hasColumn('invitation', 'project'))
            return false;
        $row = $this->db()->table('invitation')->where('email', mb_strtolower($email))->where('project', $project['project'])
            ->whereNull('revoked_at')->whereNull('applied_at')->orderByDesc('id')->first();
        if (!$row)
            return false;
        $project['questions'] = array_slice(array_values($project['questions'] ?? []), 0, self::MAX_LISTED);
        $this->db()->table('invitation')->where('id', $row->id)->update(['project_context' => json_encode($project)]);
        return $this->resend((int) $row->id, $inviter);
    }

    /** A reminder to someone with an account: a sign-in link to the questions waiting (decision 48). */
    public function remindMember(string $email, array $project): bool
    {
        $project['questions'] = array_slice(array_values($project['questions'] ?? []), 0, self::MAX_LISTED);
        try {
            Mail::to($email)->send(new InvitationMail(
                route('identity.signin', ['return' => self::landing($project['project'])]), '', '', '', $project, true,
                SiteReminders::stopUrl($project['project'], $email)));
            return true;
        } catch (Throwable $e) {
            report($e);
            return false;
        }
    }

    /**
     * The sign-up link for someone SUGGESTED to answer one question (docs/QUESTIONS-ANSWER-FLOW-PLAN.md
     * §8 step 3a), sent by RecommendationMail, not by this class: an invitation (no role) that
     * names the project and lands, at the first sign-in, on THAT question ($landing, a path on
     * the site). Null when the address has an account (it signs in instead) or on any failure.
     * Never throws.
     *
     * ⚠ Always its OWN row: never a new token on an open invitation to the address (review 2026-11-20
     *   L2). One row keeps one token's hash, so re-using a row stopped the link in last week's email
     *   (a volunteer invitation, another project's, or an earlier suggestion) and replaced another
     *   project's "invited" state. Each row is applied at the first sign-in (landingOnSignIn marks
     *   every role-less project invitation used; applyOnSignIn spends their Authentik invitations).
     *
     * @return array{id:int, url:string}|null
     */
    public function linkToAnswer(string $email, array $project, string $landing): ?array
    {
        try {
            $email = mb_strtolower(trim($email));
            // An account is a person with a sign-in; one made for a reply address (E1) has none yet.
            if ($this->db()->table('person')->join('identity', 'identity.person_id', '=', 'person.id')
                    ->whereRaw('lower(person.email) = ?', [$email])->exists())
                return null;
            $token = bin2hex(random_bytes(24));
            $context = json_encode($project + ['landing' => $landing]);
            $id = (int) $this->db()->table('invitation')->insertGetId(['email' => $email, 'token_hash' => self::hash($token),
                'created_at' => now(), 'sent_at' => now(), 'project' => $project['project'], 'project_context' => $context]);
            // R1: its own Authentik invitation, on the answer flow ("Answer a question on Databook"),
            // since its context names a landing (isToAnswer).
            $this->attachAuthentik($id, $email);
            return ['id' => $id, 'url' => route('invite.open', ['token' => $token])];
        } catch (Throwable $e) {
            report($e);
            return null;
        }
    }

    /** Where a person invited to answer lands: the questions waiting on them (decision 45). */
    public static function landing(string $project): string
    {
        return \App\Custom\ProjectSites::url(rawurlencode($project), 'questions?waiting=1');
    }

    /**
     * At a sign-in: the newest open invitation to ANSWER for this address not yet used, marked
     * used, and the page it lands on; null when there is none. So only the FIRST sign-in
     * after it lands there. Never throws.
     */
    public function landingOnSignIn(stdClass $person): ?string
    {
        try {
            if (!$this->db()->getSchemaBuilder()->hasColumn('invitation', 'project'))
                return null;
            $row = $this->db()->table('invitation')->where('email', mb_strtolower((string) $person->email))
                ->whereNotNull('project')->whereNull('role')->whereNull('revoked_at')->whereNull('applied_at')
                ->orderByDesc('id')->first();
            if (!$row)
                return null;
            $this->db()->table('invitation')->where('email', mb_strtolower((string) $person->email))
                ->whereNotNull('project')->whereNull('role')->whereNull('applied_at')
                ->update(['applied_at' => now(), 'applied_person_id' => $person->id]);
            // A suggestion to answer ONE question lands on it (linkToAnswer); a site path only. One
            // with several lands on My Questions, as a path (review 2026-11-20 L1).
            $landing = self::context($row)['landing'] ?? null;
            if (is_string($landing) && (str_starts_with($landing, \App\Custom\ProjectSites::url(rawurlencode((string) $row->project), 'questions/'))
                                        || $landing === \App\Http\Controllers\AnswerLink::listPath()))
                return $landing;
            return self::landing((string) $row->project);
        } catch (Throwable $e) {
            report($e);
            return null;
        }
    }

    /**
     * For a project's Questions tab: each address's state, `joined` (has an account),
     * `opened` or `invited` (an open invitation to this project), or '' (neither).
     */
    public function statusFor(array $emails, string $project): array
    {
        $emails = array_values(array_unique(array_map('mb_strtolower', $emails)));
        $out = array_fill_keys($emails, '');
        if (!$emails)
            return $out;
        try {
            $db = $this->db();
            // pluck by an ALIAS: Postgres names an unaliased lower(email) column "lower" (sqlite does not)
            foreach ($db->table('person')->whereIn(DB::raw('lower(email)'), $emails)
                         ->select(DB::raw('lower(email) as email_lc'))->pluck('email_lc') as $e)
                $out[$e] = 'joined';
            if ($db->getSchemaBuilder()->hasColumn('invitation', 'project'))
                foreach ($db->table('invitation')->whereIn('email', $emails)->where('project', $project)
                             ->whereNull('revoked_at')->get(['email', 'clicked_at']) as $r)
                    if ($out[$r->email] === '')
                        $out[$r->email] = $r->clicked_at ? 'opened' : 'invited';
        } catch (Throwable $e) {
            report($e);
        }
        return $out;
    }

    /** Withdraw an invitation: its link stops working. */
    public function revoke(int $id): bool
    {
        $row = $this->db()->table('invitation')->where('id', $id)->whereNull('revoked_at')->first();
        if (!$row)
            return false;
        $this->db()->table('invitation')->where('id', $id)->update(['revoked_at' => now()]);
        $this->detachAuthentik($row);
        return true;
    }

    /**
     * An account deleted (App\Identity\AccountDeletion): the invitations made TO them (to their
     * address, or applied to their account) go, each open one taken off Authentik first. The
     * ones they SENT are the invited people's and stay; `invited_by` keeps only their id.
     */
    public function forgetPerson(int $personId, ?string $email): int
    {
        if (!$this->db()->getSchemaBuilder()->hasTable('invitation'))
            return 0;
        $email = $email !== null ? strtolower(trim($email)) : '';
        $rows = $this->db()->table('invitation')
            ->where(fn ($q) => $q->where('applied_person_id', $personId)->when($email !== '', fn ($w) => $w->orWhere('email', $email)))
            ->get();
        foreach ($rows as $row)
            $this->detachAuthentik($row);
        return $rows->isEmpty() ? 0 : $this->db()->table('invitation')->whereIn('id', $rows->pluck('id')->all())->delete();
    }

    /** Whether this link is a live invitation, recording nothing (InviteLink's GET). */
    public function isOpen(string $token): bool
    {
        return $this->openRow($token) !== null;
    }

    private function openRow(string $token): ?stdClass
    {
        if (!preg_match('/^[0-9a-f]{48}$/', $token))
            return null;
        return $this->db()->table('invitation')->where('token_hash', self::hash($token))->whereNull('revoked_at')->first();
    }

    /**
     * The link was opened: record the first click and return the sign-up URL, or null
     * when the token is unknown or the invitation was withdrawn.
     */
    public function open(string $token): ?string
    {
        $row = $this->openRow($token);
        if (!$row)
            return null;
        if (!$row->clicked_at)
            $this->db()->table('invitation')->where('id', $row->id)->update(['clicked_at' => now()]);
        $signup = (string) config(self::isToAnswer($row) ? 'identity.answer_signup_url' : 'identity.signup_url');
        $ak = $row->ak_invitation ?? null;
        return is_string($ak) && $ak !== '' ? $signup . (str_contains($signup, '?') ? '&' : '?') . 'itoken=' . rawurlencode($ak) : $signup;
    }

    /**
     * At a person's sign-in: grant the role of each open invitation to their address that
     * has not been applied. Never throws (sign-in must not fail on it): a failed grant is
     * recorded on the invitation, shown on /admin/people, and tried again next sign-in.
     * Returns the roles granted.
     */
    public function applyOnSignIn(stdClass $person): array
    {
        $granted = [];
        try {
            if (!$this->db()->getSchemaBuilder()->hasTable('invitation'))
                return [];
            // Their Authentik invitations are spent: delete them (best effort).
            foreach ($this->db()->table('invitation')->where('email', mb_strtolower((string) $person->email))
                         ->whereNotNull('ak_invitation')->get() as $used)
                $this->detachAuthentik($used);
            // ⚠ Only an UNEXPIRED invitation grants (review 2026-11-20 L26): one sent months ago
            // still handed its role to whoever first signed in with that address. It lasts as long
            // as its link does (self::unexpired, AuthentikInvitations::DAYS from the last send);
            // an admin resends to renew it.
            $open = self::unexpired($this->db()->table('invitation')->where('email', mb_strtolower((string) $person->email))
                ->whereNull('revoked_at')->whereNull('applied_at')->whereNotNull('role'))->orderBy('id')->get();
            foreach ($open as $inv) {
                try {
                    // An invitation sent before the access model names a retired role: grant what it
                    // became (Access::successors). A scope-less reviewer's successor is the owner's
                    // choice (D14), so that one is refused, recorded, and shown on /admin/people.
                    $pairs = Access::successors((string) $inv->role, $inv->scope);
                    if ($pairs === null)
                        throw new \RuntimeException("an invitation as {$inv->role} has no automatic successor; grant by hand");
                    $live = People::live($this->db()->table('grants')->where('person_id', (int) $person->id))->get(['role', 'scope']);
                    foreach ($pairs as [$r, $sc])
                        if (!$live->contains(fn ($g) => $g->role === $r && ($g->scope ?: null) === $sc))
                            $this->grants->grant((int) $person->id, $r, $sc, $inv->invited_by ? (int) $inv->invited_by : null,
                                "invitation #{$inv->id}");
                    $this->db()->table('invitation')->where('id', $inv->id)->update(
                        ['applied_at' => now(), 'applied_person_id' => $person->id, 'grant_error' => null]);
                    $granted[] = $inv->role;
                    // D3 (docs/PROJECT-UPDATES-PLAN.md): joining a project that collects subscribers, as
                    // a Member or Manager, gets its updates, as on the Members page. Their sign-in proved
                    // the address. Best effort: a failed subscription never undoes the grant.
                    $project = \App\Custom\WorkspaceProjects::scopeProject($inv->scope);
                    if ($project !== null && isset(\App\Http\Controllers\ProjectMembers::LABELS[$inv->role])
                        && Subscriptions::collects($project)) {
                        try {
                            app(Subscriptions::class)->subscribePerson($person, $project, 'member', ['invitation' => (int) $inv->id]);
                        } catch (Throwable $e) {
                            report($e);
                        }
                    }
                } catch (Throwable $e) {
                    report($e);
                    $this->db()->table('invitation')->where('id', $inv->id)->update(['grant_error' => mb_substr($e->getMessage(), 0, 500)]);
                }
            }
        } catch (Throwable $e) {
            report($e);
        }
        return $granted;
    }

    /**
     * The newest invitations with who sent them and whether the person has joined. Empty
     * when the table does not exist yet (the app deployed before its migration ran): the
     * people page must still render.
     */
    public function recent(int $limit = 100): array
    {
        if (!$this->db()->getSchemaBuilder()->hasTable('invitation'))
            return [];
        $rows = $this->db()->table('invitation as i')
            ->leftJoin('person as by', 'by.id', '=', 'i.invited_by')
            ->orderByDesc('i.created_at')->orderByDesc('i.id')->limit($limit)
            ->get(['i.*', 'by.display_name as invited_by_name']);
        $joined = $rows->isEmpty() ? [] : $this->db()->table('person')
            ->whereIn(DB::raw('lower(email)'), $rows->pluck('email')->all())
            ->select('created_at', DB::raw('lower(email) as email_lc'))
            ->pluck('created_at', 'email_lc')->all();
        return $rows->map(function ($r) use ($joined) {
            $r->joined_at = $joined[$r->email] ?? null;
            $r->status = $r->joined_at ? 'joined'
                : ($r->revoked_at ? 'withdrawn'
                : ($r->send_error && !$r->sent_at ? 'not sent'
                : ($r->clicked_at ? 'opened' : 'sent')));
            return $r;
        })->all();
    }

    /** Make the Authentik invitation behind one; never throws (ak_error says why not). */
    private function attachAuthentik(int $id, string $email): void
    {
        try {
            $row = $this->db()->table('invitation')->where('id', $id)->first();
            $pk = $this->ak->create($email, $id, $row && self::isToAnswer($row)
                ? AuthentikInvitations::ANSWER_FLOW_SLUG : AuthentikInvitations::FLOW_SLUG);
            $this->db()->table('invitation')->where('id', $id)->update(['ak_invitation' => $pk, 'ak_error' => null]);
        } catch (Throwable $e) {
            report($e);
            try {
                $this->db()->table('invitation')->where('id', $id)->update(['ak_invitation' => null, 'ak_error' => mb_substr($e->getMessage(), 0, 300)]);
            } catch (Throwable) {
            }
        }
    }

    /** Delete the Authentik invitation behind one, if any; never throws. */
    private function detachAuthentik(stdClass $row): void
    {
        $pk = $row->ak_invitation ?? null;
        if (!is_string($pk) || $pk === '')
            return;
        try {
            $this->ak->delete($pk);
            $this->db()->table('invitation')->where('id', $row->id)->update(['ak_invitation' => null]);
        } catch (Throwable $e) {
            report($e);
        }
    }

    /** Send one invitation email; record the outcome on the row. */
    private function send(int $id, string $email, string $token, string $message, array $inviter, ?array $project = null): bool
    {
        try {
            Mail::to($email)->send(new InvitationMail(
                route('invite.open', ['token' => $token]), $message,
                (string) ($inviter['name'] ?? ''), (string) ($inviter['email'] ?? ''), $project, false,
                $project !== null ? SiteReminders::stopUrl($project['project'], $email) : null));
            $this->db()->table('invitation')->where('id', $id)->update([
                'sent_at' => now(), 'send_error' => null, 'send_count' => DB::raw('send_count + 1')]);
            return true;
        } catch (Throwable $e) {
            report($e);
            $this->db()->table('invitation')->where('id', $id)->update(['send_error' => mb_substr($e->getMessage(), 0, 500)]);
            return false;
        }
    }
}
