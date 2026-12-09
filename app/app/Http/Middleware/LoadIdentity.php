<?php

namespace App\Http\Middleware;

use App\Custom\WorkspaceProjects;
use App\Identity\OidcClient;
use App\Identity\People;
use App\Identity\ViewAs;
use Closure;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\Log;
use Illuminate\Support\Facades\View;
use Throwable;

/**
 * Who is signed in, for this request: the person and their active grants, on
 * the request as `me` and shared with every view as `$me` (null when signed
 * out, or when identity is off).
 *
 * ⚠ Re-read from the accounts database on every signed-in request rather than
 * trusted from the session, so a revoked grant or a disabled account takes
 * effect on the next page, not at the next sign-in.
 */
class LoadIdentity
{
    // Renew this many seconds before the access token expires, so a page that calls the
    // api several times never sends one that lapses mid-request.
    private const RENEW_EARLY = 60;

    public function __construct(private People $people, private OidcClient $oidc)
    {
    }

    public function handle(Request $request, Closure $next)
    {
        $me = null;
        $personId = config('identity.enabled') && $request->hasSession()
            ? $request->session()->get('identity.person_id') : null;

        // An access token near its end is renewed with the refresh token (owner, 2026-11-09:
        // a sign-in lasts 30 days, not an hour). One that has expired and cannot be renewed
        // ends the sign-in here: the api would refuse it, and silently falling back to the
        // legacy path is exactly what the api forbids.
        $expiresAt = $personId ? $request->session()->get('identity.access_expires_at') : null;
        if ($personId && $expiresAt !== null && (int) $expiresAt <= time() + self::RENEW_EARLY) {
            if (!$this->renew($request) && (int) $expiresAt <= time()) {
                ViewAs::end($request, 'signed_out');
                $request->session()->forget('identity');
                $personId = null;
            }
        }

        if ($personId) {
            try {
                $person = $this->people->find((int) $personId);
                if ($person) {
                    $me = $this->meOf($person, $request->session()->get('identity.sign_in'));
                } else {
                    // Deleted or disabled since sign-in: the session no longer counts.
                    ViewAs::end($request, 'signed_out');
                    $request->session()->forget('identity');
                }
            } catch (Throwable $e) {
                // Fail CLOSED: an unreachable accounts database signs nobody in.
                Log::error('[identity] accounts database unavailable: ' . $e->getMessage());
            }
        }

        // View as (App\Identity\ViewAs): an admin seeing Databook as one person sees it.
        // Re-checked on every request, like the grants above: it ends the moment it no
        // longer holds. The real admin stays on the request as `viewer`.
        if (ViewAs::current($request))
            $me = $this->viewAs($request, $me);

        $request->attributes->set('me', $me);
        View::share('me', $me);
        return $next($request);
    }

    /** `me` for a person: who they are and their live grants, as every view reads it. */
    private function meOf(object $person, $signIn): array
    {
        $grants = $this->people->grants($person->id);
        return [
            'id' => $person->id,
            'name' => $person->display_name,
            'email' => $person->email,
            'grants' => $grants,
            // What the grants mean, as names a menu or gate can test (App\Identity\Access:
            // the site levels, the project levels held anywhere, vendor-review, pro).
            'roles' => \App\Identity\Access::of($grants)->roles(),
            // ...and how to SHOW them (the account menu, the view-as bar): site levels, top project level.
            'labels' => \App\Identity\Access::of($grants)->labels(),
            // Approved as a volunteer: any grant but a year of Pro, which is a
            // supporter's, not a volunteer's (docs/PRODUCT-TIERS-PLAN.md §5.1).
            'approved' => array_diff(array_column($grants, 'role'), ['pro']) !== [],
            // As of the last sign-in (Identity::signInMethods).
            'sign_in' => $signIn,
        ];
    }

    /**
     * The viewed person's `me`, marked `viewing_as`, while the view still holds; else
     * the view ends (and is recorded) and the admin's own `me` comes back.
     */
    private function viewAs(Request $request, ?array $me): ?array
    {
        $v = ViewAs::current($request);
        if (!$me) {
            ViewAs::end($request, 'signed_out');
            return $me;
        }
        if (!in_array('admin', $me['roles'], true) || (int) $v['by']['id'] !== (int) $me['id']) {
            ViewAs::end($request, 'no_longer_admin');
            return $me;
        }
        if ((int) $v['expires_at'] <= time()) {
            ViewAs::end($request, 'expired');
            return $me;
        }
        try {
            $target = $this->people->find((int) $v['person_id']);
            $them = $target ? $this->meOf($target, null) : null;
        } catch (Throwable $e) {
            Log::error('[view-as] could not load the viewed person: ' . $e->getMessage());
            $them = null;
        }
        if (!$them || in_array('admin', $them['roles'], true)) {
            ViewAs::end($request, 'target_unavailable');
            return $me;
        }
        $request->attributes->set('viewer', $me);
        $them['viewing_as'] = ['by' => ['id' => $me['id'], 'name' => $me['name']],
            'expires_at' => (int) $v['expires_at']];
        return $them;
    }

    /**
     * Swap the session's tokens for fresh ones. ⚠ Several requests from one browser can
     * arrive together with the same refresh token, and Authentik spends it on first use:
     * a lock serialises them and the first one's answer is kept briefly under the OLD
     * token, so the others take it instead of being refused and signed out.
     */
    private function renew(Request $request): bool
    {
        $refresh = $request->session()->get('identity.refresh_token');
        if (!is_string($refresh) || $refresh === '')
            return false;
        $key = 'oidc_renewed:' . hash('sha256', $refresh);
        try {
            $tokens = Cache::lock($key . ':lock', 15)->block(10, function () use ($key, $refresh) {
                $done = Cache::get($key);
                if (is_array($done))
                    return $done;
                $fresh = $this->oidc->refresh($refresh);
                Cache::put($key, $fresh, 120);
                return $fresh;
            });
        } catch (Throwable $e) {
            Log::warning('[identity] could not renew the access token: ' . $e->getMessage());
            return false;
        }
        $request->session()->put('identity.access_token', $tokens['access_token']);
        $request->session()->put('identity.access_expires_at', $tokens['access_expires_at']);
        $request->session()->put('identity.refresh_token', $tokens['refresh_token']);
        return true;
    }
}
