<?php

namespace App\Identity;

use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use stdClass;
use Throwable;

/**
 * Email subscriptions: the Databook newsletter and each project's updates
 * (docs/PROJECT-UPDATES-PLAN.md, owner 2026-11-01/02). THE ONE OWNER of `email_subscription`
 * (accounts): every signup, confirmation, unsubscribe and count goes through here, and so
 * does every push to the Sarapis Resend account (App\Custom\ResendContacts).
 *
 * The rules, each from the owner's decisions (the plan's §2):
 * ⚠ D1: a subscription is its own record, NOT a grant. Nothing reads it to decide access.
 * ⚠ D6: subscribing to a project also subscribes the address to the Databook list, and every
 *   row records where the person came from. The `databook` row keeps its FIRST source.
 * ⚠ D9: a signup from a form proves nothing until its owner clicks the emailed link (or signs
 *   in, which proves the same inbox). A signed-in person's own address needs no email.
 * ⚠ Unsubscribing from one list never ends another; "stop all" ends every row of the address.
 * ⚠ The address is private: never logged (row ids only), never flashed, never on a page but
 *   its owner's. The confirm token is stored hashed; the stop link is an HMAC of the row id.
 */
class Subscriptions
{
    public const DATABOOK = 'databook';
    /**
     * "Databook Updates" (owner, 2026-11-15): every Databook ACCOUNT HOLDER is on it, and may stop
     * it. Its own list, apart from the newsletter (`databook`) and the projects': joined at sign-in
     * (onAccount), never by a form, so a person made for a reply address (People::forReplyAddress,
     * no sign-in) is on it only once they sign in. A follower's account (made_by 'follow') joins
     * when its follow is confirmed, source `follower` (onFollowAccount; owner 2026-11-25). In Resend it is its own segment and topic,
     * switched on by its own key (ResendContacts::enabledFor), never the newsletter's.
     */
    public const UPDATES = 'databook-updates';
    /** A confirmation link works this long. */
    public const CONFIRM_DAYS = 7;
    /** How a row was ended when Resend said the address must not be mailed (ResendWebhook). */
    public const UNDELIVERABLE = ['bounce', 'complaint'];
    /** Signups from forms: per address, per network and site-wide, in [seconds, max]. */
    public const LIMITS = ['email' => [3600, 3], 'ip' => [3600, 10], 'site' => [86400, 500]];

    public function __construct(private ?\App\Custom\ResendContacts $resend = null)
    {
        $this->resend ??= app(\App\Custom\ResendContacts::class);
    }

    private function db()
    {
        return DB::connection('accounts');
    }

    public static function projectList(string $project): string
    {
        return 'project:' . $project;
    }

    /** The project a list is for, or null for the Databook list. */
    public static function projectOf(string $list): ?string
    {
        return str_starts_with($list, 'project:') ? substr($list, 8) : null;
    }

    /** A lower-cased address, or null when it is not one. */
    public static function clean(?string $email): ?string
    {
        $e = mb_strtolower(trim((string) $email));
        return $e !== '' && mb_strlen($e) <= 320 && filter_var($e, FILTER_VALIDATE_EMAIL) ? $e : null;
    }

    /** "Digital Services'" or "Civil Service Reform's": a name's possessive. */
    public static function possessive(string $name): string
    {
        return $name . (str_ends_with($name, 's') ? '\'' : '\'s');
    }

    public static function sig(int $id): string
    {
        return substr(hash_hmac('sha256', 'email-subscription:' . $id, (string) config('app.key')), 0, 32);
    }

    public static function stopUrl(int $id): string
    {
        return route('updates.stop', ['id' => $id, 'sig' => self::sig($id)]);
    }

    /**
     * Which limit a form signup would break ('email', 'ip', 'site'), counting this one, or null.
     * Counted by a hash of the address and network, never the address itself.
     */
    public function overLimit(string $email, string $ip): ?string
    {
        $keys = ['email' => hash('sha256', 'sub-e:' . $email), 'ip' => hash('sha256', 'sub-i:' . $ip), 'site' => 'all'];
        foreach (self::LIMITS as $kind => [$window, $max]) {
            $k = 'subscriptions:limit:' . $kind . ':' . $keys[$kind];
            Cache::add($k, 0, $window);
            if (Cache::increment($k) > $max)
                return $kind;
        }
        return null;
    }

