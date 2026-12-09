<?php

namespace App\Http\Controllers;

use App\Identity\OidcClient;
use App\Identity\DisconnectRefused;
use App\Identity\People;
use App\Identity\SigninMethods;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\Log;
use Throwable;

/**
 * Sign-in through accounts.databook.nyc (docs/VOLUNTEER-ANNOTATION-PLAN.md §4.1).
 * Every route 404s unless config('identity.enabled').
 */
class Identity extends Controller
{
    // How long a session id stays findable by its IdP session id, for a
    // back-channel logout. Longer than any session lifetime; a stale entry only
    // points at a session that no longer exists.
    private const SID_TTL = 60 * 60 * 24 * 30;

    public function __construct(private OidcClient $oidc, private People $people)
    {
    }

    /** GET /sign-in?return=/some/path */
    public function signIn(Request $request)
    {
        $this->enabledOr404();
        $flow = $this->oidc->begin();
        $request->session()->put('oidc_flow', [
            'state' => $flow['state'],
            'nonce' => $flow['nonce'],
            'verifier' => $flow['verifier'],
            'return' => $this->safeReturn($request->query('return')),
        ]);
        return redirect()->away($flow['url']);
    }

    /**
     * GET /sign-up?return=…: the same sign-in as /sign-in, but it OPENS Authentik's sign-up flow
     * (identity.signup_url) instead of its sign-in page, with the authorization request as the flow's
     * `next` — the shape Authentik's own "Sign up" link builds. When the sign-up ends the person comes
     * straight back through /auth/callback signed in, on `return` (owner, 2026-12-08: My Feed's
     * "Create your free account" opened the sign-in page).
     */
    public function signUp(Request $request)
    {
        $this->enabledOr404();
        $flow = $this->oidc->begin();
        $request->session()->put('oidc_flow', [
            'state' => $flow['state'],
            'nonce' => $flow['nonce'],
            'verifier' => $flow['verifier'],
            'return' => $this->safeReturn($request->query('return')),
        ]);
        $authorize = parse_url($flow['url']);
        $query = (string) ($authorize['query'] ?? '');
        $next = ($authorize['path'] ?? '/') . '?' . $query;      // relative: Authentik follows only its own paths
        return redirect()->away(rtrim((string) config('identity.signup_url'), '?') . '?' . $query . '&next=' . rawurlencode($next));
    }

    /** GET /auth/callback?code=…&state=… */
    public function callback(Request $request)
    {
        $this->enabledOr404();
        // One use only: a replayed or second callback finds nothing.
        $flow = $request->session()->pull('oidc_flow');

        if (!$flow || !is_string($request->query('state'))
            || !hash_equals($flow['state'], $request->query('state')))
            return $this->failed('This sign-in link has expired or was already used. Please sign in again.', 400);

        if ($request->query('error'))
            return $this->failed('Sign-in was cancelled.', 400, $request->textQuery('error'));

        try {
            $result = $this->oidc->finish($request->textQuery('code'), $flow['verifier'], $flow['nonce']);
            $person = $this->people->signIn($this->oidc->issuer(), $result['claims']);
        } catch (Throwable $e) {
            return $this->failed('We could not sign you in. Please try again.', 400, $e->getMessage());
        }
        // A role an admin attached to this address's invitation, granted at the FIRST sign-in
        // (App\Identity\Invitations::applyOnSignIn). Never throws: a failed grant is recorded on
        // the invitation for the admin, and sign-in carries on.
        $granted = app(\App\Identity\Invitations::class)->applyOnSignIn($person);
        // Invited to answer a project's questions (decision 46): the first sign-in after it lands
        // on the questions waiting on them, unless they were on their way somewhere particular.
        $landing = app(\App\Identity\Invitations::class)->landingOnSignIn($person);
        $invited = $granted !== [] || $landing !== null;
        // Keep me updated (docs/PROJECT-UPDATES-PLAN.md §6): signing in proves the inbox, so the
        // address's waiting signups are confirmed; one just made lands on its project. Never throws.
        // Their Resend sync waits until the response has gone (review 2026-11-20 L9): sign-in never
        // waits on Resend's rate limit.
        $subs = app(\App\Identity\Subscriptions::class);
        $subs->deferPushes();
        $landing = $subs->onSignIn($person) ?? $landing;
        // Databook Updates (owner, 2026-11-15): an account holder is on it from their first sign-in,
        // once (a person made for a reply address joins here, when they first sign in). Never throws.
        $subs->onAccount($person);

        // A fresh sign-in replaces `identity`, so a view in progress ends: record it.
        \App\Identity\ViewAs::end($request, 'signed_in');
        // A new session id at the privilege change (session fixation).
        $request->session()->regenerate(true);
        // GA's sign_up, when this sign-in MADE the account (App\Custom\AccountEvent): sent by the
        // next page that loads GA, never /my. A later sign-in, or one by a follower, sends nothing.
        if (!empty($person->made_now))
            \App\Custom\AccountEvent::queue($invited ? 'invitation' : 'account');
        $sid = $result['claims']->sid ?? null;
        $request->session()->put('identity', [
            'person_id' => $person->id,
            'sid' => $sid,
            'id_token' => $result['id_token'],
            // Forwarded to the api, which verifies it (modules/useridentity.py).
            // ⚠ Server-side only: it lives in the Redis session, never in the
            // browser. When it expires the person is signed out here
            // (LoadIdentity) and /sign-in renews it while the IdP session lasts.
            'access_token' => $result['access_token'],
            'access_expires_at' => $result['access_expires_at'],
            // Renews the access token when it expires (LoadIdentity). Server-side only.
            'refresh_token' => $result['refresh_token'] ?? null,
            // How they can sign in (Authentik's view, as of this sign-in), for
            // /my/account. Validated: names are short strings, the count an int.
            'sign_in' => self::signInMethods($result['claims']),
        ]);
        if ($sid)
            $this->rememberSession($sid, $request->session()->getId());

        // A sign-in with nowhere to return to lands on the dashboard (owner, 2026-10-05).
        // After sign-up Authentik lands a new person on /my/account (#551), which sends them here.
        if ($landing !== null && in_array($flow['return'] ?? null, [null, '/my', '/my/account'], true))
            return redirect($landing);
        // A NEW account with nowhere particular to go gets the optional welcome step once
        // (WORKSPACE-PLAN §7): work first, then an optional address, with Skip. Never an invited one.
        if (!empty($person->made_now) && !$invited && in_array($flow['return'] ?? null, [null, '/my', '/my/account'], true))
            return redirect()->route('my.welcome');
        return redirect($flow['return'] ?? '/my');
    }

