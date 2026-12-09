<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;

/**
 * A contract sender's email address, for ADMINS ONLY (owner, 2026-10-21; since
 * 2026-10-30 every report is triaged in the Workspace queue `page-reports`,
 * docs/REPORT-A-PROBLEM-PLAN.md).
 *
 *   /admin/reports/{id}/reply-to   the address a signed-out contract sender gave
 *   /admin/contract-messages       301 to the queue (its old home)
 *
 * The queue's items never carry the address; they link here. The read goes through the
 * api's one reader (routers/page_reports.py), which checks the person's admin grant
 * again. The address is shown here and nowhere else. Nothing here is cached.
 */
class ReportsAdmin extends Controller
{
    private const NO_STORE = ['Cache-Control' => 'private, no-store', 'X-Robots-Tag' => 'noindex, nofollow'];

    public function replyTo(int $id)
    {
        abort_unless(config('identity.enabled'), 404);
        [$status, $body] = DatabookAPI::adminReq('/restricted/page-reports/' . $id . '/reply-to', 'get', null, 15);
        abort_if($status === 404, 404);
        $ok = $status === 200 && is_array($body);
        return response()->view('admin.report-reply-to', [
            'pagetitle' => 'Reply to a report',
            'id'        => $id,
            'report'    => $ok ? $body : null,
        ])->withHeaders(self::NO_STORE);
    }

    /** The contract messages' old page: the queue is their home now. */
    public function moved()
    {
        return redirect()->route('review.queue', ['queue' => 'page-reports'], 301);
    }
}