    /**
     * A signup from a form (the project's "Keep me updated", the footer): the rows wait for
     * their owner's click. Returns the token for the emailed link, or null when there is
     * nothing to confirm (the address already gets every list asked for); the form says the
     * same "check your email" either way, so it never tells who is on a list.
     *
     * @param string|null $project null: the Databook list alone (the footer)
     */
    public function request(?string $project, string $email, string $source, array $detail = []): ?string
    {
        // An address Resend bounced or that complained is never asked again by a form, so no
        // confirmation goes to it (review 2026-11-20 M5); its owner can still subscribe signed in.
        if ($this->undeliverable($email))
            return null;
        $lists = $project !== null ? [self::projectList($project), self::DATABOOK] : [self::DATABOOK];
        $rows = $this->db()->table('email_subscription')->where('email', $email)->whereIn('list', $lists)->get()->keyBy('list');
        $first = $lists[0];
        $live = fn ($r) => $r && $r->subscribed_at && !$r->unsubscribed_at;
        if ($live($rows[$first] ?? null) && ($project === null || $live($rows[self::DATABOOK] ?? null)))
            return null;
        $token = bin2hex(random_bytes(24));
        foreach ($lists as $list) {
            $r = $rows[$list] ?? null;
            if ($live($r))
                continue;
            // The token's hash is on the list asked for; confirming it confirms the rest (confirm()).
            $hash = $list === $first ? hash('sha256', $token) : null;
            if ($r)
                $this->db()->table('email_subscription')->where('id', $r->id)->update(['confirm_hash' => $hash, 'requested_at' => now()]);
            else
                $this->db()->table('email_subscription')->insert([
                    'list' => $list, 'email' => $email, 'source' => $source,
                    'source_detail' => $detail ? json_encode($detail) : null,
                    'confirm_hash' => $hash, 'created_at' => now(), 'requested_at' => now()]);
        }
        return $token;
    }

    /**
     * The emailed link was followed: the rows of that signup are confirmed and subscribed.
     * Returns the list asked for and its address, or null for an unknown or expired link.
     */
    public function confirm(string $token): ?array
    {
        if (!preg_match('/^[0-9a-f]{48}$/', $token))
            return null;
        $row = $this->db()->table('email_subscription')->where('confirm_hash', hash('sha256', $token))->first();
        if (!$row || !$row->requested_at || now()->subDays(self::CONFIRM_DAYS)->gt($row->requested_at))
            return null;
        $person = $this->db()->table('person')->whereRaw('lower(email) = ?', [$row->email])->value('id');
        $this->confirmPending($row->email, $person, true);
        return ['list' => $row->list, 'email' => $row->email, 'person_id' => $person];
    }

    /**
     * Confirm the address's waiting signups (requested in the last CONFIRM_DAYS): its owner
     * clicked one of their links, or signed in. Each is pushed to Resend.
     *
     * ⚠ Only the CLICK re-subscribes a row its owner ended (review 2026-11-20 M5): anyone can type
     *   an address into "Keep me updated", and a sign-in for another reason is not the owner
     *   asking for that list again. At sign-in an ended row stays ended.
     */
    private function confirmPending(string $email, ?int $personId, bool $clicked): array
    {
        $rows = $this->db()->table('email_subscription')->where('email', $email)
            ->where('requested_at', '>=', now()->subDays(self::CONFIRM_DAYS))
            ->when(!$clicked, fn ($q) => $q->whereNull('unsubscribed_at'))->get();
        foreach ($rows as $r)
            $this->db()->table('email_subscription')->where('id', $r->id)->update([
                'confirmed_at' => now(), 'subscribed_at' => now(), 'unsubscribed_at' => null, 'unsubscribe_via' => null,
                'confirm_hash' => null, 'requested_at' => null, 'person_id' => $personId ?? $r->person_id]);
        $this->push($rows->pluck('id')->all());
        $this->syncFollows($rows->pluck('id')->all());
        return $rows->all();
    }

