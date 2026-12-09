<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use Illuminate\Http\Request;

/**
 * Contracts worth a closer look (owner, 2026-10-19; the Procurement Integrity project).
 *
 *   /procurement/review-priority   City contracts rated by where more attention could go,
 *                                  highest first, each with a plain explanation
 *
 * PUBLIC. It points to contracts worth reviewing and never calls or implies wrongdoing:
 * test_review_priority.py keeps accusatory words out of this page, its api
 * (routers/review_priority.py) and the rules (api/modules/reviewpriority.py).
 */
class ReviewPriorityController extends Controller
{
    public function index(Request $request)
    {
        $indicator = $request->textInput('indicator', '');
        $agency = $request->textInput('agency_id', '');
        $page = max(1, (int) $request->input('page', 1));
        $query = http_build_query(array_filter([
            'indicator' => $indicator, 'agency_id' => $agency, 'page' => $page, 'per_page' => 50,
        ], fn ($v) => $v !== '' && $v !== null));
        $data = DatabookAPI::reqOCE("/oce/review-priority?{$query}", 30);
        $ok = is_array($data) && ($data['available'] ?? false);
        return view('procurement.review_priority', [
            'pagetitle' => 'Contracts worth a closer look',
            'metaDescription' => 'New York City contracts whose records raise a question worth a closer look, each with the reason and its source.',
            'data' => $ok ? $data : null,
            'method' => is_array($data) ? ($data['method'] ?? null) : null,
            'indicator' => $indicator,
            'agency' => $agency,
            'page' => $page,
        ]);
    }

    /**
     * Add context to a listed contract (owner, 2026-10-19): the vendor, the agency, a
     * researcher, anyone signed in. Moderated: nothing shows on the list until a reviewer
     * accepts it. A pure client of the api (`/annotate/review/{id}`), which checks the
     * contract is listed, the role, the length and the link, and acts as the person.
     */
    public function contextForm(string $id)
    {
        abort_unless(config('identity.enabled'), 404);
        $c = DatabookAPI::reqOCE('/oce/review-priority/contract/' . rawurlencode($id), 10);
        abort_unless(is_array($c) && ($c['available'] ?? false) && ($c['score'] ?? 0) > 0, 404);
        return view('procurement.review_priority_context', [
            'pagetitle' => "Add context to {$id}",
            'id' => $id,
            'listing' => $c,
            'roles' => ['vendor' => 'The vendor', 'agency' => 'The agency', 'researcher' => 'A researcher', 'other' => 'Someone else'],
        ]);
    }

    public function contextStore(Request $request, string $id)
    {
        abort_unless(config('identity.enabled'), 404);
        [$status, $body] = DatabookAPI::adminReq('/annotate/review/' . rawurlencode($id), 'post', [
            'value'      => $request->textInput('role', ''),
            'body'       => $request->textInput('body', ''),
            'source_url' => $request->textInput('source_url', ''),
        ]);
        $back = route('procurement.review-priority.context', ['id' => $id]);
        if ($status !== 200) {
            $why = is_array($body) && is_string($body['detail'] ?? null)
                ? $body['detail'] : 'Your context was not saved. Please try again.';
            return redirect($back)->withInput()->with('context_error', $why);
        }
        return redirect($back)->with('context_ok',
            'Thank you. A reviewer will read it, and once accepted it is shown beside this contract on the list.');
    }
}
