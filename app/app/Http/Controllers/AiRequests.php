<?php

namespace App\Http\Controllers;

use App\Identity\Grants;
use App\Identity\People;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Throwable;

/**
 * Asking for AI access (docs/ACCESS-MODEL-PLAN.md D19): a signed-in person without the `ai`
 * level writes why (POST /my/ai-request); an admin grants or declines it on /admin/people.
 * A request is NEVER a grant: only an admin's decision calls App\Identity\Grants.
 */
class AiRequests extends Controller
{
    public const MAX_REASON = 1000;

    public function __construct(private Grants $grants)
    {
    }

    private static function db()
    {
        return DB::connection('accounts');
    }

    /** The open requests, oldest first, with each person's name and email (admins only). */
    public static function open(): array
    {
        try {
            return self::db()->table('ai_request as r')->join('person as p', 'p.id', '=', 'r.person_id')
                ->whereNull('r.outcome')->whereNull('p.disabled_at')->orderBy('r.id')
                ->get(['r.id', 'r.person_id', 'r.reason', 'r.requested_at', 'p.display_name', 'p.email'])->all();
        } catch (Throwable $e) {
            return [];          // before the migration: no queue to show
        }
    }

    /** The person's open request, or null. */
    public static function pending(int $personId): ?object
    {
        try {
            return self::db()->table('ai_request')->where('person_id', $personId)->whereNull('outcome')->first();
        } catch (Throwable $e) {
            return null;
        }
    }

    /** POST /my/ai-request */
    public function request(Request $request)
    {
        abort_unless(config('identity.enabled'), 404);
        $me = $request->attributes->get('me');
        $back = redirect()->route('ask');
        if (\App\Identity\Access::of($me['grants'] ?? [])->ai())
            return $back->with('askNotice', 'Ask Databook is already open to you.');
        if (self::pending((int) $me['id']))
            return $back->with('askNotice', 'Your request is waiting for an admin.');
        $reason = trim($request->textInput('reason'));
        if ($reason === '' || mb_strlen($reason) > self::MAX_REASON)
            return $back->with('askError', 'Say in a sentence or two what you would use it for (at most ' . self::MAX_REASON . ' characters).');
        self::db()->table('ai_request')->insert(['person_id' => (int) $me['id'], 'reason' => $reason, 'requested_at' => now()]);
        return $back->with('askNotice', 'Thanks: an admin will look at your request.');
    }

    /** POST /admin/ai-requests/{id}/{grant|decline} (workspace:admin) */
    public function decide(Request $request, $id, string $verdict)
    {
        $me = $request->attributes->get('me');
        $back = redirect()->route('admin.people');
        $r = self::db()->table('ai_request')->where('id', (int) $id)->whereNull('outcome')->first();
        if (!$r)
            return $back->with('people_error', 'No open AI request with that id.');
        try {
            if ($verdict === 'grant' && !People::live(self::db()->table('grants')->where('person_id', $r->person_id)
                    ->where('role', 'ai'))->exists())
                $this->grants->grant((int) $r->person_id, 'ai', null, (int) $me['id'], "AI request #{$r->id}");
        } catch (Throwable $e) {
            return $back->with('people_error', 'Not granted: ' . $e->getMessage());
        }
        self::db()->table('ai_request')->where('id', $r->id)->update(
            ['outcome' => $verdict === 'grant' ? 'granted' : 'declined', 'decided_by' => (int) $me['id'], 'decided_at' => now()]);
        return $back->with('people_ok', $verdict === 'grant' ? 'AI access granted.' : 'AI request declined.');
    }

    /** An account deleted (App\Identity\AccountDeletion): their requests for the AI level, open or decided, go. */
    public static function forgetPerson(int $personId): void
    {
        if (DB::connection('accounts')->getSchemaBuilder()->hasTable('ai_request'))
            self::db()->table('ai_request')->where('person_id', $personId)->delete();
    }
}
