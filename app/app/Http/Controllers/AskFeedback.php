<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use Illuminate\Http\Request;

/**
 * Ask Databook ratings, step F2 (docs/ASK-FEEDBACK-PLAN.md): 👍 / 👎 under an answer and on an
 * artifact's version, with "What went wrong?" reasons and a comment, and the person's own list.
 *
 *   POST /chat/rate                          the chat's control (JSON, js/ask.js)
 *   POST /chat/artifacts/{artifact}/rate     the artifact page's form
 *   GET  /my/feedback                       My feedback: each rating and what became of it
 *   POST /my/feedback/{id}/withdraw         Withdraw: the rating and its copy are deleted
 *
 * The request names WHAT is rated (a conversation and turn, or an artifact and version) and the
 * rating; the api copies the rated turn from the person's own store (owner decision 1: a rating
 * shares the turn with the admins who triage it), never from this page.
 */
class AskFeedback extends Controller
{
    /** "What went wrong?" (decision D1): the api's askfeedback.REASONS, in its order. */
    public const REASONS = ['wrong_figure' => 'Wrong figure', 'missing_data' => 'Missing data', 'no_answer' => "Didn't answer",
                            'too_slow' => 'Too slow', 'hard_to_read' => 'Hard to read',
                            'wrong_context' => 'Used the wrong earlier conversation', 'other' => 'Other'];

    private function on(): void
    {
        abort_unless(config('identity.enabled') && config('ask.enabled'), 404);
    }

    private static function payload(Request $request): array
    {
        $rating = $request->input('rating') === 'down' ? 'down' : ($request->input('rating') === 'up' ? 'up' : null);
        $reasons = array_values(array_intersect(array_keys(self::REASONS), array_filter((array) $request->input('reasons', []), 'is_string')));
        $comment = mb_substr(trim($request->textInput('comment', '')), 0, 2000);
        return [$rating, $reasons, $comment];
    }

    /** POST /chat/rate {conversation_id, turn, rating, reasons[], comment}: the chat's control. */
    public function rate(Request $request)
    {
        $this->on();
        abort_unless($request->attributes->get('me'), 401);
        [$rating, $reasons, $comment] = self::payload($request);
        $conv = $request->textInput('conversation_id');
        $turn = $request->input('turn');
        if (!$rating || !preg_match('/^[A-Za-z0-9_-]{8,64}$/', $conv) || !is_numeric($turn) || (int) $turn < 1)
            return response()->json(['detail' => 'Choose 👍 or 👎 for an answer.'], 422);
        [$s, $b] = DatabookAPI::adminReq('/ask/feedback', 'post', ['kind' => 'turn', 'conversation_id' => $conv, 'turn' => (int) $turn,
            'rating' => $rating, 'reasons' => $reasons, 'comment' => $comment], 10);
        if ($s === 201)
            return response()->json(['ok' => true, 'rating' => $b['feedback']['rating'] ?? $rating]);
        return response()->json(['detail' => in_array($s, [404, 422, 429], true) && is_string($b['detail'] ?? null)
            ? $b['detail'] : 'Your rating could not be sent just now. Try again shortly.'], $s >= 400 && $s < 500 ? $s : 503);
    }

    /** POST /chat/artifacts/{artifact}/rate {version, rating, reasons[], comment}: the artifact page's form. */
    public function rateArtifact(Request $request, string $artifact)
    {
        $this->on();
        abort_unless($request->attributes->get('me'), 401);
        [$rating, $reasons, $comment] = self::payload($request);
        $v = $request->input('version');
        $back = redirect()->route('ask.artifact', is_numeric($v) && (int) $v >= 1 ? ['artifact' => $artifact, 'version' => (int) $v] : ['artifact' => $artifact]);
        if (!$rating || !is_numeric($v))
            return $back->with('askError', 'Choose 👍 or 👎.');
        [$s, $b] = DatabookAPI::adminReq('/ask/feedback', 'post', ['kind' => 'artifact', 'artifact_id' => $artifact,
            'artifact_version' => (int) $v, 'rating' => $rating, 'reasons' => $reasons, 'comment' => $comment], 10);
        abort_if($s === 404, 404);
        if ($s === 201)
            return $back->with('askStatus', 'Thank you. Your rating went to Databook\'s reviewers; My feedback shows what comes of it.');
        return $back->withInput()->with('askError', in_array($s, [422, 429], true) && is_string($b['detail'] ?? null)
            ? $b['detail'] : 'Your rating could not be sent just now. Try again shortly.');
    }

    /** The person's ratings, or null when the api could not be read. */
    public static function fetchMine(): ?array
    {
        [$s, $b] = DatabookAPI::adminReq('/ask/feedback/mine', 'get', null, 5);
        return $s === 200 && is_array($b['feedback'] ?? null) ? array_values(array_filter($b['feedback'], 'is_array')) : null;
    }

    /** turn => rating for one conversation, from the person's ratings (the chat's pressed thumbs). */
    public static function ratedTurns(?array $mine, ?string $conversation): array
    {
        $out = [];
        foreach ($mine ?? [] as $f)
            if (($f['kind'] ?? '') === 'turn' && ($f['conversation_id'] ?? null) === $conversation && is_int($f['turn'] ?? null))
                $out[(string) $f['turn']] = $f['rating'] ?? null;
        return $out;
    }

    /** GET /my/feedback */
    public function mine(Request $request)
    {
        $this->on();
        if (!$request->attributes->get('me'))
            return redirect()->route('identity.signin', ['return' => $request->getRequestUri()]);
        return response()->view('my.feedback', ['feedback' => self::fetchMine(), 'reasons' => self::REASONS,
                                                'pagetitle' => 'My feedback'])
            ->header('Cache-Control', 'private, no-store');
    }

    /** POST /my/feedback/{id}/withdraw */
    public function withdraw(Request $request, string $id)
    {
        $this->on();
        abort_unless($request->attributes->get('me'), 401);
        [$s] = DatabookAPI::adminReq('/ask/feedback/' . (int) $id . '/withdraw', 'post', null, 10);
        abort_if($s === 404, 404);
        return redirect()->route('my.feedback')->with($s === 200 ? 'status' : 'error',
            $s === 200 ? 'Withdrawn: the rating and its copy of the answer are deleted.' : 'It could not be withdrawn just now. Try again shortly.');
    }
}