    /**
     * A signed-in person subscribes their own address (one click, D9: their sign-in proved
     * it), or is subscribed as a project's new Member (D3, source 'member'). A project
     * subscription also subscribes them to the Databook list (D6).
     *
     * ⚠ Only the person's own click re-subscribes a row that ended (review 2026-11-20 M5). Being
     *   made a Member (`member`, by a manager or an accepted invitation) never undoes their
     *   unsubscribe, a bounce or a complaint: such a row is left ended; a row never ended is joined.
     */
    public function subscribePerson(stdClass|array $person, ?string $project, string $source, array $detail = []): void
    {
        $person = (object) $person;
        $email = self::clean($person->email ?? null);
        if ($email === null)
            return;
        $theirClick = $source !== 'member';
        if (!$theirClick && $this->undeliverable($email))
            return;
        $lists = $project !== null ? [self::projectList($project), self::DATABOOK] : [self::DATABOOK];
        $ids = [];
        foreach ($lists as $list) {
            $r = $this->db()->table('email_subscription')->where('list', $list)->where('email', $email)->first();
            if ($r && $r->unsubscribed_at && !$theirClick)
                continue;
            $on = ['confirmed_at' => $r->confirmed_at ?? now(), 'subscribed_at' => now(), 'unsubscribed_at' => null,
                   'unsubscribe_via' => null, 'confirm_hash' => null, 'requested_at' => null, 'person_id' => $person->id ?? null];
            if ($r) {
                if ($r->subscribed_at && !$r->unsubscribed_at && $r->person_id)
                    continue;
                $this->db()->table('email_subscription')->where('id', $r->id)->update($on);
                $ids[] = $r->id;
            } else {
                $ids[] = $this->db()->table('email_subscription')->insertGetId(['list' => $list, 'email' => $email,
                    'source' => $source, 'source_detail' => $detail ? json_encode($detail) : null, 'created_at' => now()] + $on);
            }
        }
        $this->push($ids);
        // Phase 4: the project row is the signup, the follow delivers it. A row already live (skipped
        // above) still gets its follow: the grant leaves an active one as it is.
        if ($project !== null)
            $this->syncFollows($this->db()->table('email_subscription')->where('list', self::projectList($project))
                ->where('email', $email)->pluck('id')->all());
    }

    /**
     * Phase 4 (docs/TASKS-PLAN.md §4; owner, 2026-12-03): a project's updates are a `project` FOLLOW. A
     * subscription row stays the record of the signup (its form, its confirm email, D3, D6, its stop link);
     * every change to a project row is carried to the follow store here, one way: a live row has a follow
     * (granted, confirmed: the row's address is proved), an ended row's follow is stopped. Posts then go
     * out in the daily follow email, never as ProjectPostMail. Best effort and never throws: a failure is
     * reported, and `follows:project-subscriptions` (the migration, re-runnable) repairs it.
     */
    public function syncFollows(array $ids): array
    {
        $out = ['granted' => 0, 'stopped' => 0, 'failed' => 0];
        if (!$ids)
            return $out;
        foreach ($this->db()->table('email_subscription')->whereIn('id', $ids)->where('list', 'like', 'project:%')->get() as $r) {
            $project = self::projectOf((string) $r->list);
            $live = $r->subscribed_at && !$r->unsubscribed_at;
            try {
                [$st, $body] = $live
                    ? \App\Custom\DatabookAPI::adminReq('/restricted/follows/project-grant', 'post', ['project' => $project,
                        'email' => (string) $r->email, 'person_id' => $r->person_id ? (int) $r->person_id : null, 'delivery' => 'digest'], 10)
                    : \App\Custom\DatabookAPI::adminReq('/restricted/follows/project-stop', 'post', ['project' => $project,
                        'email' => (string) $r->email], 10);
                // 404: a private or unknown project, which is never followed: nothing to carry.
                if ($st === 200)
                    $out[$live ? 'granted' : 'stopped'] += (int) ($live ? !empty($body['made']) : ($body['stopped'] ?? 0));
                elseif ($st !== 404) {
                    $out['failed']++;
                    report(new \RuntimeException("[subscriptions] project follow sync for row {$r->id}: HTTP $st"));
                }
            } catch (Throwable $e) {
                $out['failed']++;
                report($e);
            }
        }
        return $out;
    }

