<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Identity\YourRecords;
use App\Identity\YourWork;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\RateLimiter;

/**
 * /my/work, the Work tab's staff part, Where I work (docs/WHERE-I-WORK-PLAN.md, WORKSPACE-PLAN §4): a
 * person says which job is theirs and the page shows its context, in the owner's order: My job, My
 * career, My agency, The systems I use, Following. Private (workspace:person, no-store), like /my/place.
 *
 * How a person says where they work (owner, 2026-11-10): "Find me on the Civil List" (a last name
 * and an agency, the newest year; pick your row, which keeps its title, agency and exact rate), or
 * the fallback, a title code and an agency. A claim unlocks nothing: it is the person's own context.
 *
 * A PURE CLIENT of the api's GET /get/work/{title_code}/{org_id} (routers/work.py): every figure is
 * decided there. Only the title code and org id go to the api; the rate stays here and is placed on
 * the pay bands by YourWork::bandOf. The finder's name goes in a POST body, never a URL or a log.
 */
class MyWork extends Controller
{
    public const TIMEOUT = 20;
    public const FINDS_PER_MINUTE = 10;

    public function show(Request $request)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        return $this->page($request, $me);
    }

    /** The finder: one agency's newest Civil List rows with this last name, shown to pick from. */
    public function find(Request $request)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        if (\App\Identity\ViewAs::active($request))
            return redirect()->route('my.work');
        $key = 'work-find:' . (int) $me['id'];
        if (RateLimiter::tooManyAttempts($key, self::FINDS_PER_MINUTE))
            return $this->page($request, $me, ['error' => 'Too many searches in a minute. Please wait a moment and try again.']);
        RateLimiter::hit($key, 60);
        $name = trim($request->textInput('last_name', ''));
        $org = preg_replace('/[^0-9]/', '', $request->textInput('org_id', ''));
        if ($name === '' || $org === '')
            return $this->page($request, $me, ['error' => 'Type your last name and choose your agency.', 'org_id' => $org]);
        $initial = mb_substr(trim($request->textInput('first_initial', '')), 0, 1);
        [$status, $body] = DatabookAPI::adminReq('/work/find', 'post', ['last_name' => $name, 'org_id' => $org]
            + ($initial !== '' ? ['first_initial' => $initial] : []), 15);
        if ($status === 422)
            return $this->page($request, $me, ['error' => 'Use letters only in the last name (hyphens, spaces and apostrophes are fine).', 'org_id' => $org]);
        if ($status !== 200 || !is_array($body))
            return $this->page($request, $me, ['error' => 'The Civil List could not be searched just now. Please try again shortly, or choose your title below.', 'org_id' => $org]);
        // The typed name goes back into the form of THIS response only (no-store), so a narrowing
        // search starts from it; it is still never kept or logged.
        return $this->page($request, $me, ['rows' => $body['rows'] ?? [], 'year' => $body['year'] ?? null,
            'more' => !empty($body['more']), 'org_id' => $org, 'searched' => true,
            'last_name' => $name, 'first_initial' => $initial]);
    }

    public function save(Request $request)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        if (\App\Identity\ViewAs::active($request))
            return redirect()->route('my.work');
        $work = YourWork::clean([
            'title_code' => $request->textInput('title_code', ''), 'org_id' => $request->textInput('org_id', ''),
            'salary_rate' => $request->textInput('salary_rate', ''), 'rate_year' => $request->textInput('rate_year', ''),
            'drop_rate' => $request->boolean('drop_rate')]);
        if (!$work)
            return redirect()->route('my.work')->with('work_error', 'Choose a title and an agency.');
        // The title must be one the City publishes (its rollup row), so the page has something to show.
        $profile = DatabookAPI::reqOCE('/get/titles/' . rawurlencode($work['title_code']) . '/profile', 10);
        if (is_array($profile) && array_key_exists('available', $profile) && empty($profile['summary']))
            return redirect()->route('my.work')->with('work_error', 'No civil service title has the code ' . $work['title_code'] . '.');
        YourWork::save((int) $me['id'], $work);
        return redirect()->route('my.work')->with('work_ok', $work['salary_rate'] === null
            ? 'Saved your job. Your pay was not kept.' : 'Saved your job and your pay. Only you see them.');
    }

    public function forget(Request $request)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        if (!\App\Identity\ViewAs::active($request))
            YourWork::forget((int) $me['id']);
        return redirect()->route('my.work')->with('work_ok', 'Removed your job. Nothing about it is kept.');
    }

    // ── The situation, Joining the City and Doing business (WORKSPACE-PLAN §4) ──────────────────

    /** Which of the three the person ticked: any combination, none is fine. */
    public function situation(Request $request)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        if (!\App\Identity\ViewAs::active($request))
            YourWork::saveSituation((int) $me['id'], ['staff' => $request->boolean('staff'),
                'prospective' => $request->boolean('prospective'), 'vendor' => $request->boolean('vendor')]);
        // Every save says so, ticked or not (design review 2026-12-03, m16).
        return redirect()->route('my.work')->with('work_ok', 'Saved. Only you see it.');
    }

    /** Add a title the person wants (Joining the City), checked against the City's titles. */
    public function addTitle(Request $request)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        $code = YourWork::titleCode($request->textInput('title_code', ''));
        if (\App\Identity\ViewAs::active($request) || !$code)
            return redirect()->to(route('my.work') . '#joining')->with('work_error', 'Type a title code.');
        $sit = YourWork::situationOf((int) $me['id']);
        if (count($sit['wanted_titles']) >= YourWork::MAX_WANTED && !in_array($code, $sit['wanted_titles'], true))
            return redirect()->to(route('my.work') . '#joining')->with('work_error', 'You can keep up to ' . YourWork::MAX_WANTED . ' titles. Remove one first.');
        $profile = DatabookAPI::reqOCE('/get/titles/' . rawurlencode($code) . '/profile', 10);
        if (is_array($profile) && array_key_exists('available', $profile) && empty($profile['summary']))
            return redirect()->to(route('my.work') . '#joining')->with('work_error', 'No civil service title has the code ' . $code . '.');
        YourWork::saveSituation((int) $me['id'], ['prospective' => true, 'wanted_titles' => array_merge($sit['wanted_titles'], [$code])]);
        return redirect()->to(route('my.work') . '#joining');
    }

    public function removeTitle(Request $request)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        $code = YourWork::titleCode($request->textInput('title_code', ''));
        if (!\App\Identity\ViewAs::active($request) && $code) {
            $sit = YourWork::situationOf((int) $me['id']);
            YourWork::saveSituation((int) $me['id'], ['wanted_titles' => array_values(array_diff($sit['wanted_titles'], [$code]))]);
        }
        return redirect()->to(route('my.work') . '#joining');
    }

    /** Find the company (PASSPort's vendor register, by name or supplier id): pick, never matched by name. */
    public function vendorFind(Request $request)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        $q = mb_substr(trim($request->textInput('q', '')), 0, 80);
        if (mb_strlen($q) < 2)
            return $this->page($request, $me, [], ['error' => 'Type at least two letters of the company name.']);
        $r = DatabookAPI::reqOCE('/oce/vendors?limit=20&q=' . rawurlencode($q), 10);
        if (!is_array($r) || !isset($r['data']))
            return $this->page($request, $me, [], ['error' => 'The vendor register could not be searched just now. Please try again shortly.', 'q' => $q]);
        $rows = array_values(array_filter(array_map(fn ($v) => ($id = YourWork::vendorId($v['PASSPort Supplier-ID'] ?? '')) ? [
            'id' => $id, 'name' => (string) ($v['Vendor Name'] ?? ''), 'status' => (string) ($v['PASSPort Vendor Status'] ?? ''),
            'category' => (string) ($v['Business Category'] ?? '')] : null, (array) $r['data'])));
        return $this->page($request, $me, [], ['rows' => $rows, 'q' => $q, 'searched' => true]);
    }

    public function vendorSave(Request $request)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        $id = YourWork::vendorId($request->textInput('vendor_id', ''));
        if (!\App\Identity\ViewAs::active($request) && $id)
            YourWork::saveSituation((int) $me['id'], ['vendor' => true, 'vendor_id' => $id]);
        return redirect()->to(route('my.work') . '#business')
            ->with('work_ok', $id ? 'Linked your company. Only you see it, and nothing can be done in its name.' : null);
    }

    public function vendorForget(Request $request)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        if (!\App\Identity\ViewAs::active($request))
            YourWork::saveSituation((int) $me['id'], ['vendor_id' => null]);
        return redirect()->to(route('my.work') . '#business');
    }

    // ── Your records in City open data (WORKSPACE-PLAN §4, owner 2026-12-01) ─────────────────

    /** Rows with exactly this name in the Civil List, payroll and eligible lists, to pick from. */
    public function recordsFind(Request $request)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        if (\App\Identity\ViewAs::active($request))
            return redirect()->route('my.work');
        $key = 'work-find:' . (int) $me['id'];                     // one budget with the job finder
        if (RateLimiter::tooManyAttempts($key, self::FINDS_PER_MINUTE))
            return $this->page($request, $me, [], [], ['error' => 'Too many searches in a minute. Please wait a moment and try again.']);
        RateLimiter::hit($key, 60);
        $first = trim($request->textInput('first_name', ''));
        $last = trim($request->textInput('last_name', ''));
        $org = preg_replace('/[^0-9]/', '', $request->textInput('org_id', ''));
        if ($first === '' || $last === '')
            return $this->page($request, $me, [], [], ['error' => 'Type your first and last name as the City would have them.']);
        [$status, $body] = DatabookAPI::adminReq('/work/records/find', 'post',
            ['first_name' => $first, 'last_name' => $last] + ($org !== '' ? ['org_id' => $org] : []), 20);
        if ($status === 422)
            return $this->page($request, $me, [], [], ['error' => 'Use letters only in names (hyphens, spaces and apostrophes are fine).']);
        if ($status !== 200 || !is_array($body))
            return $this->page($request, $me, [], [], ['error' => 'The records could not be searched just now. Please try again shortly.']);
        $kept = array_map(fn ($r) => $r['source'] . '|' . $r['key'], YourRecords::of((int) $me['id']));
        return $this->page($request, $me, [], [], ['found' => $body, 'kept' => $kept, 'org_id' => $org, 'searched' => true]);
    }

    public function recordsSave(Request $request)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        if (\App\Identity\ViewAs::active($request))
            return redirect()->route('my.work');
        $picked = array_values(array_filter(array_map([YourRecords::class, 'clean'], (array) $request->input('rows', []))));
        $n = $picked ? YourRecords::add((int) $me['id'], $picked) : 0;
        return redirect()->to(route('my.work') . '#records')->with('work_ok', $n ? 'Linked ' . $n . ' ' . \Illuminate\Support\Str::plural('record', $n) . '. Only you see them.' : 'Nothing new was linked.');
    }

    public function recordsForget(Request $request)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        if (!\App\Identity\ViewAs::active($request))
            YourRecords::remove((int) $me['id'], (int) $request->input('id'));
        return redirect()->to(route('my.work') . '#records');
    }

    private function page(Request $request, array $me, array $find = [], array $vendorFind = [], array $recordsFind = [])
    {
        // Private to the person: a view never opens it (as /my/place; App\Identity\ViewAs).
        $hidden = \App\Identity\ViewAs::active($request);
        $work = $hidden ? null : YourWork::of((int) $me['id']);
        $changing = $work && ($request->query('change') === '1' || $find);
        $data = null;
        $extra = ['spread_here' => null, 'payroll_city' => null, 'payroll_here' => null];
        if ($work && !$changing) {
            // One burst: the page payload, the title's pay spread AT the agency (minimum cell applied
            // by the api, WHERE-I-WORK-PLAN §9 Q4) and payroll by title, City-wide and at the agency
            // (confirmed crosswalk rows only). Only the title code and the org id are sent.
            $c = rawurlencode((string) $work['title_code']);
            $o = (int) $work['org_id'];
            $got = DatabookAPI::reqOCEMany(['work' => "/get/work/$c/$o", 'spread_here' => "/get/titles/$c/pay-spread?org=$o",
                'payroll_city' => "/get/titles/$c/payroll", 'payroll_here' => "/get/titles/$c/payroll?org=$o"], self::TIMEOUT);
            $r = $got['work'] ?? false;
            $data = is_array($r) && !empty($r['available']) ? $r : null;
            $extra = self::extras($got, (string) $work['title_code'], (string) $o);
        }
        $sit = $hidden ? ['staff' => false, 'prospective' => false, 'vendor' => false, 'wanted_titles' => [], 'vendor_id' => null, 'saved' => false]
            : YourWork::situationOf((int) $me['id'], $work);
        // A search just made shows its section, ticked or not (the person is mid-way through it).
        if ($find && !$hidden)
            $sit['staff'] = true;
        if ($vendorFind && !$hidden)
            $sit['vendor'] = true;
        if ($recordsFind && !$hidden)
            $sit['staff'] = true;
        // Your records: the kept rows read back by their keys (POST body; never a URL), grouped by source.
        $records = null;
        $kept = $hidden || !$sit['staff'] ? [] : YourRecords::of((int) $me['id']);
        if ($kept) {
            [$st, $rb] = DatabookAPI::adminReq('/work/records/read', 'post',
                ['keys' => array_map(fn ($r) => ['source' => $r['source'], 'key' => $r['key']], $kept)], 15);
            if ($st === 200 && is_array($rb)) {
                $ids = [];
                foreach ($kept as $r)
                    $ids[$r['source'] . '|' . $r['key']] = $r['id'];
                $records = ['by' => [], 'unread' => $rb['unread'] ?? [], 'sources' => $rb['sources'] ?? [],
                            'missing' => count($kept) - count($rb['rows'] ?? [])];
                foreach ((array) ($rb['rows'] ?? []) as $row)
                    $records['by'][$row['source']][] = $row + ['id' => $ids[$row['source'] . '|' . $row['key']] ?? null];
            } else {
                $records = ['error' => true];
            }
        }
        // Joining the City: each wanted title's summary (the title rollups' own figures), in one burst.
        $joining = [];
        if ($sit['prospective'] && $sit['wanted_titles']) {
            $got = DatabookAPI::reqOCEMany(array_combine($sit['wanted_titles'], array_map(fn ($c) => '/get/titles/' . rawurlencode($c) . '/profile', $sit['wanted_titles'])), 10);
            foreach ($sit['wanted_titles'] as $c)
                $joining[$c] = is_array($got[$c] ?? null) && !empty($got[$c]['summary']) ? $got[$c]['summary'] : null;
        }
        // Doing business: the picked company's own register row (PASSPort), or null when unread.
        $vendor = null;
        if ($sit['vendor'] && $sit['vendor_id']) {
            $v = DatabookAPI::reqOCE('/oce/vendor/' . rawurlencode($sit['vendor_id']), 10);
            $vendor = is_array($v) && isset($v['vendor']) ? ['read' => true] + $v['vendor'] + self::vendorRecord($v) : ['read' => false];
        }
        $bands = $data['job']['pay_city']['bands'] ?? [];
        $rate = isset($work['salary_rate']) && $work['salary_rate'] !== null ? (float) $work['salary_rate'] : null;
        return response()->view('my.work', [
            'pagetitle' => 'Work',
            'work' => $work,
            'workHidden' => $hidden,
            'changing' => !$work || $changing,
            'agencies' => self::agencies(),
            'find' => $find,
            'w' => $data,
            'rate' => $rate,
            'youBand' => YourWork::bandOf($rate, $bands),
            'spreadHere' => $extra['spread_here'],
            'youBandHere' => YourWork::bandOf($rate, $extra['spread_here']['bands'] ?? []),
            'payrollCity' => $extra['payroll_city'],
            'payrollHere' => $extra['payroll_here'],
            'sit' => $sit,
            'joining' => $joining,
            'vendor' => $vendor,
            'vendorFind' => $vendorFind,
            'records' => $records,
            'recordsKept' => count($kept),
            'recordsFind' => $recordsFind,
        ])->header('Cache-Control', 'no-store, private');
    }

    /**
     * The extra parts, each kept only when it is an answer FOR THIS title (and agency): a reply of
     * another shape (an error, an older api that ignores `org=` and answers City-wide) is null, which
     * the page reads as "could not be read", never as the agency's figures.
     */
    public static function extras(array $got, string $code, string $org): array
    {
        $for = fn ($r, ?string $o) => is_array($r) && array_key_exists('available', $r) && (string) ($r['title_code'] ?? '') === $code
            && ($o === null ? !isset($r['org_id']) : (string) ($r['org_id'] ?? '') === $o) ? $r : null;
        return ['spread_here' => $for($got['spread_here'] ?? null, $org), 'payroll_city' => $for($got['payroll_city'] ?? null, null),
                'payroll_here' => $for($got['payroll_here'] ?? null, $org)];
    }

    /** The agencies that use any title (the /titles explorer's picker), cached an hour; [] if unread. */
    /** The company's own record for Doing business (design review 2026-12-03, M18): its contract count
     *  (one row per contract, as its page lists them), the three ending latest, and its SBS certification.
     *  End dates are MM/DD/YYYY text: parsed to sort, never sorted as text (CLAUDE.md). */
    public static function vendorRecord(array $v): array
    {
        $rows = array_values(array_filter((array) ($v['contracts'] ?? []), 'is_array'));
        $end = function ($r) {
            $d = \DateTime::createFromFormat('!m/d/Y', (string) ($r['end_date'] ?? ''));
            return $d ? $d->getTimestamp() : PHP_INT_MIN;
        };
        usort($rows, fn ($a, $b) => $end($b) <=> $end($a));
        return [
            'contracts_count' => count($rows),
            // The agency in words and the end date as a date, as the rest of /my writes them; PASSPort's capitals
            // and MM/DD/YYYY text are display-converted here only (design re-review 2026-12-04, N4).
            'contracts_recent' => array_map(function ($r) {
                return ['contract_id' => $r['contract_id'] ?? null, 'contract_title' => $r['contract_title'] ?? null,
                        'agency' => \App\Custom\DisplayCase::title($r['agency'] ?? null),
                        'end_date' => \App\Custom\DateText::date($r['end_date'] ?? null)];
            }, array_slice($rows, 0, 3)),
            'sbs_certification' => is_array($v['sbs'] ?? null) ? ($v['sbs']['certification'] ?? null) : null,
        ];
    }

    public static function agencies(): array
    {
        $rows = Cache::get('my-work-agencies');
        if (is_array($rows))
            return $rows;
        $r = DatabookAPI::reqOCE('/get/titles/agencies', 10);
        $rows = array_values(array_filter(array_map(fn ($a) => isset($a['org_id'], $a['agency'])
            ? ['org_id' => (string) $a['org_id'], 'agency' => (string) $a['agency']] : null, (array) ($r['rows'] ?? []))));
        // Natural order: "Community Board # 2" before "# 10" (design review 2026-12-03, M17); a curly
        // apostrophe sorts as a straight one, so "Mayor’s Office of …" sits among the "Mayor's Office of …"
        // (re-review 2026-12-04, N17). The sort key only: the names are shown as published.
        $key = fn ($n) => str_replace(["\u{2019}", "\u{2018}"], "'", $n);
        usort($rows, fn ($a, $b) => strnatcasecmp($key($a['agency']), $key($b['agency'])));
        if ($rows)
            Cache::put('my-work-agencies', $rows, 3600);
        return $rows;
    }
}
