<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use Illuminate\Http\Request;

/**
 * /my/following (docs/FOLLOWING-PLAN.md §6a, board 3): the one page to change or stop any follow, and
 * "Follow something new". A PURE CLIENT of routers/follows.py, which reads only the person's own follows.
 * Saving goes through Notifications::following (POST /my/following), the one write path. What changed on
 * them is the Feed (/my, MyDashboard; /my/updates was folded into it on 2026-12-03).
 */
class MyFollowing extends Controller
{
    /** The email's cadences in the board's words (Board 7; design review 2026-12-03 m13: one wording for the one email). */
    public const CADENCES = ['daily' => ['Daily', 'One email, at most once a day, and none on a day with nothing new'],
                             'weekly' => ['Weekly', 'One email on Monday'], 'none' => ['Off', 'No email: see it all in your Feed']];

    /**
     * Two tabs of one page (Board 7, "Feed · Following · Find"; design review 2026-12-03 M8): Following lists every
     * follow, newest first, filtered by the rail's From (a group or a kind) and How you hear; Find is "Follow
     * something new". Each card saves on its own (Notifications::following, the one write path). Each follow's
     * latest change and its count come from the Feed's own read (/follows/mine/updates), never marked seen here.
     */
    public function following(Request $request)
    {
        [$status, $body] = DatabookAPI::adminReq('/follows/mine', 'get', null, 10);
        $find = mb_substr(trim($request->textInput('find', '')), 0, 120);
        $tab = $find !== '' || $request->textQuery('tab', '') === 'find' ? 'find' : 'following';
        $following = $status === 200 && is_array($body['follows'] ?? null) ? $body : null;
        $view = ['pagetitle' => 'Following', 'tab' => $tab, 'following' => $following, 'find' => $find,
                 'found' => $find === '' ? null : self::findFollowable($find)];
        if ($following !== null && $tab === 'following')
            $view += self::listing($following['follows'], $request->textQuery('from', ''), $request->textQuery('hear', ''),
                \App\Identity\Access::of($request->attributes->get('me')['grants'] ?? null)->projectsAt(1));
        return response()->view('my.following', $view)->header('Cache-Control', 'no-store, private');
    }

    /**
     * The Following tab's model: the cards (newest first, each with its latest change), the rail's counts, the filters.
     * A project the person is a Member of comes first (Board 7; owner, 2026-12-04): its follow, made by membership
     * (`via` member), is "always in your Feed while you're a member" and ends when they leave, so its card offers no
     * Stop following. `$memberOf`: the projects they hold a grant on (App\Identity\Access::projectsAt(1)).
     */
    public static function listing(array $follows, string $from, string $hear, array $memberOf = []): array
    {
        $follows = array_values(array_filter($follows, fn ($f) => is_array($f) && isset($f['id'], $f['kind'])));
        foreach ($follows as &$f)
            $f['membership'] = self::membership($f, $memberOf);
        unset($f);
        // Each follow's latest change and how many there are, from the Feed's read; null when it could not be read, so
        // the cards then say nothing of changes rather than "none". Counted over what the Feed SHOWS (Feed::tidy: one
        // update for a bill or solicitation heard twice, no week that counted nothing), so "N in your Feed" is the
        // Feed's own figure (re-review 2026-12-04 N2: DOT read 5 here and 4 in the Feed).
        [$us, $ub] = DatabookAPI::adminReq('/follows/mine/updates?' . http_build_query(['limit' => \App\Custom\Feed::PAGE, 'offset' => 0]), 'get', null, 10);
        $latest = null;
        if ($us === 200 && is_array($ub['items'] ?? null)) {
            $latest = [];
            foreach (\App\Custom\Feed::tidy($ub['items']) as $u) {
                if (!is_array($u) || !isset($u['follow_id']))
                    continue;
                $id = (int) $u['follow_id'];
                $when = (string) (($u['occurred_on'] ?? '') ?: substr((string) ($u['created_at'] ?? ''), 0, 10));
                $latest[$id]['count'] = ($latest[$id]['count'] ?? 0) + 1;
                if (preg_match('/^\d{4}-\d{2}-\d{2}$/', $when) && $when > ($latest[$id]['date'] ?? ''))
                    $latest[$id]['date'] = $when;
            }
        }
        $groups = \App\Custom\FollowKinds::groups();
        $rail = ['all' => count($follows), 'groups' => [], 'hear' => ['digest' => 0, 'none' => 0]];
        foreach ($groups as $g => $label)
            foreach ($follows as $f)
                if (\App\Custom\Feed::groupOf($f['kind']) === $g) {
                    $k = (string) $f['kind'];
                    $rail['groups'][$g] ??= ['label' => $label, 'count' => 0, 'kinds' => []];
                    $rail['groups'][$g]['count']++;
                    $rail['groups'][$g]['kinds'][$k] ??= ['label' => \App\Custom\Feed::FOLLOW_LABELS[$k] ?? ucfirst(str_replace('_', ' ', $k)), 'count' => 0];
                    $rail['groups'][$g]['kinds'][$k]['count']++;
                }
        foreach ($follows as $f)
            $rail['hear'][self::hearOf($f)]++;
        $from = isset($groups[$from]) || isset(\App\Custom\Feed::FOLLOW_LABELS[$from]) ? $from : '';
        $hear = in_array($hear, ['digest', 'none'], true) ? $hear : '';
        $shown = array_values(array_filter($follows, fn ($f) => ($from === '' || $f['kind'] === $from || \App\Custom\Feed::groupOf($f['kind']) === $from)
            && ($hear === '' || self::hearOf($f) === $hear)));
        // A Member's project follows first, then newest first (Board 7): by when the follow began.
        usort($shown, fn ($a, $b) => ($b['membership'] <=> $a['membership'])
            ?: strcmp((string) ($b['since'] ?? ''), (string) ($a['since'] ?? '')) ?: ((int) $b['id'] <=> (int) $a['id']));
        return ['cards' => $shown, 'latest' => $latest, 'rail' => $rail, 'from' => $from, 'hear' => $hear];
    }

