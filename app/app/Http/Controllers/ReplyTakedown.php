<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;

/**
 * "Take it down" in a reply receipt (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §10.1, §10.3): one click,
 * no sign-in, like the opt-out; recorded as the author's own removal. The GET records nothing (a
 * mail scanner fetches every link): its page asks, and the POST hides it.
 */
class ReplyTakedown extends Controller
{
    public function show(string $token)
    {
        return response()->view('reply-takedown', ['token' => $token, 'done' => false])
            ->header('Cache-Control', 'no-store')->header('X-Robots-Tag', 'noindex, nofollow');
    }

    public function takedown(string $token)
    {
        [$st] = DatabookAPI::adminReq('/project-sites/_replies/takedown', 'post', ['token' => $token], 10);
        if ($st === 404)
            abort(410, 'This answer is already down, or the link is not one we sent.');
        abort_unless($st === 200, 503, 'That could not be done just now. Please try the link again shortly.');
        return response()->view('reply-takedown', ['token' => $token, 'done' => true])->header('Cache-Control', 'no-store');
    }
}
