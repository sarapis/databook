<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\SiteReminders;
use Illuminate\Http\Request;

/**
 * /r/{token}: the links in a suggestion email (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §8 step 7, §10.4
 * "a cleaner way to pass it on", E6). No sign-in: the email's own key is the authority (the api
 * keeps only its hash, and a newer email to the address replaces it). Nobody who suggested them
 * is told what they choose.
 *
 * ⚠ The GET records NOTHING (as InviteLink, review 2026-11-14 L31: a mail scanner fetches every
 * link). Each choice is a POST: "not for me", "no suggestions ever", "suggest someone instead".
 * `stop` is also the target of a mail client's one-click unsubscribe (RFC 8058), so it takes no
 * CSRF token (VerifyCsrfToken::$except): the key is its authority.
 */
class RecommendLink extends Controller
{
    public function show(string $token)
    {
        $r = $this->link($token);
        return $this->page($r, $token);
    }

    public function decline(string $token)
    {
        $r = $this->link($token);
        [$st] = DatabookAPI::adminReq('/project-sites/_recommendations/decline', 'post', ['token' => $token], 15);
        abort_unless($st === 200, 503, 'That could not be recorded just now. Please try the link again shortly.');
        return $this->page($r, $token, 'Thanks. We won\'t send you Q' . (int) $r['number'] . ' again, and nobody is told.');
    }

    public function stop(string $token)
    {
        $r = $this->link($token);
        [$st] = DatabookAPI::adminReq('/project-sites/_recommendations/optout', 'post', ['token' => $token], 15);
        abort_unless($st === 200, 503, 'That could not be recorded just now. Please try the link again shortly.');
        return $this->page($r, $token, 'Done. Databook will not email you anyone\'s suggestions again.');
    }

    public function passOn(Request $request, string $token)
    {
        $r = $this->link($token);
        [$st, $body] = DatabookAPI::adminReq('/project-sites/_recommendations/pass-on', 'post', [
            'token' => $token, 'email' => $request->textInput('email', ''), 'name' => $request->textInput('name', ''),
            'note' => $request->textInput('note', ''),
        ], 15);
        if ($st !== 200)
            return redirect()->route('recommend.link', ['token' => $token])
                ->with('pass_on_error', is_string($body['detail'] ?? null) ? $body['detail'] : 'It was not sent. Please try again.')
                ->withInput($request->only(['email', 'name', 'note']));
        return $this->page($r, $token, (string) ($body['message'] ?? 'Thanks.'), true);
    }

    /** What the link is about, or the "not one we sent" page. */
    private function link(string $token): array
    {
        abort_unless(preg_match('/^[A-Za-z0-9_\-]{20,100}$/', $token), 404);
        [$st, $body] = DatabookAPI::adminReq('/project-sites/_recommendations/link', 'post', ['token' => $token], 10);
        if ($st === 404)
            abort(410, 'This link is not one we sent, or a newer email to you replaced it.');
        abort_unless($st === 200 && is_array($body) && isset($body['project'], $body['number']), 503,
                     'This page could not be loaded just now. Please try the link again shortly.');
        return $body;
    }

    private function page(array $r, string $token, ?string $done = null, bool $passedOn = false)
    {
        $email = is_string($r['email'] ?? null) ? $r['email'] : null;
        return response()->view('recommend-link', [
            'r' => $r, 'token' => $token, 'done' => $done, 'passedOn' => $passedOn,
            'projectStop' => $email ? SiteReminders::stopUrl((string) $r['project'], $email) : null,
            'questionUrl' => !empty($r['public']) ? route('project-site.question', ['project' => $r['project'], 'number' => (int) $r['number']]) : null,
            'pagetitle' => 'Not the right person?',
        ])->header('Cache-Control', 'no-store')->header('X-Robots-Tag', 'noindex, nofollow');
    }
}
