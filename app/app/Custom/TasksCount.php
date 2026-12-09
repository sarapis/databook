<?php

namespace App\Custom;

use App\Http\Controllers\MyTasks;
use Illuminate\Support\Facades\Cache;

/**
 * "Tasks 5" in the Workspace row and "5 tasks waiting on you" on the Feed (owner, 2026-12-04; design review m1).
 *
 * ONE figure, one owner: the number of rows /my/tasks lists under "Waiting on you", from MyTasks::rows, the
 * page's own computation, never a second count. It costs that page's reads (each capped at WorkspaceNav::TIMEOUT
 * here), so it is kept per person for 5 minutes, and the Tasks page stores the figure it has just listed, so after a
 * visit the row agrees with the page. Unknown (a read failed) is null for a minute: the row then shows no
 * number, never a stale or a guessed one. A view-as has its own entry (WorkspaceNav::viewedBy).
 */
class TasksCount
{
    public const TTL = 300;
    public const FAIL_TTL = 60;

    public static function waiting(?array $me): ?int
    {
        if (!$me || !isset($me['id']))
            return null;
        $hit = Cache::get(self::key($me));
        if (is_array($hit))
            return $hit['n'];
        $n = MyTasks::rows($me, WorkspaceNav::build($me), true)['waiting'];
        self::put($me, $n);
        return $n;
    }

    /** The figure the Tasks page has just listed (or null: unknown). */
    public static function put(?array $me, ?int $n): void
    {
        if ($me && isset($me['id']))
            Cache::put(self::key($me), ['n' => $n], $n === null ? self::FAIL_TTL : self::TTL);
    }

    private static function key(array $me): string
    {
        return 'tasks-waiting:v1:person:' . $me['id'] . WorkspaceNav::viewedBy($me);
    }
}