    /** {providers: [names], passkeys: int} from the databook_profile claim, or null. */
    private static function signInMethods($claims): ?array
    {
        $s = $claims->databook_profile->sign_in ?? null;
        if (!is_object($s))
            return null;
        $providers = [];
        foreach ((array) ($s->providers ?? []) as $p)
            if (is_string($p) && preg_match('/^[A-Za-z0-9 ._-]{1,40}$/', $p))
                $providers[] = $p;
        return ['providers' => array_slice(array_values(array_unique($providers)), 0, 10),
                'passkeys' => max(0, min(50, (int) ($s->passkeys ?? 0)))];
    }

    /** POST /sign-out: end this session, then the IdP's (which logs out every client). */
    public function signOut(Request $request)
    {
        $this->enabledOr404();
        $hint = $request->session()->get('identity.id_token');
        \App\Identity\ViewAs::end($request, 'signed_out');
        $request->session()->invalidate();
        $request->session()->regenerateToken();
        try {
            $end = $this->oidc->endSessionUrl($hint);
        } catch (Throwable $e) {
            Log::warning('[identity] no end-session endpoint: ' . $e->getMessage());
            $end = null;
        }
        return $end ? redirect()->away($end) : redirect()->route('identity.signedout');
    }

    /**
     * GET /signed-out: where signing out ends (Authentik's sign-out flow
     * redirects here). It used to be the home page, with no sign it had worked.
     */
    public function signedOut(Request $request)
    {
        $this->enabledOr404();
        // "Not you?" on a question (AnswerLink::notYou): on to the email's "Suggest someone instead".
        $next = $request->session()->pull('after_sign_out');
        if (is_string($next) && str_starts_with($next, rtrim((string) config('app.url'), '/') . '/r/'))
            return redirect()->to($next);
        return view('my.signed-out');
    }

    /**
     * POST /auth/backchannel-logout, called by the IdP's worker, never a browser.
     * CSRF-exempt; the signed logout token is the authentication.
     */
    public function backchannelLogout(Request $request)
    {
        $this->enabledOr404();
        try {
            $claims = $this->oidc->verifyLogoutToken($request->textInput('logout_token'));
        } catch (Throwable $e) {
            Log::warning('[identity] rejected a back-channel logout: ' . $e->getMessage());
            return response()->json(['error' => 'invalid_request'], 400);
        }

        $destroyed = 0;
        if (!empty($claims->sid)) {
            $handler = app('session')->driver()->getHandler();
            foreach (Cache::pull($this->sidKey($claims->sid), []) as $sessionId) {
                $handler->destroy($sessionId);
                $destroyed++;
            }
        }
        Log::info("[identity] back-channel logout: $destroyed session(s) ended");
        // The spec asks for no caching of this response.
        return response('', 200)->header('Cache-Control', 'no-store');
    }