    /**
     * An account holder joins Databook Updates (UPDATES): at each sign-in (App\Http\Controllers\
     * Identity::callback) and from `subscriptions:account-holders`. ONCE per address: a row that
     * exists, stopped or not, is left as it is, so stopping it is never undone by signing in again.
     * Only for a person with a sign-in (an identity row) who is not disabled. Never throws.
     */
    public function onAccount(stdClass $person): void
    {
        $this->joinUpdates($person, 'account', true);
    }

    /**
     * A follower's account joins Databook Updates (owner, 2026-11-25: "add them to the newsletter and
     * mark them as a source:follower"): when a follow by email is confirmed (Follow::confirmPost) and
     * for the followers made accounts afterwards (follows:make-accounts). Their confirm proved the
     * inbox, so no sign-in is needed; the row's source is `follower`, which Resend shows as the
     * contact property `databook_updates_source`. Once per address, as onAccount: a row that
     * exists, stopped or not, is left as it is. Never throws.
     */
    public function onFollowAccount(stdClass $person): void
    {
        $this->joinUpdates($person, self::FOLLOWER, false);
    }

    /** Where a Databook Updates row came from when a confirmed follow made (or found) the account. */
    public const FOLLOWER = 'follower';

    private function joinUpdates(stdClass $person, string $source, bool $needsSignIn): void
    {
        try {
            if (!$this->db()->getSchemaBuilder()->hasTable('email_subscription'))
                return;
            $email = self::clean($person->email ?? null);
            if ($email === null || ($person->disabled_at ?? null) !== null
                || ($needsSignIn && !$this->db()->table('identity')->where('person_id', $person->id)->exists()))
                return;
            if ($this->db()->table('email_subscription')->where('list', self::UPDATES)->where('email', $email)->exists())
                return;
            $id = $this->db()->table('email_subscription')->insertGetId(['list' => self::UPDATES, 'email' => $email,
                'source' => $source, 'person_id' => $person->id, 'created_at' => now(), 'confirmed_at' => now(),
                'subscribed_at' => now()]);
            $this->push([$id]);
        } catch (Throwable $e) {
            report($e);
        }
    }

    /**
     * At sign-in (App\Http\Controllers\Identity::callback): the inbox is proved, so this
     * address's waiting signups are confirmed, and its rows learn whose they are. Never throws.
     * Returns where to land: the project site of a signup confirmed in the last hour, if any.
     */
    public function onSignIn(stdClass $person): ?string
    {
        try {
            if (!$this->db()->getSchemaBuilder()->hasTable('email_subscription'))
                return null;
            $email = self::clean($person->email ?? null);
            if ($email === null)
                return null;
            $this->db()->table('email_subscription')->where('email', $email)->whereNull('person_id')->update(['person_id' => $person->id]);
            $this->confirmPending($email, (int) $person->id, false);
            $recent = $this->db()->table('email_subscription')->where('email', $email)->where('list', 'like', 'project:%')
                ->where('confirmed_at', '>=', now()->subHour())->orderByDesc('confirmed_at')->value('list');
            return $recent ? route('project-site', ['project' => self::projectOf($recent)]) : null;
        } catch (Throwable $e) {
            report($e);
            return null;
        }
    }

    /** The row a stop link names, if its signature is right. */
    public function byStopLink(int $id, string $sig): ?stdClass
    {
        if (!hash_equals(self::sig($id), $sig))
            return null;
        return $this->db()->table('email_subscription')->where('id', $id)->first();
    }

    /** End one row (an email's stop link, or the person's settings). */
    public function stop(int $id, string $via): void
    {
        $this->db()->table('email_subscription')->where('id', $id)->whereNull('unsubscribed_at')
            ->update(['unsubscribed_at' => now(), 'unsubscribe_via' => $via, 'confirm_hash' => null, 'requested_at' => null]);
        $this->push([$id]);
        $this->syncFollows([$id]);
    }

    /**
     * Whether Resend said this address must not be mailed: a row ended by a bounce or a complaint
     * (stopAddress) still stands. Asked before a form's confirmation or a Member's join (review
     * 2026-11-20 M5). A complaint ended before 2026-11-20 reads 'resend', like a topic opted out on
     * Resend's page, and is not counted here: its re-signup still needs its owner's click.
     */
    public function undeliverable(string $email): bool
    {
        return $this->db()->table('email_subscription')->where('email', $email)->whereNotNull('unsubscribed_at')
            ->whereIn('unsubscribe_via', self::UNDELIVERABLE)->exists();
    }

