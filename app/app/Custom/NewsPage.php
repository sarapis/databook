<?php

namespace App\Custom;

use Illuminate\Support\Facades\Cache;

/**
 * The News section's model (docs/PROJECT-NEWS-PLAN.md §8; owner, 2026-12-07): the front page (/news), All news
 * (/news/all), the Calendar (/news/calendar), City Council (/news/council), Community boards (/news/boards) and
 * My feed (/news/my-feed). Every page reads ONE payload, /oce/city-news/all (OrgNews::newsPage: releases, board
 * meetings, the front page's picks, the calendar), plus /oce/city-news/data-week for "In the data". The api merges,
 * groups, picks and sorts; this class only filters what the reader asked for (a chip in the address) and reads the
 * reader's follows for the Following filter. Views compute nothing.
 */
class NewsPage
{
    /** Each filter's query key and the values it takes; a value outside them is ignored (never an error). */
    public const GROUPS = ['mayor', 'council', 'agencies', 'das', 'elected'];
    public const ITEM_KINDS = ['release', 'statement', 'testimony', 'digest'];
    public const EVENT_KINDS = ['council' => 'Council hearings', 'city-record' => 'City Record hearings', 'board' => 'Community boards'];
    public const BOROUGHS = ['Manhattan', 'Bronx', 'Brooklyn', 'Queens', 'Staten Island'];
    /** The front page's "This week" strip and the following line's window. */
    public const WEEK = 7;

    /**
     * "In the data" (/oce/city-news/data-week, modules/datanews.payload), or null when the api could not answer or
     * the answer is not that payload: the band is then left out, never shown with zeros. Cached 10 minutes; a
     * failure is never cached.
     */
    public static function dataWeek(): ?array
    {
        $cached = Cache::get('city_news_data_week_v1');
        if (is_array($cached))
            return $cached;
        $d = DatabookAPI::reqOCE('/oce/city-news/data-week', 8);
        if (!is_array($d) || !isset($d['contracts']['committed_count'], $d['lists']['established'], $d['exams']['open'], $d['bills']['introduced']))
            return null;
        Cache::put('city_news_data_week_v1', $d, 600);
        return $d;
    }

    /** The organization page an item or meeting links to (its News or Meetings tab), or null with no org. */
    public static function orgHref(?int $orgId, ?string $name): ?string
    {
        if (!$orgId)
            return null;
        return route('orgSection', ['id' => $orgId, 'orgslug' => \Illuminate\Support\Str::slug((string) $name, '-') ?: 'org',
            'section' => 'news']);
    }

    /** A filtered address: the current filters with `$change` applied (a null value removes that key). */
    public static function href(string $route, array $current, array $change = []): string
    {
        $q = array_filter(array_merge($current, $change), fn ($v) => $v !== null && $v !== '' && $v !== []);
        return route($route) . ($q ? '?' . http_build_query($q) : '');
    }

    // ── The reader's follows: the Following filter ────────────────────────────────────────────────────────────

    /**
     * What a signed-in reader follows that News can match: organizations (a newsroom, a community board) by id, and
     * Council committees by their full name. Null signed out, so a page offers no Following chip; empty sets when
     * they follow nothing News carries (the chip then says so). Read once per request (MyFollows).
     */
    public static function following(): ?array
    {
        if (!request()->attributes->get('me'))
            return null;
        $orgs = $committees = [];
        foreach (MyFollows::all() as $f) {
            $kind = $f['kind'] ?? null;
            $target = (string) ($f['target'] ?? '');
            if ($kind === 'org' && ctype_digit($target))
                $orgs[(int) $target] = true;
            elseif ($kind === 'council_committee' && $target !== '')
                $committees[mb_strtolower($target)] = true;
        }
        return ['orgs' => $orgs, 'committees' => $committees];
    }

