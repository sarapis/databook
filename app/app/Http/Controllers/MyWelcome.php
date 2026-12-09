<?php

namespace App\Http\Controllers;

use App\Identity\YourPlace;
use App\Identity\YourWork;
use Illuminate\Http\Request;

/**
 * /my/welcome, the optional step after sign-up (docs/WORKSPACE-PLAN.md §7, owner 2026-12-01): "Do you
 * work at, want to work at, or do business with the City?" first, then "Where do you live?", which is
 * optional and never needed to finish, and Skip. The answers are the Work tab's situation
 * (YourWork::saveSituation) and the saved address (YourPlace), nothing new; the person then lands
 * where those answers lead to their recommended follows: Work when anything was ticked, else Where I
 * live when an address was saved, else the Feed. A new account lands here once (Identity::callback);
 * the page stays open later and asks again, changing only what is answered.
 */
class MyWelcome extends Controller
{
    public function show(Request $request)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        $hidden = \App\Identity\ViewAs::active($request);
        $id = (int) $me['id'];
        $place = $hidden ? null : YourPlace::of($id);
        $sit = $hidden ? null : YourWork::situationOf($id, YourWork::of($id));
        return response()->view('my.welcome', [
            'pagetitle' => 'Welcome',
            'welcomeHidden' => $hidden,
            'agencies' => $hidden ? [] : MyWork::agencies(),
            'sit' => $sit,
            'place' => $place,
        ])->header('Cache-Control', 'no-store, private');
    }

    public function save(Request $request)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        if (\App\Identity\ViewAs::active($request))
            return redirect()->route('my.dashboard');
        $id = (int) $me['id'];
        $sit = ['staff' => $request->boolean('staff'), 'prospective' => $request->boolean('prospective'), 'vendor' => $request->boolean('vendor')];
        $ticked = in_array(true, $sit, true);
        if ($ticked)
            YourWork::saveSituation($id, $sit);
        // "I work for the City" opens Your title and Your agency right here (SignupWelcome board; design review
        // 2026-12-03, m17). A title code, or a name that is exactly one title, is saved as the job; anything else
        // lands on Work's job form saying why, never a guess between titles.
        $jobNote = null;
        $titleIn = trim((string) $request->textInput('job_title', ''));
        $orgIn = trim((string) $request->textInput('job_org', ''));
        if ($sit['staff'] && ($titleIn !== '' || $orgIn !== '')) {
            $code = self::titleCode($titleIn);
            $work = $code !== null ? YourWork::clean(['title_code' => $code, 'org_id' => $orgIn]) : null;
            // As Work's own save: a title the City publishes, so the page has something to show.
            $profile = $work ? \App\Custom\DatabookAPI::reqOCE('/get/titles/' . rawurlencode($work['title_code']) . '/profile', 10) : null;
            if ($work && is_array($profile) && array_key_exists('available', $profile) && empty($profile['summary']))
                $work = null;
            if ($work) {
                YourWork::save($id, $work);
            } else {
                $jobNote = $titleIn === '' ? 'Choose your title below to see your job.'
                    : ($orgIn === '' ? 'Choose your agency below to see your job.'
                    : 'We could not match "' . mb_substr($titleIn, 0, 80) . '" to one civil service title. Find your job below, or enter its title code.');
            }
        }
        // The address is optional: only a picked one (its building or lot) is kept; none is fine.
        $saved = false;
        $placeError = null;
        if (trim((string) $request->textInput('label', '')) !== '') {
            $place = YourPlace::clean($request->only(['label', 'bin', 'bbl', 'cd', 'cc', 'sd']));
            if ($place) {
                YourPlace::save($id, YourPlace::withDistricts($place));
                $saved = true;
            } else {
                $placeError = 'We could not find that address in New York City. You can add it later under Places.';
            }
        }
        $to = $ticked ? route('my.work', $jobNote ? ['change' => 1] : []) : ($saved ? route('my.places') : route('my.dashboard'));
        $r = redirect()->to($to);
        if ($jobNote)
            return $r->with('work_error', $jobNote . ($placeError ? ' ' . $placeError : ''));
        if ($placeError)
            return $r->with($ticked ? 'work_error' : 'my_error', $placeError);
        return $ticked || $saved ? $r->with($ticked ? 'work_ok' : 'my_ok', 'Saved. Only you see it.') : $r;
    }

    /** A title code ("31626", "1002A") as typed, or the code of the ONE title whose name is exactly what was typed
     *  (the site search's titles, as the Following Find box reads them); null when it is not exactly one. */
    private static function titleCode(string $in): ?string
    {
        if ($in === '')
            return null;
        if (preg_match('/^[0-9]{1,5}[A-Za-z]?$/', $in))
            return strtoupper($in);
        $found = MyFollowing::findFollowable($in) ?? [];
        $want = mb_strtolower(preg_replace('/\s+/', ' ', $in));
        $codes = array_values(array_unique(array_column(array_filter($found, fn ($f) => ($f['kind'] ?? '') === 'title'
            && mb_strtolower(preg_replace('/\s+/', ' ', (string) ($f['label'] ?? ''))) === $want), 'target')));
        return count($codes) === 1 ? $codes[0] : null;
    }
}
