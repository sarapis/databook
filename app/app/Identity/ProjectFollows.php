<?php

namespace App\Identity;

use App\Custom\DatabookAPI;
use App\Custom\WorkspaceProjects;
use Illuminate\Support\Facades\DB;
use Throwable;

/**
 * A Member follows their project (owner, 2026-12-04: "always in your feed while you're a member"). Every
 * project grant (member, manager, project-admin) makes the person's `project` follow, and the revocation of
 * their LAST grant on that project ends it. Called only by Grants (the one place a grant is made or revoked)
 * and by `follows:project-members` (the backfill). The follow store is the api's: this asks
 * /restricted/follows/project-grant (via=member) and /restricted/follows/project-leave, never writes it.
 *
 * ⚠ Who is a Member is decided ONLY by App\Identity\Access (projectsAt(1): by grant; an admin's reach over
 *   every project is not membership and makes no follow).
 * ⚠ A private project is never followed (the follow store is PUBLIC ONLY and fails closed: the api answers
 *   404 and nothing is made); its Members get no follow and no error.
 * ⚠ Only the follow membership made ends when membership does: a follow the person made themselves, or a
 *   project subscription's, is theirs and stays (the api keeps them apart by `follow.via`).
 * ⚠ Best effort, never throws: a follow that could not be made never undoes a grant or a revocation; it is
 *   reported, and the backfill repairs it.
 */
class ProjectFollows
{
    /** The projects a person is a Member of (any level), by their live grants. */
    public static function projectsOf(int $personId): array
    {
        $grants = People::live(DB::connection('accounts')->table('grants')->where('person_id', $personId))
            ->get(['role', 'scope'])->map(fn ($g) => ['role' => $g->role, 'scope' => $g->scope])->all();
        return Access::of($grants)->projectsAt(1);
    }

    /** The project a grant reaches, or null (a site level, a single queue, pro). */
    public static function projectOfGrant(string $role, ?string $scope): ?string
    {
        if ($role === 'vendor-review')
            return WorkspaceProjects::projectOf('vendor-hq');
        return in_array($role, array_merge(Access::PROJECT_ROLES, Access::LEGACY_ROLES), true)
            ? WorkspaceProjects::scopeProject($scope) : null;
    }

    /** After a grant was written: follow its project if the person is now a Member of it. */
    public function afterGrant(int $personId, string $role, ?string $scope): void
    {
        $project = self::projectOfGrant($role, $scope);
        if ($project === null)
            return;
        try {
            if (in_array($project, self::projectsOf($personId), true))
                $this->follow($personId, $project);
        } catch (Throwable $e) {
            report($e);
        }
    }

    /** After a grant was revoked: end the membership follow if it was their last grant on the project. */
    public function afterRevoke(int $personId, string $role, ?string $scope): void
    {
        $project = self::projectOfGrant($role, $scope);
        if ($project === null)
            return;
        try {
            if (!in_array($project, self::projectsOf($personId), true))
                $this->leave($personId, $project);
        } catch (Throwable $e) {
            report($e);
        }
    }

    /**
     * Make the person's membership follow of one project. Returns what happened: `made`, `had` (an active
     * follow of it already, theirs or membership's, left as it is), `kept_stop` (their own stop stands: a
     * stopped subscription to it, a stopped follow of it, or Stop all), `private` (not followable), `no_address`, `failed`.
     */
    public function follow(int $personId, string $project): string
    {
        $email = Subscriptions::clean(DB::connection('accounts')->table('person')->where('id', $personId)
            ->whereNull('disabled_at')->value('email'));
        if ($email === null)
            return 'no_address';
        // Their own stop of the project's updates (a subscription row they, a bounce or a complaint ended) holds
        // (review 2026-12-04 H1): the follow store forgot that address when the follow was stopped, so only this
        // row still says it. The api checks its own side (fl.KEPT_STOP_SQL: a stopped follow of theirs, Stop all).
        if (self::subscriptionStopped($email, $project))
            return 'kept_stop';
        try {
            [$st, $body] = DatabookAPI::adminReq('/restricted/follows/project-grant', 'post', ['project' => $project,
                'email' => $email, 'person_id' => $personId, 'delivery' => 'digest', 'via' => 'member'], 10);
        } catch (Throwable $e) {
            report($e);
            return 'failed';
        }
        if ($st === 404)
            return 'private';
        if ($st !== 200) {
            report(new \RuntimeException("[project-follows] membership follow of $project for person:$personId: HTTP $st"));
            return 'failed';
        }
        return !empty($body['made']) ? 'made' : (!empty($body['kept_stop']) ? 'kept_stop' : 'had');
    }

    /** Whether the address's subscription to the project's updates was ended (by them, or by a bounce or a complaint). */
    public static function subscriptionStopped(string $email, string $project): bool
    {
        $db = DB::connection('accounts');
        return $db->getSchemaBuilder()->hasTable('email_subscription') && $db->table('email_subscription')->where('list', Subscriptions::projectList($project))
            ->where('email', $email)->whereNotNull('unsubscribed_at')->exists();
    }

    /** End the person's membership follow of one project: `stopped`, `none` (there was none live), `failed`. */
    public function leave(int $personId, string $project): string
    {
        try {
            [$st, $body] = DatabookAPI::adminReq('/restricted/follows/project-leave', 'post',
                ['project' => $project, 'person_id' => $personId], 10);
        } catch (Throwable $e) {
            report($e);
            return 'failed';
        }
        if ($st !== 200) {
            report(new \RuntimeException("[project-follows] ending the membership follow of $project for person:$personId: HTTP $st"));
            return 'failed';
        }
        return (int) ($body['stopped'] ?? 0) > 0 ? 'stopped' : 'none';
    }
}
