<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Identity\Subscriptions;
use App\Mail\UpdatesConfirmMail;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Mail;

/**
 * Keep me updated (docs/PROJECT-UPDATES-PLAN.md §6, owner 2026-11-01/02): a project's
 * subscribers and the Databook list's, from the reader's side. Every rule is
 * App\Identity\Subscriptions'; this checks the form, sends the one email and says what
 * happened. Nothing here logs or flashes an address (flash holds strings only, L13).
 */
class ProjectUpdates extends Controller
{
    private const CHECK_EMAIL = 'Check your email: we sent a link from updates@databook.nyc. Nothing is sent until you click it.';

    public function __construct(private Subscriptions $subs)
    {
    }

    /** The site as the public sees it, with its switches; a 404 where it collects no subscribers. */
    private function site(string $project): array
    {
        $site = DatabookAPI::siteReq('/project-sites/' . rawurlencode($project), 5);
        abort_unless(is_array($site) && isset($site['manifest']['docs']), 404);
        $site = ProjectSite::shapeSite($site, $project);
        abort_unless(ProjectSite::updatesOn($site)['subscribe'], 404);
        return $site;
    }

    /** Tools › Keep me updated: the form on a page of its own. */
    public function form(Request $request, string $project)
    {
        $site = $this->site($project);
        $frame = ProjectSite::frame($site, $project, $request, false);
        if ($frame)
            $frame['here'] = 'Keep me updated';
        $r = response()->view('project-site.subscribe', ['site' => $site, 'active' => 'subscribe', 'frame' => $frame,
            'pagetitle' => 'Keep me updated · ' . $site['name'],
            'subscribed' => $this->subs->isSubscribed($request->attributes->get('me'), $project)]);
        return DatabookAPI::userToken() ? $r->header('Cache-Control', 'private, no-store') : $r;
    }

    public function subscribe(Request $request, string $project)
    {
        $site = $this->site($project);
        $back = redirect()->to(route('project-site.subscribe.form', ['project' => $project]) . '#keep-updated');
        $me = $request->attributes->get('me');
        $detail = ['page' => mb_substr((string) parse_url((string) $request->headers->get('referer'), PHP_URL_PATH), 0, 300)];
        // Signed in: their sign-in proved the address, so no email (D9).
        if ($me && !empty($me['email'])) {
            $this->subs->subscribePerson(['id' => $me['id'] ?? null, 'email' => $me['email']], $project, 'project:' . $project, $detail);
            return $back->with('updates_ok', 'Done: you will get ' . Subscriptions::possessive($site['name']) . ' updates by email.');
        }
        $email = Subscriptions::clean($request->input('email'));
        if ($email === null)
            return $back->withInput($request->only(['email']))->with('updates_error', 'Please give your email address.');
        // Turnstile, checked by the api (it holds the secret), failing CLOSED.
        $token = $request->textInput('cf-turnstile-response', '');
        [$st, $body] = $token !== '' ? DatabookAPI::adminReq('/turnstile/check', 'post',
            ['token' => $token, 'ip' => (string) $request->ip(), 'action' => 'project-updates'], 10) : [0, null];
        if ($st !== 200 || ($body['ok'] ?? false) !== true)
            return $back->withInput($request->only(['email']))->with('updates_error', ($body['reason'] ?? '') === 'not_configured'
                ? 'Signing up by email is not available right now. Please try again later.'
                : 'We could not confirm you are a person. Please try again.');
        if ($hit = $this->subs->overLimit($email, (string) $request->ip()))
            return $back->withInput($request->only(['email']))->with('updates_error', $hit === 'site'
                ? 'Too many signups today. Please try again tomorrow.' : 'Several requests have come recently. Please try again later.');
        $link = $this->subs->request($project, $email, 'project:' . $project, $detail);
        if ($link !== null) {
            try {
                Mail::to($email)->send(new UpdatesConfirmMail(route('updates.confirm', ['token' => $link]), $site['name'],
                    route('project-site', ['project' => $project])));
            } catch (\Throwable $e) {
                report($e);
                return $back->withInput($request->only(['email']))->with('updates_error', 'We could not send the email. Please try again later.');
            }
        }
        return $back->with('updates_ok', self::CHECK_EMAIL);
    }

