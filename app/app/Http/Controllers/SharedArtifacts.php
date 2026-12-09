<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\SharedPage;
use Illuminate\Http\Request;

/**
 * A shared artifact's page, /artifact/{token} (design study 2026-11-21, phase C2): the version
 * its owner pinned, drawn from the api's public_page through layouts/shared and SharedPage's
 * strict headers. The token is the link's key: it goes to the api in a POST body (never an
 * address the api logs), and every miss (stopped, taken down, unknown, restricted) is the
 * same plain 404, which carries the same headers.
 *
 * A `link` share is for signed-in Databook users: a signed-out viewer is sent to sign in and
 * back. A report (POST /artifact/{token}/report) names the artifact, never the link
 * (pagereports target kind `artifact`), and needs a signed-in person, like every report.
 * Tests\Feature\AskTest (C2).
 */
class SharedArtifacts extends Controller
{
    public const TOKEN = '[A-Za-z0-9_\-]{43}';
    private const CATEGORIES = ['wrong-figure', 'wrong-name', 'missing', 'broken', 'other'];

    private function on(): bool
    {
        return (bool) (config('identity.enabled') && config('ask.enabled'));
    }

    private function gone()
    {
        return SharedPage::respond(view('shared.gone', ['pagetitle' => 'Not found']), 404);
    }

    /**
     * A link that needs a signed-in viewer (U9): a page that says so, never a silent redirect;
     * while an admin views as someone, no Sign in button (the link cannot be opened as them).
     */
    public static function signinNeeded(Request $request, bool $members = false)
    {
        $signin = \App\Identity\ViewAs::active() ? null : route('identity.signin', ['return' => $request->getRequestUri()]);
        return SharedPage::respond(view('shared.signin', ['pagetitle' => 'Sign in', 'signin' => $signin,
                                                          'members' => $members]), 401);
    }

    /** [status, body] of the api's read of this link. */
    private function read(string $token): array
    {
        return DatabookAPI::keyReq('/ask/shared/artifact', ['token' => $token], 10);
    }

    /** GET /artifact/{token} */
    public function show(Request $request, string $token)
    {
        if (!$this->on())
            return $this->gone();
        [$s, $b] = $this->read($token);
        if ($s === 401)
            return self::signinNeeded($request);
        if ($s === 404)
            return $this->gone();
        $page = $s === 200 ? SharedPage::fromApi($b['page'] ?? null) : null;
        if (!$page)
            return SharedPage::respond(view('shared.gone', ['pagetitle' => 'Unavailable', 'unavailable' => true]), 503);
        return SharedPage::respond(view('shared.artifact', [
            'page' => $page,
            // U3: a copy is offered to whoever could change it in Ask Databook, and to a signed-out
            // reader (who is told it needs that); never to a signed-in person Ask is not open to.
            'copyUrl' => !$request->attributes->get('me') || AskArtifacts::mayAsk() !== false ? route('shared.artifact.copy', ['token' => $token]) : null,
            'report' => ['url' => route('shared.artifact.report', ['token' => $token]),
                         'signedIn' => (bool) $request->attributes->get('me'),
                         'signin' => route('identity.signin', ['return' => $request->getRequestUri()]),
                         'categories' => self::CATEGORIES],
            'pagetitle' => $page['title'],
        ]));
    }

    /**
     * GET /preview/{token} (C3): a preview link, a frozen copy of one version handed to a
     * reviewer. Not a publication: the bar says so and when it expires. A restricted
     * artifact's link also needs a signed-in member of its project (the api decides); every
     * other miss is the same 404.
     */
    public function preview(Request $request, string $token)
    {
        // A site's preview of its drafts (D4) does not need Ask Databook: with it off, a key can
        // only be a site's.
        if (!$this->on())
            return app(ProjectSite::class)->tokenPreview($request, $token);
        [$s, $b] = DatabookAPI::keyReq('/ask/shared/preview', ['token' => $token], 10);
        // Not an artifact's link: perhaps a site's preview of its drafts (D4; one table, two kinds).
        if ($s === 404)
            return app(ProjectSite::class)->tokenPreview($request, $token);
        if ($s === 401)
            return self::signinNeeded($request, true);
        $page = $s === 200 ? SharedPage::fromApi($b['page'] ?? null) : null;
        if (!$page)
            return SharedPage::respond(view('shared.gone', ['pagetitle' => 'Unavailable', 'unavailable' => true]), 503);
        $until = SharedPage::date($b['expires_at'] ?? null);
        $members = ($b['audience'] ?? '') === 'members';
        return SharedPage::respond(view('shared.artifact', [
            'page' => $page,
            'bar' => 'Preview shared by its author · not published' . ($members ? ' · for project members only' : '')
                . ($until ? ' · this link expires ' . $until : ''),
            'pagetitle' => 'Preview: ' . $page['title'],
        ]));
    }

