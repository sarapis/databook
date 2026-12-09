<?php

namespace App\Http\Controllers;

use App\Identity\ViewAs as Views;
use Illuminate\Http\Request;

/**
 * View as (App\Identity\ViewAs): /admin/view-as, where an admin picks a person and
 * sees Databook as they see it, read-only, for up to an hour; and /view-as/stop, the
 * bar's one-click exit.
 *
 * /admin/view-as carries the `workspace:admin` gate (routes/web.php), checked here
 * against the REAL person: while a view is in progress `me` is the viewed person, who
 * is never an admin, so the gate answers 403 like every other admin surface. Ending a
 * view lives outside /admin for that reason: the viewed person's `me` must reach it.
 */
class ViewAs extends Controller
{
    public function __construct(private Views $views)
    {
    }

    /** GET /admin/view-as: find a person to view as, and the record of past views. */
    public function index(Request $request)
    {
        abort_unless(config('identity.enabled'), 404);
        $me = $request->attributes->get('me');
        $q = mb_substr($request->textQuery('q', ''), 0, 100);
        return view('admin.view-as', [
            'q' => $q,
            'people' => $this->views->candidates($q, (int) $me['id']),
            'recent' => $this->views->recent(),
            'minutes' => Views::MINUTES,
            'pagetitle' => 'View as',
        ]);
    }

    /** POST /admin/view-as: start viewing as one person, then land on their dashboard. */
    public function start(Request $request)
    {
        abort_unless(config('identity.enabled'), 404);
        $data = $request->validate(['person_id' => 'required|integer|min:1']);
        $me = $request->attributes->get('me');
        if ($why = $this->views->start($request, $me, (int) $data['person_id']))
            return redirect()->route('admin.view-as')->with('view_as_error', $why);
        return redirect()->route('my.dashboard');
    }

    /** POST /view-as/stop: end the view (if any) and go back to the picker as yourself. */
    public function stop(Request $request)
    {
        abort_unless(config('identity.enabled'), 404);
        $was = Views::current($request);
        Views::end($request, 'stopped');
        return $was ? redirect()->route('admin.view-as') : redirect()->route('my.dashboard');
    }
}