    /** The emailed link: a button, so a mail scanner opening it confirms nothing. */
    public function confirmForm(string $token)
    {
        return response()->view('updates.done', ['pagetitle' => 'Confirm your email', 'state' => 'confirm',
            'action' => route('updates.confirm.post', ['token' => $token]), 'noindex' => true])->header('Cache-Control', 'private, no-store');
    }

    /**
     * Confirmed: the address gets the lists it asked for. Then the reader is signed in, as the
     * owner asked: with an account, through sign-in; without one, through sign-up with the
     * address already proved (an invitation's link, App\Identity\Invitations::linkFor).
     */
    public function confirm(Request $request, string $token)
    {
        $done = $this->subs->confirm($token);
        if ($done === null)
            return response()->view('updates.done', ['pagetitle' => 'This link has expired', 'state' => 'expired', 'noindex' => true], 404)
                ->header('Cache-Control', 'private, no-store');
        $project = Subscriptions::projectOf($done['list']);
        $site = $project !== null ? route('project-site', ['project' => $project]) : url('/');
        $me = $request->attributes->get('me');
        if ($project === null || ($me && mb_strtolower((string) ($me['email'] ?? '')) === $done['email']) || !config('identity.enabled'))
            return response()->view('updates.done', ['pagetitle' => 'You are subscribed', 'state' => 'confirmed',
                'site' => $site, 'project' => $project, 'noindex' => true])->header('Cache-Control', 'private, no-store');
        if ($done['person_id'])
            return redirect()->route('identity.signin', ['return' => parse_url($site, PHP_URL_PATH)]);
        $signup = app(\App\Identity\Invitations::class)->linkFor($done['email']);
        return $signup ? redirect()->away($signup) : redirect()->route('identity.signin', ['return' => parse_url($site, PHP_URL_PATH)]);
    }

    /** An email's stop link: a button (GET), and the stop itself (POST, or a mail client's one-click, RFC 8058). */
    public function stopForm(int $id, string $sig)
    {
        $row = $this->subs->byStopLink($id, $sig);
        abort_unless($row, 404);
        return response()->view('updates.done', ['pagetitle' => 'Stop these emails', 'state' => 'stop', 'list' => $this->label($row->list),
            'action' => route('updates.stop.post', ['id' => $id, 'sig' => $sig]), 'noindex' => true])->header('Cache-Control', 'private, no-store');
    }

    public function stop(int $id, string $sig)
    {
        $row = $this->subs->byStopLink($id, $sig);
        abort_unless($row, 404);
        $this->subs->stop($id, 'link');
        return response()->view('updates.done', ['pagetitle' => 'Emails stopped', 'state' => 'stopped', 'list' => $this->label($row->list),
            'noindex' => true])->header('Cache-Control', 'private, no-store');
    }

    /** /my/account › Email: one list on or off, or every Databook email off. */
    public function setting(Request $request)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 401);
        $to = redirect()->to(route('my.notifications') . '#lists');
        if ($request->input('all') === 'off') {
            foreach ($this->subs->forPerson($me) as $r)
                if (!$r->unsubscribed_at)
                    $this->subs->stop($r->id, 'settings');
            return $to->with('emailNotice', 'Every one of these is stopped.');
        }
        $list = $request->textInput('list');
        $on = $request->input('on') === '1';
        abort_unless($this->subs->setForPerson($me, $list, $on), 404);
        return $to->with('emailNotice', ($on ? 'You get ' : 'Stopped: ') . $this->label($list) . '.');
    }

    /** A list's name as its subscribers read it. */
    public static function labelFor(string $list): string
    {
        if ($list === Subscriptions::UPDATES)
            return 'Databook Updates';
        $p = Subscriptions::projectOf($list);
        return $p === null ? 'Databook\'s newsletter' : ((\App\Custom\WorkspaceProjects::labels()[$p] ?? $p) . ' updates');
    }

    private function label(string $list): string
    {
        return self::labelFor($list);
    }
}
