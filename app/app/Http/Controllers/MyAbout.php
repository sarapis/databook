<?php

namespace App\Http\Controllers;

use App\Identity\AboutMe;
use App\Identity\YourPlace;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;

/**
 * /my/about, About Me (docs/WORKSPACE-PLAN.md §6, owner 2026-12-01): the person's own details, all
 * private. Their name, Public credit (moved here from /my/account; it still posts to identity.credit),
 * a one-line summary of Home linking to Where I Live (edited there, never here), and What you know:
 * topics, languages and the consent switch (App\Identity\AboutMe, accounts DB). Email, sign-in,
 * download and delete stay on /my/account.
 */
class MyAbout extends Controller
{
    public function show(Request $request)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        // Private to the person: a view never opens what they told us (review 2026-11-14 M2; App\Identity\ViewAs).
        $hidden = \App\Identity\ViewAs::active($request);
        $public = (bool) DB::connection('accounts')->table('person')->where('id', $me['id'])->value('public_attribution');
        return response()->view('my.about', [
            'pagetitle' => 'About me',
            'publicCredit' => $public,
            'hidden' => $hidden,
            'place' => $hidden ? null : YourPlace::of((int) $me['id']),
            'otherPlaces' => $hidden ? 0 : max(0, count(\App\Identity\Places::all((int) $me['id'])) - 1),
            // The job is passed in, as Work passes it: a saved job alone means "I work for the City" there,
            // so it does here too (re-review 2026-12-04, N13).
            'situation' => $situation = ($hidden ? [] : \App\Identity\YourWork::situationOf((int) $me['id'], $job = \App\Identity\YourWork::of((int) $me['id']))
                + ['job' => $job]),
            'workNames' => $hidden ? [] : self::workNames($situation),
            'about' => $hidden ? null : AboutMe::of((int) $me['id']),
        ])->header('Cache-Control', 'no-store, private');
    }

    /**
     * The names behind the Work line (design re-review 2026-12-04, N13): the saved job's title and
     * agency, the first wanted title and the picked company, read the way /my/work reads them (the
     * title profiles and the vendor's register row, in one short burst; the agency from Work's own
     * list). Only the codes and the supplier id go to the api, never the rate. A part that cannot be
     * read is null, and the page falls back to its plain wording for that part.
     */
    public static function workNames(array $sit): array
    {
        $out = ['job_title' => null, 'job_org' => null, 'wanted' => null, 'vendor' => null];
        $job = ($sit['staff'] ?? false) ? ($sit['job'] ?? null) : null;
        $wanted = ($sit['prospective'] ?? false) ? ($sit['wanted_titles'] ?? []) : [];
        $vendorId = ($sit['vendor'] ?? false) ? ($sit['vendor_id'] ?? null) : null;
        $uris = [];
        if ($job && !empty($job['title_code']))
            $uris['job'] = '/get/titles/' . rawurlencode((string) $job['title_code']) . '/profile';
        if ($wanted)
            $uris['wanted'] = '/get/titles/' . rawurlencode((string) $wanted[0]) . '/profile';
        if ($vendorId)
            $uris['vendor'] = '/oce/vendor/' . rawurlencode((string) $vendorId);
        $got = $uris ? \App\Custom\DatabookAPI::reqOCEMany($uris, 5) : [];
        $title = fn ($r) => is_array($r) && !empty($r['summary']['title']) ? \App\Custom\DisplayCase::title((string) $r['summary']['title']) : null;
        $out['job_title'] = $title($got['job'] ?? null);
        $out['wanted'] = $title($got['wanted'] ?? null);
        $v = $got['vendor'] ?? null;
        $out['vendor'] = is_array($v) && !empty($v['vendor']['name']) ? \App\Custom\DisplayCase::title((string) $v['vendor']['name']) : null;
        if ($job && isset($job['org_id']))
            foreach (MyWork::agencies() as $a)
                if ($a['org_id'] === (string) $job['org_id']) {
                    $out['job_org'] = $a['agency'];
                    break;
                }
        return $out;
    }

    /** POST /my/about: the whole page, one form (design review 2026-12-03, M14): the display name, Public
     *  credit and What you know. Consent is off unless its box is ticked. */
    public function save(Request $request)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        $name = preg_replace('/\s+/u', ' ', trim((string) $request->textInput('display_name', '')));
        if ($request->has('display_name') && ($name === '' || mb_strlen($name) > 80))
            return redirect()->route('my.about')->withInput()->with('about_error', 'Your display name needs 1 to 80 characters.');
        // The name and the credit switch are on the page's one form: a POST without them (an old page)
        // leaves both as they were, never turns credit off by omission.
        if ($request->has('display_name'))
            DB::connection('accounts')->table('person')->where('id', $me['id'])
                ->update(['display_name' => $name, 'public_attribution' => $request->boolean('public')]);
        $about = null;
        // What you know: on the full form only when it carried the section (a view-as page leaves it
        // out); a POST of the section alone (the page before this one) is that section.
        if ($request->boolean('about_present') || !$request->has('display_name')) {
            $about = AboutMe::clean(['topics' => $request->input('topics', []), 'languages' => $request->input('languages', []),
                'refer_consent' => $request->boolean('refer_consent')]);
            AboutMe::save((int) $me['id'], $about);
        }
        $ok = ($about['refer_consent'] ?? false) ? 'Saved. We may send you questions you could help answer.'
            : (($about['topics'] ?? []) ? 'Saved. We will not use it to send you questions unless you turn that on.' : 'Saved.');
        return redirect()->route('my.about')->with('about_ok', $ok);
    }
}
