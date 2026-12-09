<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\WorkspaceMoves;
use Illuminate\Http\Request;

/**
 * Research on an upcoming solicitation's brief (docs/UPCOMING-SOLICITATIONS-PLAN.md PR 3a):
 * saving one of the person's own Ask answers as evidence, and removing it. ACTIONS only:
 * the brief itself is read in its Opportunities entry's Workspace dossier
 * (OpportunitiesWorkspace, through App\Custom\OpportunityDossier; docs/OPPORTUNITIES-PLAN.md
 * step 6), which replaced the Upcoming solicitations task's pages. A pure client of the
 * api's /solicitation-briefs, which checks the volunteer grant itself.
 */
class SolicitationBriefs extends Controller
{
    /** POST /review/solicitations/{epin}/evidence: save one of the person's own Ask answers
     *  as evidence for a check or question (from the chat page, as JSON). */
    public function saveEvidence(Request $request, string $epin)
    {
        $payload = ['record_id' => (int) $request->input('record_id'), 'question_id' => $request->textInput('question_id')];
        [$s, $b] = DatabookAPI::adminReq('/solicitation-briefs/' . rawurlencode($epin) . '/evidence', 'post', $payload, 15);
        return response()->json(is_array($b) ? $b : ['detail' => 'unavailable'], $s ?: 503);
    }

    /** POST /review/solicitations/{epin}/evidence/{evidence}/remove (a button in the dossier). */
    public function removeEvidence(Request $request, string $epin, string $evidence)
    {
        [$s] = DatabookAPI::adminReq('/solicitation-briefs/' . rawurlencode($epin) . '/evidence/' . (int) $evidence . '/remove', 'post', null, 15);
        return redirect(WorkspaceMoves::solicitation($epin))
            ->with($s === 200 ? 'review_ok' : 'review_error', $s === 200 ? 'Removed from your evidence.' : "That couldn't be removed just now.");
    }
}