    /** A release from something the reader follows. */
    public static function followsItem(array $item, array $following): bool
    {
        return !empty($item['org_id']) && isset($following['orgs'][(int) $item['org_id']]);
    }

    /** An event of something the reader follows: a board they follow, or a hearing of a committee they follow. */
    public static function followsEvent(array $ev, array $following): bool
    {
        if (!empty($ev['org_id']) && isset($following['orgs'][(int) $ev['org_id']]))
            return true;
        foreach ($ev['bodies'] ?? [] as $b)
            if (isset($following['committees'][mb_strtolower((string) $b)]))
                return true;
        return false;
    }

    /**
     * The front page's line for a signed-in reader: how many releases and events from what they follow are in the
     * last WEEK days and the next WEEK. Null signed out or when nothing matches (the line is then left out).
     */
    public static function followingLine(array $city, ?array $following): ?array
    {
        if ($following === null || !$following['orgs'] && !$following['committees'])
            return null;
        $since = date('Y-m-d', strtotime(($city['today'] ?? 'today') . ' -' . (self::WEEK - 1) . ' days'));
        $until = date('Y-m-d', strtotime(($city['today'] ?? 'today') . ' +' . self::WEEK . ' days'));
        $news = count(array_filter($city['items'] ?? [], fn ($i) => ($i['date'] ?? '') >= $since && self::followsItem($i, $following)));
        $events = count(array_filter($city['calendar']['items'] ?? [], fn ($e) => ($e['date'] ?? '') <= $until
            && !($e['deferred'] ?? false) && !($e['cancelled'] ?? false) && self::followsEvent($e, $following)));
        return $news + $events ? ['news' => $news, 'events' => $events] : null;
    }

    // ── All news ──────────────────────────────────────────────────────────────────────────────────────────────

    /** The filters All news reads from the address: group, newsroom (a source org id), kind, following. */
    public static function newsFilters(\Illuminate\Http\Request $r): array
    {
        $group = $r->textQuery('group', '');
        $kind = $r->textQuery('kind', '');
        $org = $r->textQuery('newsroom', '');
        return ['group' => in_array($group, self::GROUPS, true) ? $group : null,
                'kind' => in_array($kind, self::ITEM_KINDS, true) ? $kind : null,
                'newsroom' => ctype_digit($org) ? $org : null,
                'following' => $r->textQuery('following', '') === '1' ? '1' : null];
    }

    /**
     * All news's model: the rows the filters keep, each group's chip count (under the other filters), the newsrooms
     * of the chosen group with their counts (the side panel), and each kind's count.
     */
    public static function news(array $city, array $f, ?array $following): array
    {
        $items = $city['items'] ?? [];
        $byFollow = $f['following'] && $following !== null
            ? array_values(array_filter($items, fn ($i) => self::followsItem($i, $following))) : $items;
        $groupCounts = [];
        foreach ($byFollow as $i)
            $groupCounts[$i['group']] = ($groupCounts[$i['group']] ?? 0) + 1;
        $inGroup = $f['group'] ? array_values(array_filter($byFollow, fn ($i) => $i['group'] === $f['group'])) : $byFollow;
        $newsrooms = [];
        foreach ($inGroup as $i) {
            $k = (string) ($i['org_id'] ?? $i['publisher']);
            $newsrooms[$k] ??= ['id' => $i['org_id'] ? (string) $i['org_id'] : null, 'name' => $i['publisher'], 'count' => 0];
            $newsrooms[$k]['count']++;
        }
        uasort($newsrooms, fn ($a, $b) => [$b['count'], $a['name']] <=> [$a['count'], $b['name']]);
        $inRoom = $f['newsroom'] ? array_values(array_filter($inGroup, fn ($i) => (string) $i['org_id'] === $f['newsroom'])) : $inGroup;
        $kindCounts = array_fill_keys(self::ITEM_KINDS, 0);
        foreach ($inRoom as $i)
            $kindCounts[$i['kind'] ?? 'release'] = ($kindCounts[$i['kind'] ?? 'release'] ?? 0) + 1;
        $rows = $f['kind'] ? array_values(array_filter($inRoom, fn ($i) => ($i['kind'] ?? 'release') === $f['kind'])) : $inRoom;
        $groups = array_map(fn ($g) => $g + ['shown' => $groupCounts[$g['key']] ?? 0], $city['groups'] ?? []);
        return ['rows' => $rows, 'groups' => $groups, 'total' => count($byFollow),
                'newsrooms' => array_values($newsrooms), 'kindCounts' => $kindCounts,
                'kindLabels' => array_column($city['kinds'] ?? [], 'label', 'key')];
    }