    /** Resend said this address is gone (unsubscribed everywhere, bounced, complained): end every row. */
    public function stopAddress(string $email, string $via): int
    {
        $ids = $this->db()->table('email_subscription')->where('email', $email)->whereNull('unsubscribed_at')
            ->whereNotNull('subscribed_at')->pluck('id')->all();
        if ($ids)
            $this->db()->table('email_subscription')->whereIn('id', $ids)
                ->update(['unsubscribed_at' => now(), 'unsubscribe_via' => $via, 'confirm_hash' => null]);
        $this->syncFollows($ids);
        return count($ids);
    }

    /**
     * An account deleted (App\Identity\AccountDeletion): every row of theirs, by person or by their
     * address. Each live one is ended first and pushed, so Resend stops mailing it, then the rows go,
     * address and all. ⚠ A row whose push FAILED (now or before) stays, ended: it is what the nightly reconcile
     * (subscriptions:reconcile, rows with a sync_error) retries the unsubscribe from, and deleting it
     * would leave Resend mailing the address with nothing here to stop it. Returns how many went.
     */
    public function forgetPerson(int $personId, ?string $email): int
    {
        if (!$this->db()->getSchemaBuilder()->hasTable('email_subscription'))
            return 0;
        $email = self::clean($email);
        $rows = fn () => $this->db()->table('email_subscription')
            ->where(fn ($q) => $q->where('person_id', $personId)->when($email, fn ($w) => $w->orWhere('email', $email)));
        $live = $rows()->whereNotNull('subscribed_at')->whereNull('unsubscribed_at')->pluck('id')->all();
        if ($live) {
            $this->db()->table('email_subscription')->whereIn('id', $live)
                ->update(['unsubscribed_at' => now(), 'unsubscribe_via' => 'deleted', 'confirm_hash' => null, 'requested_at' => null]);
            $this->push($live);
        }
        return $rows()->whereNull('sync_error')->delete();
    }

    /** A person's rows, for their Email settings: by person, or by their address. */
    public function forPerson(array $me): array
    {
        $email = self::clean($me['email'] ?? null);
        // Before the table exists (a stack whose migration has not run), a person has none.
        if (!$this->db()->getSchemaBuilder()->hasTable('email_subscription'))
            return [];
        return $this->db()->table('email_subscription')
            ->where(fn ($q) => $q->where('person_id', $me['id'] ?? 0)->when($email, fn ($w) => $w->orWhere('email', $email)))
            ->whereNotNull('subscribed_at')->orderByRaw("list = 'databook' DESC")->orderBy('list')->get()->all();
    }

    /** The person's own row on one list, switched on or off from their settings. */
    public function setForPerson(array $me, string $list, bool $on): bool
    {
        $row = collect($this->forPerson($me))->firstWhere('list', $list);
        if (!$row)
            return false;
        if ($on) {
            $this->db()->table('email_subscription')->where('id', $row->id)
                ->update(['unsubscribed_at' => null, 'unsubscribe_via' => null, 'subscribed_at' => now(), 'person_id' => $me['id'] ?? $row->person_id]);
            $this->push([$row->id]);
            $this->syncFollows([$row->id]);
        } else {
            $this->stop($row->id, 'settings');
        }
        return true;
    }

    /**
     * Whether a project's site collects subscribers (Settings › Updates), as the public sees it:
     * then a person who joins it as a Member or Manager gets its updates (D3), whether added on
     * the Members page or by an invitation they accept on first sign-in.
     */
    public static function collects(string $project): bool
    {
        // once(): one fetch per project per request, never a process-wide static (a queue worker
        // or a test run would keep the first answer for good).
        return once(function () use ($project) {
            $site = \App\Custom\DatabookAPI::reqOCE('/project-sites/' . rawurlencode($project), 5);
            return is_array($site) && isset($site['manifest']) && \App\Http\Controllers\ProjectSite::updatesOn($site)['subscribe'];
        });
    }

    /** Whether this person's address gets a project's updates. */
    public function isSubscribed(?array $me, string $project): bool
    {
        if (!$me)
            return false;
        return collect($this->forPerson($me))->contains(fn ($r) => $r->list === self::projectList($project) && !$r->unsubscribed_at);
    }

