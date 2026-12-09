<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\FollowEmailSamples;
use App\Mail\FollowUpdateMail;
use App\Mail\FollowWelcomeMail;
use App\Mail\TitleFollowConfirmMail;
use Illuminate\Http\Request;

/**
 * /admin/emails: the follow emails in one place (owner, 2026-11-25). Each email (confirmation,
 * welcome, digest, right away) rendered with fixed sample data, HTML and plain text, by the same
 * Mailables and views the real sends use (App\Custom\FollowEmailSamples); its subject and its
 * X-Databook-Mail header, which names it in each email's detail in the shared Sarapis Resend log
 * (not a filterable Resend tag: SMTP has none); and how many went in the last 7 and 30
 * days, counted by the api from the follow store (/restricted/follows/stats `emails`: counts only).
 *
 * The emails stay the app's, per reader: each carries signed stop links and, for a list follow, a
 * private list number, so they are never Resend broadcasts. The follow store is the consent record.
 *
 * ⚠ THE LOCK is `workspace:admin` on the route (test_every_admin_route_is_gated_by_the_admin_grant_in_the_app).
 */
class FollowEmailsAdmin extends Controller
{
    /** The counts' rows: api key => [label, how it is counted]. The api's order (modules/follows EMAIL_ROWS). */
    public const ROWS = [
        'confirm_requested' => ['Confirmations requested', 'Follows asked for by email; each sends one confirmation email. A request never confirmed is deleted after 7 days, so the 30-day figure counts only those confirmed or still waiting.'],
        'confirmed' => ['Confirmed', 'Confirmation buttons pressed (a follow made while signed in needs none).'],
        'welcome' => ['Welcomes', 'One per confirmation, sent as it is pressed. A welcome that failed to send is in Sentry, not here.'],
        'digest' => ['Digests sent', 'Daily or weekly digest emails. An email whose every follow has since stopped is no longer counted.'],
        'immediate' => ['Right-away emails sent', 'Retired 2026-12 (one email a day, §3b): none are sent now; this counts the last ones still inside the window.'],
        'stopped' => ['Follows stopped', 'By an email\'s stop link, its one-click header, the manage page, or signed in.'],
    ];

    public const TYPES = ['confirm' => TitleFollowConfirmMail::TYPE, 'welcome' => FollowWelcomeMail::TYPE,
        'digest' => FollowUpdateMail::TYPES['digest'], 'immediate' => FollowUpdateMail::TYPES['immediate']];

    /** GET /admin/emails */
    public function index(Request $request)
    {
        [$status, $body] = DatabookAPI::adminReq('/restricted/follows/stats', 'get', null, 10);
        $emails = $status === 200 && is_array($body['emails'] ?? null) ? $body['emails'] : null;
        $counts = [];
        foreach (self::ROWS as $key => [$label, $how])
            $counts[] = ['key' => $key, 'label' => $label, 'how' => $how,
                'd7' => $emails['7'][$key] ?? null, 'd30' => $emails['30'][$key] ?? null];

        $samples = [];
        foreach (FollowEmailSamples::TYPES as $type => [$label, $when]) {
            $m = FollowEmailSamples::make($type);
            $headers = $m->headers()->text;
            $samples[] = [
                'type' => $type, 'label' => $label, 'when' => $when,
                'subject' => $m->envelope()->subject, 'mailHeader' => $headers[TitleFollowConfirmMail::HEADER] ?? null,
                'oneClick' => isset($headers['List-Unsubscribe-Post']),
                'html' => $m->render(), 'text' => FollowEmailSamples::text($m),
            ];
        }

        return response()->view('admin.emails', [
            'pagetitle' => 'Emails | Admin',
            'counts' => $counts,
            'countsDown' => $emails === null ? ($body['detail'] ?? "HTTP $status") : null,
            'samples' => $samples,
            'me' => $request->attributes->get('me'),
            'noindex' => true,
        ])->header('Cache-Control', 'private, no-store');
    }
}
