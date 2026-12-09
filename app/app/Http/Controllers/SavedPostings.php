<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\MyFollows;
use Illuminate\Http\Request;

/**
 * Save a City job posting (docs/FOLLOWING-EXPANSION-PLAN.md §3a J4; owner, 2026-12-01): a signed-in
 * toggle on each posting. A save is a follow of kind `saved_posting` in the private follow store
 * (routers/follows.py): it is listed under Work, three days before the posting is listed to close it
 * is in that day's email, and it is deleted with the account. A save sends no welcome email.
 */
class SavedPostings extends Controller
{
    /** POST /jobs/save {job_id, saved: 1|0}: JSON {saved: bool}. */
    public function toggle(Request $request)
    {
        if (DatabookAPI::userToken() === null)
            return response()->json(['error' => 'Sign in to Databook to save a posting.'], 401);
        $id = preg_replace('/[^0-9]/', '', $request->textInput('job_id', ''));
        if ($id === '' || strlen($id) > 10)
            return response()->json(['error' => 'That is not a City job posting.'], 422);
        if ($request->textInput('saved', '1') === '1') {
            [$status, $body] = DatabookAPI::adminReq('/follows/mine', 'post', ['kind' => 'saved_posting', 'target' => $id,
                'params' => (object) [], 'options' => (object) [], 'delivery' => 'digest'], 10);
            if ($status !== 200 || ($body['ok'] ?? false) !== true)
                return response()->json(['error' => Follow::detail($body)], $status >= 400 ? $status : 502);
            return response()->json(['saved' => true]);
        }
        $mine = MyFollows::of('saved_posting', $id);
        if ($mine === null)
            return response()->json(['saved' => false]);
        [$status] = DatabookAPI::adminReq('/follows/mine/' . (int) $mine['id'], 'post', ['stop' => true], 10);
        return $status === 200 ? response()->json(['saved' => false]) : response()->json(['error' => 'Not changed. Try again.'], 502);
    }

    /** The signed-in reader's saved Job IDs, for a page that lists postings ([] signed out). */
    public static function ids(): array
    {
        return array_values(array_map(fn ($f) => (string) $f['target'],
            array_filter(MyFollows::all(), fn ($f) => is_array($f) && ($f['kind'] ?? null) === 'saved_posting')));
    }
}
