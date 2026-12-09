<?php

namespace App\Identity;

use App\Custom\WorkspaceProjects;
use Illuminate\Support\Facades\DB;
use RuntimeException;

/**
 * How a signed-in person becomes a project's MEMBER (docs/ACCESS-MODEL-PLAN.md D5, D7): each
 * project's Project admins choose its policy (D18), and subscribing (its updates) stays one
 * click whatever the policy (App\Identity\Subscriptions, never a grant).
 *
 *   open     "Join as a member" makes a `member` grant at once: the ONE self-service grant
 *            (always `member`, always of that project; IdentityTest's invariant names it);
 *   request  "Ask to join" files a project_join_request, which a Manager or Project admin
 *            approves (a `member` grant) or declines; the default;
 *   invite   only a Project admin's invitation (the Members page) makes a Member.
 *
 * Joining accepts the contributor release (VolunteerRelease), recorded by its VERSION.
 * Every grant is written by App\Identity\Grants.
 */
class ProjectMembership
{
    public const POLICIES = ['open', 'request', 'invite'];
    public const DEFAULT = 'request';

    public function __construct(private Grants $grants)
    {
    }

    private static function db()
    {
        return DB::connection('accounts');
    }

    public static function policy(string $project): string
    {
        try {
            $p = self::db()->table('project_membership')->where('project', $project)->value('policy');
        } catch (\Throwable $e) {
            return self::DEFAULT;          // before the migration: the safe default, never open
        }
        return in_array($p, self::POLICIES, true) ? $p : self::DEFAULT;
    }

    public static function setPolicy(string $project, string $policy, int $by): void
    {
        if (!WorkspaceProjects::isProject($project))
            throw new RuntimeException("there is no project called $project");
        if (!in_array($policy, self::POLICIES, true))
            throw new RuntimeException('choose open, request or invite');
        self::db()->table('project_membership')->updateOrInsert(['project' => $project],
            ['policy' => $policy, 'set_by' => $by, 'set_at' => now()]);
    }

    /** The person's open request to join this project, or null. */
    public static function openRequest(int $personId, string $project): ?object
    {
        try {
            return self::db()->table('project_join_request')->where('project', $project)
                ->where('person_id', $personId)->whereNull('outcome')->first();
        } catch (\Throwable $e) {
            return null;
        }
    }

    /** A project's open requests, oldest first, with each person's name. */
    public static function requests(string $project): array
    {
        try {
            return self::db()->table('project_join_request as r')->join('person as p', 'p.id', '=', 'r.person_id')
                ->where('r.project', $project)->whereNull('r.outcome')->whereNull('p.disabled_at')
                ->orderBy('r.id')->get(['r.id', 'r.person_id', 'r.note', 'r.requested_at', 'p.display_name', 'p.email'])->all();
        } catch (\Throwable $e) {
            return [];
        }
    }

    /**
     * A signed-in person asks to become a Member. Returns 'member' (joined at once: open),
     * 'requested' (waiting for a Manager), 'already' (a Member already, or a request waits).
     * Throws when the project is invite-only or the release was not accepted.
     */
    public function join(array $me, string $project, bool $acceptsRelease, string $note = ''): string
    {
        if (!WorkspaceProjects::isProject($project))
            throw new RuntimeException("there is no project called $project");
        if (WorkspaceProjects::member($me, $project) || self::openRequest((int) $me['id'], $project))
            return 'already';
        if (!$acceptsRelease)
            throw new RuntimeException('accept the contributor release to join');
        $policy = self::policy($project);
        if ($policy === 'invite')
            throw new RuntimeException('this project takes new members by invitation only');
        if ($policy === 'open') {
            $this->grants->grant((int) $me['id'], 'member', WorkspaceProjects::SCOPE_PREFIX . $project, null,
                'joined (open membership); release ' . VolunteerRelease::VERSION);
            return 'member';
        }
        self::db()->table('project_join_request')->insert(['project' => $project, 'person_id' => (int) $me['id'],
            'release_version' => VolunteerRelease::VERSION, 'note' => mb_substr(trim($note), 0, 1000) ?: null,
            'requested_at' => now()]);
        return 'requested';
    }

    /** A Manager or Project admin decides a request: approve makes a `member` grant. */
    public function decide(int $requestId, string $project, bool $approve, int $by): object
    {
        $r = self::db()->table('project_join_request')->where('id', $requestId)->where('project', $project)
            ->whereNull('outcome')->first();
        if (!$r)
            throw new RuntimeException('no open request with that id in this project');
        if ($approve && !People::live(self::db()->table('grants')->where('person_id', $r->person_id)
                ->where('role', 'member')->where('scope', WorkspaceProjects::SCOPE_PREFIX . $project))->exists())
            $this->grants->grant((int) $r->person_id, 'member', WorkspaceProjects::SCOPE_PREFIX . $project, $by,
                "join request #{$r->id}; release {$r->release_version}");
        self::db()->table('project_join_request')->where('id', $requestId)->update(
            ['outcome' => $approve ? 'approved' : 'declined', 'decided_by' => $by, 'decided_at' => now()]);
        return $r;
    }

    /** An account deleted (App\Identity\AccountDeletion): their requests to join a project, open or decided, go. */
    public static function forgetPerson(int $personId): void
    {
        if (DB::connection('accounts')->getSchemaBuilder()->hasTable('project_join_request'))
            self::db()->table('project_join_request')->where('person_id', $personId)->delete();
    }
}