    /** A list's counts for its project admins: never an address (D5). */
    public function counts(string $list): array
    {
        if (!$this->db()->getSchemaBuilder()->hasTable('email_subscription'))
            return ['subscribed' => 0, 'waiting' => 0, 'stopped' => 0, 'last_30_days' => 0];
        $rows = $this->db()->table('email_subscription')->where('list', $list);
        return [
            'subscribed' => (clone $rows)->whereNotNull('subscribed_at')->whereNull('unsubscribed_at')->count(),
            'waiting' => (clone $rows)->where('requested_at', '>=', now()->subDays(self::CONFIRM_DAYS))->count(),
            'stopped' => (clone $rows)->whereNotNull('unsubscribed_at')->count(),
            'last_30_days' => (clone $rows)->whereNotNull('subscribed_at')->whereNull('unsubscribed_at')
                ->where('subscribed_at', '>=', now()->subDays(30))->count(),
        ];
    }

    /** Who a post goes to: every live row of the list, [id, email]. */
    public function recipients(string $list): array
    {
        return $this->db()->table('email_subscription')->where('list', $list)->whereNotNull('subscribed_at')
            ->whereNull('unsubscribed_at')->orderBy('id')->get(['id', 'email'])->all();
    }

    /** Row ids held by deferPushes() until the response has gone; null while pushing at once. */
    private ?array $deferred = null;

    /**
     * From now on this instance's pushes wait until the response has been sent (the app's
     * `terminating` step, after php-fpm has finished the request): sign-in calls Resend, which
     * under 429s retries for up to ~30s a call, and a person must not wait on it (review
     * 2026-11-20 L9). A push that then fails is the row's sync_error, repaired by the nightly
     * reconcile, as before. Never throws.
     */
    public function deferPushes(): void
    {
        if ($this->deferred !== null)
            return;
        $this->deferred = [];
        app()->terminating(function () {
            $ids = array_values(array_unique($this->deferred ?? []));
            $this->deferred = null;
            try {
                $this->push($ids);
            } catch (Throwable $e) {
                report($e);
            }
        });
    }

    /**
     * Push rows to Resend; best effort, never throws (the nightly reconcile repairs a miss). A row
     * goes only when ITS list's sync is on (ResendContacts::enabledFor): Databook Updates has its
     * own switch, so turning it on never pushes the newsletter's or a project's rows.
     */
    public function push(array $ids): void
    {
        if (!$ids)
            return;
        if ($this->deferred !== null) {
            array_push($this->deferred, ...$ids);
            return;
        }
        foreach ($this->db()->table('email_subscription')->whereIn('id', $ids)->get() as $r) {
            if (!$this->resend->enabledFor($r->list))
                continue;
            try {
                $this->resend->sync($r, $this->topicFor($r->list));
                $this->db()->table('email_subscription')->where('id', $r->id)->update(['synced_at' => now(), 'sync_error' => null]);
            } catch (Throwable $e) {
                report($e);
                $this->db()->table('email_subscription')->where('id', $r->id)->update(['sync_error' => mb_substr($e->getMessage(), 0, 300)]);
            }
        }
    }

    /** A list's Resend topic id, made on first use and kept in email_list. */
    public function topicFor(string $list): ?string
    {
        $id = $this->db()->table('email_list')->where('list', $list)->value('resend_topic_id');
        if ($id)
            return $id;
        $id = $this->resend->makeTopic($list, $list === self::DATABOOK ? 'Databook newsletter' : ($list === self::UPDATES ? 'Databook Updates'
            : (\App\Custom\WorkspaceProjects::labels()[self::projectOf($list)] ?? self::projectOf($list)) . ' updates'));
        if ($id)
            $this->db()->table('email_list')->updateOrInsert(['list' => $list], ['resend_topic_id' => $id, 'updated_at' => now()]);
        return $id;
    }

    public function exportAllowed(string $list): bool
    {
        if (!$this->db()->getSchemaBuilder()->hasTable('email_list'))
            return false;
        return (bool) $this->db()->table('email_list')->where('list', $list)->value('export_allowed');
    }

    public function setExportAllowed(string $list, bool $on): void
    {
        $this->db()->table('email_list')->updateOrInsert(['list' => $list], ['export_allowed' => $on, 'updated_at' => now()]);
    }
}