    /**
     * POST /artifact/{token}/copy (E4, Claude's "Customize"): a signed-in viewer copies what the
     * link shows into their own Artifacts. Signed out: sign in, then back to the page.
     */
    public function copy(Request $request, string $token)
    {
        if (!$this->on())
            return $this->gone();
        if (!$request->attributes->get('me'))
            return SharedPage::headers(redirect()->route('identity.signin', ['return' => '/artifact/' . $token]));
        $may = AskArtifacts::mayAsk();
        if ($may !== true)                          // U3: a copy they could never change or find again; C5: or unknown
            return SharedPage::headers(redirect()->to('/artifact/' . $token . '#copy')
                ->with('copyError', $may === false ? 'A copy is changed in Ask Databook, which is not open to your account yet.'
                    : 'Ask Databook could not be checked just now, so nothing was copied. Try again shortly.'));
        [$s, $b] = DatabookAPI::adminReq('/ask/shared/artifact/copy', 'post', ['token' => $token], 15);
        if ($s === 404)
            return $this->gone();
        $id = $s === 201 && is_string($b['artifact']['id'] ?? null) && preg_match('/^' . AskArtifacts::ID . '$/', $b['artifact']['id'])
            ? $b['artifact']['id'] : null;
        if ($id)
            return redirect()->route('ask.artifact', ['artifact' => $id])
                ->with('askStatus', 'Copied into your Artifacts. It is yours: change it, share it or delete it.');
        $why = $s === 429 && is_string($b['detail'] ?? null) ? $b['detail'] : 'It could not be copied just now. Try again shortly.';
        // U16: beside the Copy button, never inside "Report a problem".
        return SharedPage::headers(redirect()->to('/artifact/' . $token . '#copy')->with('copyError', $why));
    }

    /**
     * GET /artifact/{token}/embed (design study 2026-11-21, E2): the shared page, bare, for an
     * <iframe> on the sites its owner listed. Served WITHOUT a session, cookies or a signed-in
     * viewer (routes: withoutMiddleware), so it sets nothing in a reader's browser and acts as
     * no one. Only a share for anyone with the link, with at least one site; framed only by
     * those sites (its CSP frame-ancestors). Every miss is the same plain 404.
     */
    public function embed(string $token)
    {
        $gone = fn () => SharedPage::respond(view('shared.gone', ['pagetitle' => 'Not found']), 404);
        if (!$this->on())
            return $gone();
        [$s, $b] = $this->read($token);
        $origins = $s === 200 && ($b['level'] ?? '') === 'public' && is_array($b['embed_origins'] ?? null)
            ? array_values(array_filter($b['embed_origins'], fn ($o) => is_string($o) && preg_match('#^https://[a-z0-9.\-]+(:[0-9]{1,5})?$#', $o)))
            : [];
        // S11: the api failing (a restart) is not "this was withdrawn": a plain "try again" any
        // site may frame (it shows nothing of the artifact), never the 404's words.
        if (!in_array($s, [200, 401, 404], true)) {
            $r = SharedPage::respond(view('shared.gone', ['pagetitle' => 'Unavailable', 'unavailable' => true]), 503);
            $r->headers->set('Content-Security-Policy', str_replace("frame-ancestors 'self'", 'frame-ancestors https:', SharedPage::CSP));
            return $r;
        }
        $page = $origins ? SharedPage::fromApi($b['page'] ?? null) : null;
        if (!$page)
            return $gone();
        $r = SharedPage::respond(view('shared.embed', ['page' => $page, 'full' => route('shared.artifact', ['token' => $token]),
                                                       'pagetitle' => $page['title']]));
        $r->headers->set('Content-Security-Policy', str_replace("frame-ancestors 'self'", 'frame-ancestors ' . implode(' ', $origins), SharedPage::CSP));
        return $r;
    }

    /** POST /artifact/{token}/report {category, message}: a report about this artifact, not its link. */
    public function report(Request $request, string $token)
    {
        if (!$this->on())
            return $this->gone();
        if (!$request->attributes->get('me'))
            return SharedPage::headers(redirect()->route('identity.signin', ['return' => '/artifact/' . $token]));
        [$s, $b] = $this->read($token);
        $id = $s === 200 && is_string($b['artifact_id'] ?? null) ? $b['artifact_id'] : null;
        if ($id === null && !in_array($s, [401, 404], true))      // S11: the api failed, the page did not go
            return SharedPage::headers(redirect()->to('/artifact/' . $token . '#report')->withInput()
                ->with('reportError', 'Your report could not be sent just now. Try again in a few minutes.'));
        if ($id === null)
            return $this->gone();
        $category = in_array($request->textInput('category'), self::CATEGORIES, true) ? $request->textInput('category') : 'other';
        [$rs, $rb] = DatabookAPI::adminReq('/page-reports', 'post', [
            'category' => $category,
            'message' => (string) $request->textInput('message', ''),
            'page_path' => '/artifact',                       // never the link: it is a key
            'target_kind' => 'artifact',
            'target_id' => 'artifact/' . $id,
            'target_text' => mb_substr((string) ($b['page']['title'] ?? ''), 0, 200),
            'target_locator' => '',
        ], 10);
        $ok = $rs === 200 && ($rb['ok'] ?? false) === true;
        $words = $ok ? 'Thank you: your report was sent to Databook\'s reviewers.'
            : (in_array($rs, [409, 422, 429], true) && is_string($rb['detail'] ?? null) ? $rb['detail'] : 'It was not sent. Please try again in a moment.');
        return SharedPage::headers(redirect()->to('/artifact/' . $token . '#report')->with($ok ? 'reportOk' : 'reportError', $words));
    }
}