    /** The note on a Member's project follow (Board 7). */
    public const MEMBERSHIP_NOTE = 'Always in your Feed while you\'re a member';
    public const MEMBERSHIP_ENDS = 'Ends when you leave the project';

    /** Whether a follow is held by membership: a project's, made by membership, of a project they are a Member of now. */
    public static function membership(array $f, array $memberOf): bool
    {
        return ($f['kind'] ?? null) === 'project' && ($f['via'] ?? null) === 'member'
            && in_array((string) ($f['target'] ?? ''), $memberOf, true);
    }

    /** In my email (digest; an old "immediate" reads as it) or Feed only (none). */
    public static function hearOf(array $f): string
    {
        return ($f['delivery'] ?? 'digest') === 'none' ? 'none' : 'digest';
    }

    /** What one follow hears about, for its card: the options offered for this target, those on, and a short summary. */
    public static function hears(array $f, array $offered): array
    {
        $kind = (string) $f['kind'];
        $target = (string) ($f['target'] ?? '');
        $only = Follow::onlyOptions($kind, $target);
        $all = [];
        foreach ($offered as $o)
            if (is_array($o) && isset($o['option']) && ($only === null || in_array($o['option'], $only, true)))
                $all[(string) $o['option']] = self::optionLabel($kind, $target, (string) $o['option'], (string) ($o['label'] ?? $o['option']));
        $on = array_filter($all, fn ($label, $key) => (bool) ($f['options'][$key] ?? \App\Custom\FollowKinds::on($kind, (string) $key)), ARRAY_FILTER_USE_BOTH);
        $n = count($on);
        $m = count($all);
        $summary = $m === 0 ? null : ($n === 0 ? 'Nothing ticked, so nothing reaches your Feed or email'
            : ($m >= 3 ? "Hears about $n of its $m kinds of change"
                : 'Hears about ' . self::phrase($kind, $target, array_keys($on), $n === $m)));
        return ['all' => $all, 'on' => $on, 'summary' => $summary];
    }

    /** What a follow of one or two kinds of change hears about, as a phrase after "Hears about" (re-review 2026-12-04 N3:
     *  the options' labels are checkbox conditions, "A new City job posting matches", and read wrong joined into a
     *  sentence). Three or more kinds read as a count. Keyed kind → option; `all` when every option is on. */
    public const HEARS = [
        'job_search' => ['posting_new' => 'new City job postings that match'],
        'saved_posting' => ['posting_closing' => 'a reminder three days before it closes',
            'posting_unlisted' => 'its removal before the closing date',
            'all' => 'a reminder three days before it closes, and its removal before then'],
        'council_topic' => ['council_introduced' => 'new bills that match', 'council_progress' => 'each step of a matching bill',
            'all' => 'new bills that match, and each step they take'],
        'search' => ['solicitation_new' => 'new solicitations that match',
            'solicitation_released' => 'matching solicitations released for responses',
            'all' => 'new solicitations that match, and their release for responses'],
        'place_district' => ['district_counts' => 'a weekly count of what the City recorded there, and NYPD complaints each quarter'],
    ];