    /** What the side panel says is missing from a group: the register's newsrooms Databook does not read. */
    public const NOT_READ = [
        'elected' => ['Bronx Borough President: no page Databook can read',
                      'Queens Borough President: nothing posted since February 4'],
        'das' => ['Bronx District Attorney: no page Databook can read',
                  'Staten Island District Attorney: its news page lists newspaper clippings, not releases'],
    ];

    // ── The calendar ──────────────────────────────────────────────────────────────────────────────────────────

    /** The filters the Calendar reads: day (one of the payload's days), kind, borough, following. */
    public static function calendarFilters(\Illuminate\Http\Request $r): array
    {
        $day = $r->textQuery('day', '');
        $kind = $r->textQuery('kind', '');
        $borough = $r->textQuery('borough', '');
        return ['day' => preg_match('/^\d{4}-\d{2}-\d{2}$/', $day) ? $day : null,
                'kind' => array_key_exists($kind, self::EVENT_KINDS) ? $kind : null,
                'borough' => in_array($borough, self::BOROUGHS, true) ? $borough : null,
                'following' => $r->textQuery('following', '') === '1' ? '1' : null];
    }

    /**
     * The Calendar's model: the day strip (every day of the payload's window with its count of events that will be
     * held, under the kind/borough/following filters), the chosen day's events (all days when none is chosen), and
     * each kind's count on the chosen day. A borough narrows boards only: a Council or City Record hearing is citywide.
     */
    public static function calendar(array $city, array $f, ?array $following): array
    {
        $cal = $city['calendar'] ?? ['items' => [], 'days' => 14, 'counts' => []];
        $today = $city['today'] ?? date('Y-m-d');
        $keep = function ($e) use ($f, $following) {
            if ($f['borough'] && $e['kind'] === 'board' && ($e['borough'] ?? null) !== $f['borough'])
                return false;
            if ($f['following'] && $following !== null && !self::followsEvent($e, $following))
                return false;
            return true;
        };
        $pool = array_values(array_filter($cal['items'], $keep));
        $days = [];
        for ($k = 0; $k <= (int) $cal['days']; $k++) {
            $d = date('Y-m-d', strtotime("$today +$k days"));
            $days[$d] = 0;
        }
        foreach ($pool as $e)
            if ((!$f['kind'] || $e['kind'] === $f['kind']) && !$e['deferred'] && !$e['cancelled'] && isset($days[$e['date']]))
                $days[$e['date']]++;
        $onDay = $f['day'] ? array_values(array_filter($pool, fn ($e) => $e['date'] === $f['day'])) : $pool;
        $kindCounts = array_fill_keys(array_keys(self::EVENT_KINDS), 0);
        foreach ($onDay as $e)
            $kindCounts[$e['kind']]++;
        $rows = $f['kind'] ? array_values(array_filter($onDay, fn ($e) => $e['kind'] === $f['kind'])) : $onDay;
        $byDay = [];
        foreach ($rows as $e)
            $byDay[$e['date']][] = $e;
        return ['days' => $days, 'byDay' => $byDay, 'kindCounts' => $kindCounts, 'total' => count($rows),
                'counts' => $cal['counts'] ?? [], 'gaps' => self::calendarGaps($city)];
    }

