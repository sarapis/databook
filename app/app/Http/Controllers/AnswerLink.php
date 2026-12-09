<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\ProjectSites;
use App\Identity\AuthentikApi;
use App\Identity\SigninStrength;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Throwable;

/**
 * /a/{token}: the one-click sign-in link in a suggestion to answer a question, sent to someone
 * WITH an account (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §8.1, R4: "make answering as easy as
 * possible"). Good for 14 days and clickable again in that time; it opens ONE question.
 *
 * How it signs them in, without a new identity path: the api checks the token (it keeps only its
 * hash); this finds the account for the address it was sent to and asks Authentik, as its service
 * account, for a 5-minute single-use RECOVERY link for that one user. That link runs the brand's
 * recovery flow, databook-answer-link (deploy/authentik/blueprints), which only signs that user in
 * and comes back to /a/continue, which starts the ordinary OIDC sign-in (silent: the Authentik
 * session exists) back to the question. Proven in the harness (checks/answer_link.py): the link
 * signs in its own user only, once; an expired one, one without a token, and a privileged
 * account's sign in nobody.
 *
 * ⚠ Never for a privileged account (an admin, or a strong grant: SigninStrength, #1190): they get
 *   the ordinary sign-in and their passkey. The flow refuses them too (two locks).
 * ⚠ The GET records nothing and mints nothing (a mail scanner fetches every link, InviteLink): its
 *   page posts at once. Every failure falls back to the ordinary sign-in back to the question.
 * ⚠ Forwarding is an accepted risk (R4): whoever clicks within 14 days acts as the address.
 */
class AnswerLink extends Controller
{
    public function show(Request $request, string $token)
    {
        abort_unless(config('identity.enabled'), 404);
        return response()->view('answer-link-open', ['token' => $token, 'toList' => self::toList($request)])
            ->header('Cache-Control', 'no-store')->header('X-Robots-Tag', 'noindex, nofollow');
    }

    public function open(Request $request, string $token, AuthentikApi $ak, SigninStrength $strength)
    {
        abort_unless(config('identity.enabled'), 404);
        [$st, $r] = DatabookAPI::adminReq('/project-sites/_recommendations/answer-link', 'post', ['token' => $token], 10);
        if ($st !== 200 || !is_array($r) || !isset($r['project'], $r['number']))
            return response()->view('answer-link-expired', [], 410)->header('Cache-Control', 'no-store');
        $question = ProjectSites::url(rawurlencode((string) $r['project']), 'questions/' . (int) $r['number']);
        // A several-question email's button (?to=questions, owner 2026-11-16) lands on My Questions.
        $target = self::toList($request) ? self::listPath() : $question;
        $ordinary = redirect()->route('identity.signin', ['return' => $target]);
        // Already signed in as them: straight to the question. Answered, or no longer public: just the page.
        $me = $request->attributes->get('me');
        if (is_array($me) && mb_strtolower((string) ($me['email'] ?? '')) === mb_strtolower((string) $r['email'])) {
            self::remember($request, $token, $r, $question);
            return redirect($target);
        }
        if (empty($r['sign_in']))
            return redirect($target);
        try {
            $person = DB::connection('accounts')->table('person')->whereRaw('lower(email) = ?', [mb_strtolower((string) $r['email'])])
                ->whereNull('disabled_at')->first();
            if (!$person || $strength->personIsStrong((int) $person->id))
                return $ordinary;
            $link = $ak->recoveryLink($ak->userPk((int) $person->id));
        } catch (Throwable $e) {
            report($e);
            return $ordinary;
        }
        $request->session()->put('answer_link_return', $target);
        self::remember($request, $token, $r, $question);
        return redirect()->away($link);
    }

    /**
     * Which link signed this browser in, for the question page's "Signed in as Jordan R. Not you?"
     * (§10.4: a forwarded email's button acts as Jordan). Kept server-side in the session (Redis),
     * never in a cookie or page; the sign-in's session regeneration keeps it, a sign-out drops it.
     */
    /** The one other place a link may land: My Questions, for an email with several questions. */
    public static function toList(Request $request): bool
    {
        return $request->query('to') === 'questions';
    }

    /**
     * My Questions as a PATH ("/my/questions"), the form every hop after a link accepts: a sign-in's
     * `return` (Identity::safeReturn), /a/continue and an invitation's first landing
     * (Invitations::landingOnSignIn) each take a path on this site and drop an absolute URL, so
     * `route('my.questions')` sent the several-questions email's readers to the default page
     * instead (review 2026-11-20 L1).
     */
    public static function listPath(): string
    {
        return route('my.questions', [], false);
    }

    private static function remember(Request $request, string $token, array $r, string $question): void
    {
        $request->session()->put('answer_link', ['token' => $token, 'email' => mb_strtolower((string) $r['email']),
            'question' => $question]);
    }

    /**
     * The link this signed-in browser arrived by, when it is for the person signed in and for THIS
     * page: the question page then says "Signed in as … Not you?". Null otherwise.
     */
    public static function arrivedBy(Request $request, string $page): ?array
    {
        $a = $request->session()->get('answer_link');
        $me = $request->attributes->get('me');
        if (!is_array($a) || !is_array($me) || ($a['question'] ?? null) !== $page
            || mb_strtolower((string) ($me['email'] ?? '')) !== ($a['email'] ?? null))
            return null;
        return $a;
    }

    /**
     * POST /a/not-you: someone a suggestion email was forwarded to clicked its button and is
     * signed in as its addressee. Sign them out everywhere (this session and Authentik's, as
     * /sign-out does) and open the email's "Not the right person?" page, whose "Suggest someone
     * instead" form passes the question on with no sign-in (§10.4, E6).
     */
    public function notYou(Request $request, Identity $identity)
    {
        abort_unless(config('identity.enabled'), 404);
        $a = $request->session()->get('answer_link');
        $token = is_array($a) && is_string($a['token'] ?? null) ? $a['token'] : null;
        $out = $identity->signOut($request);
        // After the sign-out the session is a new, empty one: /signed-out sends them on from it.
        if ($token !== null && preg_match('/^[A-Za-z0-9_\-]{20,100}$/', $token))
            $request->session()->put('after_sign_out', route('recommend.link', ['token' => $token]) . '#pass-on');
        return $out;
    }

    /** Back from Authentik, signed in there: the ordinary OIDC sign-in, to the question. */
    public function continue(Request $request)
    {
        abort_unless(config('identity.enabled'), 404);
        $return = $request->session()->pull('answer_link_return');
        // A question on a site, or My Questions (a several-questions email's button: L1).
        $return = is_string($return) && (str_starts_with($return, '/sites/') || $return === self::listPath()) ? $return : null;
        return redirect()->route('identity.signin', $return ? ['return' => $return] : []);
    }
}