    /** @param string[] $on the options ticked, in the order offered */
    public static function phrase(string $kind, string $target, array $on, bool $all): string
    {
        // A police precinct counts 311 weekly and NYPD complaints quarterly only (optionLabel).
        if ($kind === 'place_district' && $on === ['district_counts'] && str_starts_with($target, 'pp:'))
            return 'a weekly count of requests to 311, and NYPD complaints each quarter';
        $map = self::HEARS[$kind] ?? [];
        if ($all && count($on) > 1 && isset($map['all']))
            return $map['all'];
        $label = fn ($o) => $map[$o] ?? lcfirst(str_replace('_', ' ', $o));
        return \Illuminate\Support\Arr::join(array_map($label, $on), ', ', ' and ');
    }

    /** A card's kind, as the rail's From names that kind, in the singular (re-review 2026-12-04 N18: a near follow's
     *  card said "Area" under the filter "Near a place"; three kinds all said "Search"). Else the kinds file's noun. */
    public const CARD_KINDS = ['near' => 'Near a place', 'job_search' => 'Job search', 'search' => 'Solicitation alert',
        'notices' => 'City Record search', 'list_position' => 'Your place on a list', 'project' => 'Project site',
        'council_bill' => 'Council bill', 'council_committee' => 'Council committee', 'council_member' => 'Council member',
        'council_topic' => 'Council topic'];

    public static function cardKind(string $kind): string
    {
        return self::CARD_KINDS[$kind] ?? ucfirst((string) (\App\Custom\FollowKinds::get($kind)['noun'] ?? str_replace('_', ' ', $kind)));
    }

    /** A police precinct's counts are 311 (weekly) and NYPD complaints (quarterly, when NYPD publishes; 12-05): HPD and DOB do not file by precinct (design review
     *  2026-12-03 m7: the follow promised three counts and its update reported one). */
    public static function optionLabel(string $kind, string $target, string $option, string $label): string
    {
        if ($kind === 'place_district' && $option === 'district_counts' && str_starts_with($target, 'pp:'))
            return 'A weekly count of requests to 311, and NYPD complaints each quarter';
        return $label;
    }

