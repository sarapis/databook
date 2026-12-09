<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\SiteReminders;
use Illuminate\Http\Request;

/**
 * /sites/{project}/reminders/stop: the "stop emails about this project" link in an
 * invitation to answer or a reminder (decision 48). The signed link is the authority
 * (App\Custom\SiteReminders), so no sign-in is needed. GET shows a button; POST stops,
 * which is also what a mail client's one-click unsubscribe sends (RFC 8058).
 */
class SiteReminderStop extends Controller
{
    public function show(Request $request, string $project)
    {
        [$email, $sig] = $this->checked($request, $project);
        return response()->view('project-site.reminders-stop', ['project' => $project, 'email' => $email, 'sig' => $sig,
            'stopped' => false, 'pagetitle' => 'Stop emails'])->header('Cache-Control', 'no-store');
    }

    public function stop(Request $request, string $project)
    {
        [$email, $sig] = $this->checked($request, $project);
        [$status] = DatabookAPI::adminReq('/project-sites/_reminders/stop', 'post', ['project' => $project, 'email' => $email], 15);
        abort_unless($status === 200, 503, 'The request could not be recorded just now. Please try the link again shortly.');
        return response()->view('project-site.reminders-stop', ['project' => $project, 'email' => $email, 'sig' => $sig,
            'stopped' => true, 'pagetitle' => 'Emails stopped'])->header('Cache-Control', 'no-store');
    }

    private function checked(Request $request, string $project): array
    {
        $email = mb_strtolower($request->textInput('e', ''));
        $sig = $request->textInput('s', '');
        abort_unless(preg_match('/^[a-z0-9][a-z0-9\-]{0,62}$/', $project) && SiteReminders::valid($project, $email, $sig), 403,
                     'This link is not valid. Use the link in the email as it was sent.');
        return [$email, $sig];
    }
}
