<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Http\Middleware\RequireWorkspaceRole;
use Illuminate\Http\Request;

/**
 * What a person sent (docs/VOLUNTEER-ANNOTATION-PLAN.md §5): /my/contributions lists it
 * and where each stands, for every signed-in person, reports of a problem included. New contributions on a
 * contract or a solicitation go through its Opportunities entry's "Add to this entry"
 * (docs/OPPORTUNITIES-PLAN.md §4.2, the one form; the old queue dialog that posted to
 * /contribute went with the Renewal review task, step 6).
 *
 * ⚠ A pure client of the api (`/annotate/*`), which checks every value, every
 * grant and the rate limit itself and acts as the verified person. Nothing is
 * re-checked here beyond the shape of the form: a rule in two places drifts.
 *
 * ⚠ 404 while identity is off, like every identity route: there is no person to
 * credit, and the api would refuse anyway.
 */
class Contribute extends Controller
{
    /**
     * What the contributor is told after a correction or note is saved: the TRUTH
     * of where it stands. A trusted volunteer's (their grant names
     * contract-annotations) is published at once; anyone else's waits for a
     * reviewer (owner, 2026-10-08). The api says which (`submission.trusted`).
     */
    public static function sentMessage($body, string $followUp): string
    {
        $trusted = is_array($body) && !empty($body['submission']['trusted']);
        return $trusted
            ? 'Thanks. Published (trusted): it shows on the site now. A reviewer may spot-check it; ' . $followUp
            : 'Thanks. Waiting for a reviewer: a reviewer will look at it; ' . $followUp;
    }

    public function mine(Request $request)
    {
        abort_unless(config('identity.enabled'), 404);
        // ONE page for everything a person sent (owner, 2026-10-30), open to every signed-in
        // person. A volunteer's own lists (notes on contracts, answers to data tasks) are
        // asked only for a volunteer: the api serves them to nobody else.
        $volunteer = RequireWorkspaceRole::holds($request->attributes->get('me')['roles'] ?? [], 'volunteer');
        $contributions = $answers = [];
        if ($volunteer) {
            [$status, $body] = DatabookAPI::adminReq('/annotate/mine');
            // Their answers to data tasks (docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.2).
            [$aStatus, $aBody] = DatabookAPI::adminReq('/review/answers/mine');
            $contributions = $status === 200 ? ($body['contributions'] ?? []) : null;
            $answers = $aStatus === 200 ? ($aBody['answers'] ?? []) : null;
        }
        // Their answers and comments on project sites (docs/PROJECT-SITES-PLAN.md phase 2).
        [$sStatus, $sBody] = DatabookAPI::adminReq('/project-sites/comments/mine');
        // The problems they reported with a page (routers/page_reports.py; was /my/reports).
        [$rStatus, $rBody] = DatabookAPI::adminReq('/page-reports/mine', 'get', null, 10);
        // Everything above, counted all time by where it stands: the line the Feed's rail prints too.
        [$tStatus, $tBody] = DatabookAPI::adminReq('/review/contributions/totals', 'get', null, 10);
        return response()->view('my.contributions', [
            'pagetitle'     => 'My contributions',
            'volunteer'     => $volunteer,
            'contributions' => $contributions,
            'answers'       => $answers,
            'siteComments'  => $sStatus === 200 ? ($sBody['comments'] ?? []) : null,
            'reports'       => $rStatus === 200 && is_array($rBody['reports'] ?? null) ? $rBody['reports'] : null,
            'totals'        => $tStatus === 200 ? \App\Custom\ContributionTotals::parts($tBody['totals'] ?? null) : null,
        ])->withHeaders(['Cache-Control' => 'private, no-store']);
    }
}