    /** What "Follow something new" offers for a search (owner, 2026-11-21): the site search's
     *  titles, contracts, organizations, vendors, schools, capital projects and facilities, Council bills and committees, and the words as a Council topic and a City Record
     *  search, each as the follow it would make ({kind, target, label, meta, url}, and `q` for words).
     *  null when the search could not be read (the page says so, never "nothing found"). */
    public static function findFollowable(string $q): ?array
    {
        $res = DatabookAPI::reqOCE('/get/search/suggest?q=' . rawurlencode($q), 5);
        if (!is_array($res) || !is_array($res['suggestions'] ?? null))
            return null;
        $out = [];
        foreach ($res['suggestions'] as $s) {
            $url = (string) ($s['url'] ?? '');
            if (($s['type'] ?? '') === 'titles' && preg_match('#^/t/([0-9A-Za-z]{1,5})$#', $url, $m))
                $out[] = ['kind' => 'title', 'target' => str_pad(strtoupper($m[1]), 5, '0', STR_PAD_LEFT)];
            // A contract is followed by its contract_id, never the page address (its ctr_id, a row number: every
            // Find-box contract follow was refused "not found" until 2026-12-03). One still in approval has none.
            elseif (($s['type'] ?? '') === 'contracts' && preg_match('#^[0-9A-Za-z-]{1,40}$#', (string) ($s['contract_id'] ?? '')))
                $out[] = ['kind' => 'contract', 'target' => strtoupper((string) $s['contract_id'])];
            // An agency or other organization, a vendor and a school (added 2026-12-03): each followed as its own page's
            // header follows it, with the fields that page posts (an org's slug, a school's location code and slug).
            elseif (($s['type'] ?? '') === 'organizations' && preg_match('#^/o/([0-9]{1,12})-([a-z0-9-]{1,80})$#', $url, $m))
                $out[] = ['kind' => 'org', 'target' => $m[1], 'fields' => ['slug' => $m[2]]];
            elseif (($s['type'] ?? '') === 'nycha_vendors' && preg_match('#^/procurement/vendor/([0-9]{1,12})$#', $url, $m))
                $out[] = ['kind' => 'vendor', 'target' => $m[1]];
            elseif (($s['type'] ?? '') === 'schools' && preg_match('#^/s/([KMXQR][0-9]{3})-([a-z0-9-]{0,80})$#', $url, $m)
                    && preg_match('/^[0-9]{2}[A-Z][0-9]{3}$/', (string) ($s['dbn'] ?? '')))
                $out[] = ['kind' => 'school', 'target' => (string) $s['dbn'], 'fields' => ['code' => $m[1], 'slug' => $m[2]]];
            // A capital project by its spine key and a facility by its uid, with the point and lot its page posts (added
            // 2026-12-03, owner: "Add both"). A project search lists that has no spine row is not offered.
            elseif (($s['type'] ?? '') === 'projects' && preg_match('#^[0-9A-Z]{1,4}\|[0-9A-Z][0-9A-Z &./-]{0,19}$#', (string) ($s['capital_key'] ?? '')))
                $out[] = ['kind' => 'capital_project', 'target' => (string) $s['capital_key']];
            elseif (($s['type'] ?? '') === 'facilities' && preg_match('#^/facility/([0-9A-Za-z_-]{6,64})$#', $url, $m))
                $out[] = ['kind' => 'facility', 'target' => $m[1], 'fields' => array_filter(['lat' => is_numeric($s['lat'] ?? null) ? (string) $s['lat'] : null,
                    'lng' => is_numeric($s['lng'] ?? null) ? (string) $s['lng'] : null,
                    'bbl' => preg_match('/^[1-5][0-9]{9}$/', (string) ($s['bbl'] ?? '')) ? (string) $s['bbl'] : null], fn ($v) => $v !== null)];
            else
                continue;
            // A title reads as its follow will be named (owner, 2026-12-03: "POLICE OFFICER (RECURRING NIGHT SHIFT)" was in
            // capitals, the City's own spelling), a facility as its page names it.
            $t = (string) ($s['title'] ?? '');
            $out[array_key_last($out)] += ['label' => match ($s['type'] ?? '') { 'titles' => \App\Custom\TitleName::readable($t), 'facilities' => Facility::title($t), default => $t }, 'meta' => (string) ($s['meta'] ?? ''), 'url' => url($url)];
            if (count($out) === 10)
                break;
        }
        // Council bills and committees (Following plan §7): the legislation copy's own finder. A failed read leaves
        // the titles and contracts found; it says nothing of bills.
        $council = DatabookAPI::reqOCE('/oce/follows/council-find?q=' . rawurlencode($q), 5);
        if (is_array($council)) {
            foreach (array_slice((array) ($council['committees'] ?? []), 0, 3) as $c)
                if (is_array($c) && ($c['name'] ?? '') !== '')
                    $out[] = ['kind' => 'council_committee', 'target' => (string) $c['name'], 'label' => (string) $c['name'],
                        'meta' => 'Council committee · ' . number_format((int) ($c['bills'] ?? 0)) . ' bills', 'url' => url('/council')];
            foreach (array_slice((array) ($council['members'] ?? []), 0, 3) as $c)
                if (is_array($c) && ($c['slug'] ?? '') !== '' && ($c['name'] ?? '') !== '')
                    $out[] = ['kind' => 'council_member', 'target' => (string) $c['slug'], 'label' => (string) ($c['label'] ?? 'Council Member ' . $c['name']),
                        'meta' => 'Council member · ' . ((int) ($c['committees'] ?? 0) === 1 ? '1 committee' : number_format((int) ($c['committees'] ?? 0)) . ' committees'),
                        'url' => url('/council')];
            foreach (array_slice((array) ($council['bills'] ?? []), 0, 5) as $b)
                if (is_array($b) && ($b['file'] ?? '') !== '')
                    $out[] = ['kind' => 'council_bill', 'target' => (string) $b['file'],
                        'label' => $b['file'] . (($b['name'] ?? '') !== '' ? ': ' . $b['name'] : ''),
                        'meta' => trim('Council bill · ' . ($b['status'] ?? '') . (($b['committee'] ?? '') !== '' ? ' · ' . $b['committee'] : ''), ' ·'),
                        'url' => (string) ($b['url'] ?? url('/council'))];
        }
        // The words themselves, as a Council topic and a City Record search (Following plan §7): the bills listed above
        // are what such a topic matches today, its preview. Offered for words, never for a bill number alone.
        $words = trim(preg_replace('/\s+/', ' ', $q));
        if (preg_match('/[A-Za-z]{3,}/', $words) && !preg_match('/^\s*int\.?\s*(no\.?\s*)?[0-9]{1,4}\s*-\s*[0-9]{4}/i', $words)) {
            $out[] = ['kind' => 'council_topic', 'target' => '', 'q' => $words, 'label' => 'Council bills about "' . $words . '"',
                'meta' => 'A new bill whose name or title has these words, and its later steps', 'url' => url('/council')];
            $out[] = ['kind' => 'notices', 'target' => '', 'q' => $words, 'label' => 'City Record notices about "' . $words . '"',
                'meta' => 'Public hearings and agency rules whose title or agency has these words', 'url' => route('noticesSection', ['section' => 'all'])];
        }
        return $out;
    }
}
