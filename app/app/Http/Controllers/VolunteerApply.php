<?php

namespace App\Http\Controllers;

use App\Http\Middleware\RequireWorkspaceRole;
use App\Identity\VolunteerRelease;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Throwable;

/**
 * /my/volunteer: a signed-in person applies to volunteer (owner, 2026-10-07): first
 * and last name, why, and the contributor release (App\Identity\VolunteerRelease).
 * An admin reads it on /admin/people and grants the volunteer role there; granting
 * it marks the application approved (PeopleAdmin::grant).
 *
 * Every value is text a stranger wrote: stored as given (trimmed, capped), rendered
 * escaped.
 */
class VolunteerApply extends Controller
{
    /** The person's application, or null (also when the table is not there yet). */
    public static function forPerson(int $personId): ?object
    {
        try {
            return DB::connection('accounts')->table('volunteer_application')->where('person_id', $personId)->first();
        } catch (Throwable $e) {
            return null;
        }
    }

    public static function isVolunteer(?array $me): bool
    {
        // Already working somewhere: a project level held anywhere (App\Identity\Access).
        return $me && RequireWorkspaceRole::holds($me['roles'] ?? [], 'member');
    }

    /** GET /my/volunteer */
    public function show(Request $request)
    {
        // Like /my/ai-tools: no page without identity, and a signed-out visitor signs in first.
        abort_unless(config('identity.enabled'), 404);
        $me = $request->attributes->get('me');
        if (!$me)
            return redirect()->route('identity.signin', ['return' => $request->getRequestUri()]);
        return view('my.volunteer', [
            'pagetitle' => 'Volunteer',
            'me' => $me,
            'isVolunteer' => self::isVolunteer($me),
            'application' => self::forPerson((int) $me['id']),
            'release' => VolunteerRelease::paragraphs(),
            'releaseVersion' => VolunteerRelease::VERSION,
            'return' => self::returnTo($request->query('return')),
        ]);
    }

    /** POST /my/volunteer */
    public function store(Request $request)
    {
        abort_unless(config('identity.enabled'), 404);
        $me = $request->attributes->get('me');
        abort_unless($me, 401);
        $clean = fn ($v, int $max) => mb_substr(trim(preg_replace('/[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]/u', '', (string) $v)), 0, $max);
        $first = $clean($request->input('first_name'), 100);
        $last = $clean($request->input('last_name'), 100);
        $reason = $clean($request->input('reason'), 2000);
        $errors = [];
        if ($first === '')
            $errors['first_name'] = 'Enter your first name.';
        if ($last === '')
            $errors['last_name'] = 'Enter your last name.';
        if (mb_strlen($reason) < 20)
            $errors['reason'] = 'Tell us a little more about why you want to volunteer (a sentence or two).';
        if ($request->input('release') !== 'accept' || $request->input('release_version') !== VolunteerRelease::VERSION)
            $errors['release'] = 'To volunteer, accept the contributor release.';
        // ⚠ Plain arrays of strings, flashed with ->with(): the session is JSON
        // (test_l13_unserialization.py), and withErrors() would store an object.
        if ($errors)
            return redirect()->route('my.volunteer', ['return' => $request->input('return')])
                ->with('volunteer_errors', $errors)
                ->with('volunteer_old', ['first_name' => $first, 'last_name' => $last, 'reason' => $reason]);

        $now = now();
        DB::connection('accounts')->table('volunteer_application')->updateOrInsert(
            ['person_id' => (int) $me['id']],
            ['first_name' => $first, 'last_name' => $last, 'reason' => $reason,
             'release_version' => VolunteerRelease::VERSION, 'release_accepted_at' => $now,
             'status' => self::isVolunteer($me) ? 'approved' : 'pending', 'updated_at' => $now]
        );
        $back = self::returnTo($request->input('return'));
        return ($back ? redirect($back) : redirect()->route('my.volunteer'))
            ->with('volunteer_ok', 'Thank you. An admin will read your application and let you know.');
    }

    /** Only a path on this site (a review page, usually), never another host. */
    private static function returnTo($value): ?string
    {
        return is_string($value) && (preg_match('#^/review/opportunities/(renewal|upcoming)/[A-Za-z0-9][A-Za-z0-9\-_.]{2,63}$#', $value)
            || preg_match('#^/review/renewals/[A-Za-z0-9-]{3,60}$#', $value)) ? $value : null;
    }

    /** An account deleted (App\Identity\AccountDeletion): the application, with what it said, goes. */
    public static function forget(int $personId): void
    {
        if (DB::connection('accounts')->getSchemaBuilder()->hasTable('volunteer_application'))
            DB::connection('accounts')->table('volunteer_application')->where('person_id', $personId)->delete();
    }
}
