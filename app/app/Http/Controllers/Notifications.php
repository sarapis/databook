<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\NoticeLinks;
use Illuminate\Http\Request;

/**
 * /my/notifications (docs/CONTRIBUTION-LOOP-PLAN.md §5.5; owner, 2026-11-02): every email
 * Databook sends a person, each with its switch. What happened with their contributions
 * (per kind, and per project: Immediately · Daily digest · Off), the weekly reminders of
 * questions waiting on them (per project), and the newsletter and project lists. What they follow, and
 * the email about it, is Following's alone (Board 7; design review 2026-12-03 M9): this page links there.
 * A PURE CONSUMER of the api (routers/person_notices.py), which holds the choices and checks every save.
 *
 * /notifications/stop/{person}/{sig}: the email's "stop all of these" link. The signed link
 * is the authority (App\Custom\NoticeLinks), so no sign-in; POST is also what a mail
 * client's one-click unsubscribe sends (RFC 8058).
 */
class Notifications extends Controller
{
    public function show()
    {
        [$code, $body] = DatabookAPI::adminReq('/notices/settings', 'get', null, 10);
        $settings = $code === 200 && is_array($body) ? $body : null;
        $me = request()->attributes->get('me');
        // What they follow is Following's alone (Board 7's footnote; design review 2026-12-03 M9): this page links there.
        // The lists an address is on are private to the person, like their saved address: a view
        // never reads them (review 2026-11-20 L29; App\Identity\ViewAs).
        $listsHidden = \App\Identity\ViewAs::active();
        return response()->view('my.notifications', ['settings' => $settings, 'pagetitle' => 'Notification settings',
            // The newsletter and projects' updates (docs/PROJECT-UPDATES-PLAN.md): the app's own lists.
            'listsHidden' => $listsHidden,
            'subscriptions' => $me && !$listsHidden ? app(\App\Identity\Subscriptions::class)->forPerson($me) : []])
            ->header('Cache-Control', 'no-store, private');
    }

    public function save(Request $request)
    {
        $allowed = ['immediate', 'digest', 'off', 'default'];
        $pick = fn ($v) => in_array($v, $allowed, true) ? $v : 'default';
        $choices = [['project' => '', 'kind' => '*', 'delivery' => $pick($request->input('everything'))]];
        foreach ((array) $request->input('kind', []) as $kind => $v)
            if (is_string($kind))
                $choices[] = ['project' => '', 'kind' => $kind, 'delivery' => $pick($v)];
        foreach ((array) $request->input('project', []) as $project => $v)
            if (is_string($project))
                $choices[] = ['project' => $project, 'kind' => '*', 'delivery' => $pick($v)];
        [$code, $body] = DatabookAPI::adminReq('/notices/settings', 'put', ['choices' => $choices], 10);
        $back = redirect()->route('my.notifications');
        if ($code !== 200)
            return $back->with('notifications_error', is_string($body['detail'] ?? null) ? $body['detail'] : 'Your choices were not saved. Please try again.');
        return $back->with('notifications_ok', 'Saved.');
    }

    /** Save what they follow: each follow's delivery, the ones to stop, and the digest cadence. */
    /** Save what they follow: each follow's delivery, which changes (opt[id][...]), a list position's
     *  number and margin, the ones to stop, and the digest cadence. From /my/following or here. */
    public function following(Request $request)
    {
        $ok = true;
        $stops = array_keys(array_filter((array) $request->input('stop', []), fn ($v) => (string) $v === '1'));
        $opts = (array) $request->input('opt', []);
        $nos = (array) $request->input('list_no', []);
        $margins = (array) $request->input('margin', []);
        foreach ((array) $request->input('delivery', []) as $id => $d) {
            if (!ctype_digit((string) $id))
                continue;
            if (in_array($id, $stops)) {
                $change = ['stop' => true];
            } else {
                $change = ['delivery' => (string) $d];
                if (is_array($opts[$id] ?? null))
                    $change['options'] = array_map(fn ($v) => (string) $v === '1', $opts[$id]);
                if (isset($nos[$id]) && trim((string) $nos[$id]) !== '')
                    $change['params'] = ['list_no' => trim((string) $nos[$id]), 'margin' => (int) ($margins[$id] ?? 25)];
            }
            [$c] = DatabookAPI::adminReq('/follows/mine/' . (int) $id, 'post', $change, 10);
            $ok = $ok && $c === 200;
        }
        // Daily, Weekly or No email (FOLLOWING-EXPANSION-PLAN §3b): "none" was dropped here, so a
        // signed-in "No email" said "Saved." and the email kept coming (review 12-02).
        if (in_array($request->input('cadence'), ['daily', 'weekly', 'none'], true)) {
            [$c] = DatabookAPI::adminReq('/follows/cadence', 'put', ['cadence' => $request->input('cadence')], 10);
            $ok = $ok && $c === 200;
        }
        // Following owns the follows (Board 7; design review 2026-12-03 M9): every save lands back there, at the card
        // it came from (`at`, a follow id) or the email's own choice. Notifications no longer lists them.
        $at = $request->textInput('at');
        $back = route('my.following') . ($stops ? '' : (ctype_digit($at) && strlen($at) <= 12 ? '#f' . $at : ($at === 'email' ? '#your-email' : '')));
        return redirect()->to($back)->with($ok ? 'notifications_ok' : 'notifications_error',
            $ok ? ($stops ? 'Stopped. It no longer reaches your Feed or your email.' : 'Saved.') : 'Some of that was not saved. Please try again.');
    }

    public function reminders(Request $request)
    {
        [$code] = DatabookAPI::adminReq('/notices/settings/reminders', 'post',
            ['project' => $request->textInput('project', ''), 'stopped' => $request->boolean('stopped')], 10);
        return redirect()->route('my.notifications')->with($code === 200 ? 'notifications_ok' : 'notifications_error',
            $code === 200 ? 'Saved.' : 'That was not saved. Please try again.');
    }

    public function stopForm(int $person, string $sig)
    {
        abort_unless(NoticeLinks::valid($person, $sig), 403, 'This link is not valid. Use the link in the email as it was sent.');
        return response()->view('notifications-stop', ['person' => $person, 'sig' => $sig, 'stopped' => false,
            'pagetitle' => 'Stop emails'])->header('Cache-Control', 'no-store');
    }

    public function stop(int $person, string $sig)
    {
        abort_unless(NoticeLinks::valid($person, $sig), 403, 'This link is not valid. Use the link in the email as it was sent.');
        [$code] = DatabookAPI::adminReq('/notices/stop-all', 'post', ['person_id' => $person], 15);
        abort_unless($code === 200, 503, 'The request could not be recorded just now. Please try the link again shortly.');
        return response()->view('notifications-stop', ['person' => $person, 'sig' => $sig, 'stopped' => true,
            'pagetitle' => 'Emails stopped'])->header('Cache-Control', 'no-store');
    }
}
