<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Identity\People;
use App\Mail\ReportFixedMail;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Log;
use Illuminate\Support\Facades\Mail;

/**
 * "Report a problem with this page" (owner, 2026-10-30; docs/REPORT-A-PROBLEM-PLAN.md).
 *
 *   POST /report-a-problem   the panel's send (sub/report-problem, js/db-report.js): JSON in, JSON out
 *   GET  /my/reports         301 to /my/contributions#reports, where a person's reports are listed
 *
 * ⚠ A pure client of the api's one reader (routers/page_reports.py), which checks every
 * value, the person and the limits, and decides the report's project from its page.
 * Nothing is re-checked here beyond the shape: a rule in two places drifts.
 *
 * When a reviewer marks a report Fixed (Review::decide, queue page-reports), notifyFixed()
 * emails the reporter at their own account address, which never leaves the accounts
 * database for the api.
 */
class PageReport extends Controller
{
    private const NO_STORE = ['Cache-Control' => 'private, no-store'];
    private const FIELDS = ['category', 'message', 'page_path', 'target_kind', 'target_id', 'target_text', 'target_locator'];

    public function store(Request $request)
    {
        abort_unless(config('identity.enabled'), 404);
        $payload = [];
        foreach (self::FIELDS as $f)
            $payload[$f] = is_scalar($request->input($f)) ? $request->textInput($f) : '';
        [$status, $body] = DatabookAPI::adminReq('/page-reports', 'post', $payload, 10);
        if ($status === 200 && is_array($body) && ($body['ok'] ?? false) === true)
            return response()->json(['ok' => true, 'project_label' => (string) ($body['project_label'] ?? '')], 200, self::NO_STORE);
        // The api's own words for a refusal it explains (bad input, a limit, a repeat);
        // a machine failure reads as one, never as the api's internals.
        $explained = in_array($status, [409, 422, 429], true) && is_string($body['detail'] ?? null);
        return response()->json(['ok' => false, 'detail' => $explained ? $body['detail']
            : 'It was not sent. Please try again in a moment.'], $explained ? $status : 503, self::NO_STORE);
    }

    /** The old "Your reports" page: its list is a section of My contributions now. */
    public function mine()
    {
        return redirect()->to(route('my.contributions') . '#reports', 301);
    }

    /** Tell a signed-in reporter their report was fixed. `effect`: the api's answer to the
     *  decision (reviewqueue.PageReportsQueue.on_decision). Never fails the decision. */
    public static function notifyFixed(?array $effect): void
    {
        if (!is_array($effect) || ($effect['notify'] ?? false) !== true || !is_int($effect['person_id'] ?? null))
            return;
        try {
            $person = app(People::class)->find($effect['person_id']);
            if (!$person || empty($person->email))
                return;
            $path = (string) ($effect['page_path'] ?? '/');
            Mail::to($person->email)->send(new ReportFixedMail(
                url(str_starts_with($path, '/') ? $path : '/'), (string) ($effect['about'] ?? ''),
                (string) ($effect['note'] ?? ''), route('my.contributions') . '#reports'));
        } catch (\Throwable $e) {
            // ⚠ The report id only: never the address.
            Log::error('[page-reports] the fixed email for report ' . (int) ($effect['report_id'] ?? 0) . ' was not sent: ' . get_class($e));
        }
    }
}