    /** GET /my/account */
    public function account(Request $request)
    {
        $this->enabledOr404();
        $me = $request->attributes->get('me');
        if (!$me)
            return redirect()->route('identity.signin', ['return' => '/my/account']);
        // Public credit moved to About Me (/my/about, owner 2026-12-01; WORKSPACE-PLAN §6): this page links to it.
        return view('my.account', ['me' => $me, 'answerLinks' => $this->answerLinks(),
            'pagetitle' => 'Your account']);
    }

    /**
     * POST /my/account/delete: "Delete your account" (owner, 2026-12-04; App\Identity\AccountDeletion).
     * The person types DELETE; their published contributions stay, credited to "a former
     * contributor", everything else of theirs goes. This session ends here, then Authentik's own
     * flow removes their sign-in account (the app may not delete IdP users).
     */
    public function deleteAccount(Request $request, \App\Identity\AccountDeletion $deletion)
    {
        $this->enabledOr404();
        $me = $request->attributes->get('me');
        if (!$me)
            return redirect()->route('identity.signin', ['return' => '/my/account']);
        if ($why = $deletion->refusal($me))
            return redirect()->route('identity.account')->with('account_error', $why);
        if (trim($request->textInput('confirm')) !== \App\Identity\AccountDeletion::CONFIRM_WORD)
            return redirect()->to(route('identity.account') . '#delete-account')
                ->with('account_error', 'To delete your account, type ' . \App\Identity\AccountDeletion::CONFIRM_WORD . ' in the box, in capitals.');
        try {
            $deletion->delete($me);
        } catch (\RuntimeException $e) {
            report($e);
            return redirect()->route('identity.account')->with('account_error', $e->getMessage());
        }
        // This session ends now (every other one at its next page: a disabled person is signed out).
        // NOT Authentik's end-session: its session is what lets the person remove their sign-in account.
        $request->session()->invalidate();
        $request->session()->regenerateToken();
        return redirect()->away(\App\Identity\AccountDeletion::deleteFlowUrl());
    }

    /**
     * GET /my/account/data: "Download your data" (owner, 2026-12-04). One JSON file of what
     * Databook holds for THIS person, built by the api from each store's owner
     * (api/routers/my_data.py) and passed on as it came. Only their own: the api reads the
     * person from their token, and while an admin views as someone it would be the admin's
     * file under another name, so that is refused here and there.
     */
    public function downloadData(Request $request)
    {
        $this->enabledOr404();
        $me = $request->attributes->get('me');
        if (!$me)
            return redirect()->route('identity.signin', ['return' => '/my/account']);
        if (\App\Identity\ViewAs::active($request))
            return redirect()->route('identity.account')
                ->with('account_error', 'A download is only ever your own data: stop viewing as someone first.');
        [$st, $body] = \App\Custom\DatabookAPI::adminReq('/my-data/download', 'get', null, 60, false, true);
        // The api allows one export a minute per person (routers/my_data.py, 429 + Retry-After).
        if ($st === 429)
            return redirect()->route('identity.account')
                ->with('account_error', 'You can download your data once a minute. Try again shortly.');
        if ($st !== 200 || !is_string($body) || !is_array(json_decode($body, true)))
            return redirect()->route('identity.account')
                ->with('account_error', 'We could not put your data together just now. Please try again in a few minutes.');
        $name = 'databook-my-data-' . now()->toDateString() . '.json';
        return response($body, 200, [
            'Content-Type' => 'application/json; charset=utf-8',
            'Content-Disposition' => 'attachment; filename="' . $name . '"',
            'Cache-Control' => 'private, no-store',
            'X-Robots-Tag' => 'noindex',
        ]);
    }

    /**
     * The one-click sign-in links from suggestion emails that still sign this person in
     * (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §8.1; §8 "the email is forwarded": the account's page
     * lists the active links, each with a Revoke). Read by their own address on the api; null when
     * the api could not say, so the page says that rather than "none".
     *
     * @return list<array{id:int, url:string, label:string, expires_at:?string}>|null
     */
    private function answerLinks(): ?array
    {
        [$st, $r] = \App\Custom\DatabookAPI::adminReq('/project-sites/_my/sign-in-links', 'get', null, 4);
        if ($st !== 200 || !is_array($r) || !is_array($r['links'] ?? null))
            return null;
        $out = [];
        foreach ($r['links'] as $l) {
            if (!is_array($l) || !isset($l['id'], $l['project'], $l['number']))
                continue;
            $out[] = ['id' => (int) $l['id'], 'expires_at' => is_string($l['expires_at'] ?? null) ? $l['expires_at'] : null,
                'url' => \App\Custom\ProjectSites::url(rawurlencode((string) $l['project']), 'questions/' . (int) $l['number']),
                'label' => 'Q' . (int) $l['number'] . (is_string($l['site'] ?? null) && $l['site'] !== '' ? ' on ' . $l['site'] : '')];
        }
        return $out;
    }