    /** The calendar parts the api could not read this time ('council', 'city-record'; review of #1649): each page
     *  says that part is missing, never that it has nothing. Returns the sentence, or null when nothing is missing. */
    public static function calendarGaps(array $city, ?string $only = null): ?string
    {
        $names = ['council' => 'City Council hearings', 'city-record' => 'City Record hearings'];
        $gone = array_values(array_intersect(array_keys($names), (array) ($city['calendar']['unavailable'] ?? [])));
        if ($only !== null)
            $gone = array_values(array_intersect($gone, [$only]));
        if (!$gone)
            return null;
        $list = implode(' and ', array_map(fn ($k) => $names[$k], $gone));
        return $list . ' could not be read just now, so ' . (count($gone) === 1 ? 'they are' : 'both are')
            . ' missing below. Please try again in a few minutes.';
    }

    /** The front page's "This week": the next WEEK days, each with its first few events and how many more. */
    public static function week(array $city, int $show = 3): array
    {
        $cal = $city['calendar']['items'] ?? [];
        $today = $city['today'] ?? date('Y-m-d');
        $out = [];
        for ($k = 0; $k < self::WEEK; $k++) {
            $d = date('Y-m-d', strtotime("$today +$k days"));
            $evs = array_values(array_filter($cal, fn ($e) => $e['date'] === $d && !$e['deferred'] && !$e['cancelled']));
            $out[$d] = ['events' => array_slice($evs, 0, $show), 'more' => max(0, count($evs) - $show), 'count' => count($evs)];
        }
        return $out;
    }

    // ── City Council and Community boards ─────────────────────────────────────────────────────────────────────

    /** City Council's model: its releases, its hearings ahead (each once, joint hearings merged), the week's bills. */
    public static function council(array $city, ?array $dataWeek): array
    {
        return ['releases' => array_values(array_filter($city['items'] ?? [], fn ($i) => $i['group'] === 'council')),
                'hearings' => array_values(array_filter($city['calendar']['items'] ?? [], fn ($e) => $e['kind'] === 'council')),
                'councilCounts' => $city['calendar']['counts']['council'] ?? null,
                'gaps' => self::calendarGaps($city, 'council'),
                'bills' => $dataWeek['bills'] ?? null];
    }

    /** A bill's page on intro.nyc ("Int 1221-2026" -> intro.nyc/1221-2026, as modules/follows.council_bill_url), or null. */
    public static function billHref(string $file): ?string
    {
        return preg_match('/^Int (\d{4})-(\d{4})$/', $file, $m) ? "https://intro.nyc/{$m[1]}-{$m[2]}" : null;
    }

    /** Community boards' model: each borough's boards with their meetings ahead, a borough chosen or all. */
    public static function boards(array $city, ?string $borough): array
    {
        $by = [];
        foreach ($city['calendar']['items'] ?? [] as $e) {
            if ($e['kind'] !== 'board' || ($borough && ($e['borough'] ?? null) !== $borough))
                continue;
            $b = $e['borough'] ?? 'Other';
            $by[$b][$e['who']]['org_id'] ??= $e['org_id'] ?? null;
            $by[$b][$e['who']]['meetings'][] = $e;
        }
        $order = array_flip(array_merge(self::BOROUGHS, ['Other']));
        uksort($by, fn ($a, $b) => ($order[$a] ?? 99) <=> ($order[$b] ?? 99));
        foreach ($by as &$boards)
            uksort($boards, 'strnatcasecmp');
        unset($boards);
        $counts = array_fill_keys(self::BOROUGHS, 0);
        foreach ($city['calendar']['items'] ?? [] as $e)
            if ($e['kind'] === 'board' && isset($counts[$e['borough'] ?? '']))
                $counts[$e['borough']]++;
        return ['byBorough' => $by, 'boroughCounts' => $counts];
    }
}