    /** POST /my/account/sign-in-links/{id}/revoke: stop one of THEIR OWN one-click sign-in links. */
    public function revokeAnswerLink(Request $request, int $id)
    {
        $this->enabledOr404();
        $me = $request->attributes->get('me');
        if (!$me)
            return redirect()->route('identity.signin', ['return' => '/my/account']);
        [$st] = \App\Custom\DatabookAPI::adminReq('/project-sites/_my/sign-in-links/' . $id . '/revoke', 'post', [], 6);
        return redirect()->to(route('identity.account') . '#sign-in-links')->with(...($st === 200
            ? ['account_ok', 'That link no longer signs anyone in. The question is still there for you.']
            : ['account_error', ($st === 404 ? 'That link had already stopped working.' : 'We could not stop that link just now. Please try again.')]));
    }

    /**
     * POST /my/account/credit: the signed-in person chooses whether their name
     * is shown on their accepted work and the dashboard leaderboard. Before
     * this there was no way to opt in at all (2026-10-05), so everyone was
     * "a Databook User".
     */
    public function credit(Request $request)
    {
        $this->enabledOr404();
        $me = $request->attributes->get('me');
        if (!$me)
            return redirect()->route('identity.signin', ['return' => '/my/about']);
        $on = $request->boolean('public');
        \Illuminate\Support\Facades\DB::connection('accounts')->table('person')
            ->where('id', $me['id'])->update(['public_attribution' => $on]);
        // The switch lives on About Me (owner, 2026-12-01; WORKSPACE-PLAN §6), its route unchanged.
        return redirect()->route('my.about')
            ->with('about_ok', $on ? 'Your name will be shown on your accepted work.' : 'Your work will be credited to "a Databook User".');
    }

    /**
     * POST /my/account/disconnect: the signed-in person disconnects one of THEIR
     * sign-in providers (App\Identity\SigninMethods, which refuses one that would
     * lock them out). Only ever their own: the person comes from the session.
     */
    public function disconnect(Request $request, SigninMethods $methods)
    {
        $this->enabledOr404();
        $me = $request->attributes->get('me');
        if (!$me)
            return redirect()->route('identity.signin', ['return' => '/my/account']);
        $slug = $request->textInput('provider');
        $name = SigninMethods::PROVIDERS[$slug] ?? null;
        try {
            $after = $methods->disconnect((int) $me['id'], $slug);
        } catch (DisconnectRefused $e) {
            return redirect()->route('identity.account')->with('account_error', $e->getMessage());
        } catch (Throwable $e) {
            Log::error('identity: disconnect failed: ' . $e->getMessage());
            return redirect()->route('identity.account')
                ->with('account_error', 'That did not work just now. Please try again shortly.');
        }
        // The page reads the sign-in claim from the session; replace it with
        // what Authentik says now, so the provider is gone at once.
        $request->session()->put('identity.sign_in', $after);
        return redirect()->route('identity.account')->with('account_ok', "Disconnected $name.");
    }

    // ── helpers ────────────────────────────────────────────────────────────

    private function enabledOr404(): void
    {
        abort_unless(config('identity.enabled'), 404);
    }

    /** Only a same-site path is a valid place to return to (no open redirect). */
    private function safeReturn($return): ?string
    {
        if (!is_string($return) || $return === '' || $return[0] !== '/'
            || str_starts_with($return, '//') || str_contains($return, '\\')
            || preg_match('/[\x00-\x1F]/', $return))
            return null;
        return $return;
    }

    private function sidKey(string $sid): string
    {
        return 'oidc_sid:' . hash('sha256', $sid);
    }

    private function rememberSession(string $sid, string $sessionId): void
    {
        $ids = Cache::get($this->sidKey($sid), []);
        $ids[] = $sessionId;
        Cache::put($this->sidKey($sid), array_values(array_unique($ids)), self::SID_TTL);
    }

    private function failed(string $message, int $status, string $detail = '')
    {
        if ($detail !== '')
            Log::warning('[identity] sign-in failed: ' . $detail);
        return response()->view('my.signin-failed', ['message' => $message], $status);
    }
}
