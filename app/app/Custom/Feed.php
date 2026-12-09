<?php

namespace App\Custom;

use Carbon\Carbon;

/**
 * The Feed (docs/WORKSPACE-PLAN.md §2; docs/FOLLOWING-EXPANSION-PLAN.md §11 Phase 1 step 5; canvas
 * boards 0 and 0b): what the signed-in person follows, newest first, filtered on the left by Show (all ·
 * new since your last visit) and From, and above the feed by a Kinds menu listing only the kinds present.
 * From is ONE filter (owner, 2026-12-03, when the Feed took in /my/updates and its follow-kind buttons):
 * the groups the person has (Work · Places · More follows), each with the kinds of follow in it; a group
 * stands for all of its kinds. Pure: the updates and follows the api returned (routers/follows.py) and
 * the query in; what the page draws out.
 */
class Feed
{
    /** The update kinds of the Kinds menu, in its order (Board 1's first): [key => [label, events]]. Every event a follow
     *  can hear (follow_kinds.json's options) has a kind, so "Other updates" holds only an event this list has not met
     *  (design review 2026-12-03, M5; test_every_event_a_follow_can_hear_has_a_kind). Keys are in Feed addresses: keep them. */
    public const KINDS = [
        'capital' => ['Capital projects', ['capital_new', 'capital_phase', 'capital_forecast', 'capital_budget', 'capital_spend',
            'capital_later', 'capital_update', 'near_capital', 'org_capital']],
        'counts' => ['Weekly counts', ['district_counts', 'near_counts']],
        'permits' => ['Permits and new buildings', ['dob_permit', 'near_new_buildings', 'near_demolitions']],
        'violations' => ['Violations and housing', ['hpd_violation_c', 'hpd_violation', 'vacate_order', 'hpd_litigation']],
        'contracts' => ['Contracts', ['amount_changed', 'end_changed', 'ending_soon', 'paid', 'vendor_contract_new', 'org_contracts', 'facility_operator']],
        'solicitations' => ['Solicitations', ['solicitation_new', 'solicitation_released', 'org_solicitations', 'search_rollup']],
        'exams' => ['Exams', ['exam_window']],
        'lists' => ['Lists and certifications', ['list_established', 'certified', 'list_expiring']],
        'postings' => ['Job postings', ['posting_new', 'posting_closing', 'posting_unlisted', 'postings_open', 'postings_summary', 'org_postings']],
        'council' => ['Council bills and hearings', ['council_introduced', 'council_progress', 'council_referred', 'council_hearing_scheduled',
            'council_hearing', 'council_amended', 'council_committee_vote', 'council_passed', 'council_mayor', 'council_law',
            'council_filed', 'council_laid_over', 'member_led', 'member_hearings', 'member_cosponsored']],
        'notices' => ['City Record notices', ['org_hearings', 'org_rules', 'org_notices_other']],
        'schools' => ['Schools', ['sca_project', 'sca_phase', 'sca_later', 'sca_budget', 'cafeteria']],
        'facilities' => ['Facilities', ['facility_record', 'facility_building', 'facility_capital', 'facility_changed', 'facility_unlisted']],
        'projects' => ['Project news', ['project_post', 'project_decision', 'project_question', 'project_document', 'project_revised',
            'project_task_done']],
        'news' => ['City news', ['city_news', 'org_news']],
        'budget' => ['Budget and workforce', ['org_budget', 'org_headcount', 'org_payroll']],
        'performance' => ['Performance and data', ['org_mmr', 'org_datasets']],
        'organizations' => ['Organization changes', ['org_changed']],
    ];

    /** How an item of each kind is drawn (Board 0/1's anatomy, design review M3 and p4): its icon, the kind as the
     *  label line names it, and the verb of its link. A City Record notice has no record of its own: it links its source. */
    public const KIND_LOOK = [
        'capital' => ['bi-cone-striped', 'capital project', 'See the project'],
        'counts' => ['bi-calendar-week', 'weekly count', 'See the district'],
        'permits' => ['bi-hammer', 'permit', 'See the building'],
        'violations' => ['bi-exclamation-triangle', 'violation', 'See the building'],
        'contracts' => ['bi-file-earmark-text', 'contract', 'See the contract'],
        'solicitations' => ['bi-megaphone', 'solicitation', 'See the solicitation'],
        'exams' => ['bi-pencil-square', 'exam', 'See the exam'],
        'lists' => ['bi-list-ol', 'list', 'See the list'],
        'postings' => ['bi-briefcase', 'job posting', 'See the posting'],
        'council' => ['bi-bank', 'Council', 'See the bill'],
        'notices' => ['bi-newspaper', 'City Record notice', 'Read the notice'],
        'schools' => ['bi-mortarboard', 'school', 'See the school'],
        'facilities' => ['bi-geo-alt', 'facility', 'See the facility'],
        'projects' => ['bi-people', 'project news', 'See the post'],
        'news' => ['bi-newspaper', 'City news', 'Read it'],
        'budget' => ['bi-cash-stack', 'budget', 'See the budget'],
        'performance' => ['bi-graph-up', 'performance', 'See the data'],
        'organizations' => ['bi-building', 'organization', 'See the organization'],
        'other' => ['bi-bell', 'update', 'See the record'],
    ];
    public const OTHER = 'other';

    /** A week's roll-up names several records (re-review 2026-12-04, N5: "2 contracts registered, 1 amended — See the
     *  contract"): its link says them in the plural when its lines count more than one. A kind not here keeps its verb:
     *  a district's weekly counts link the one district. */
    public const PLURAL_VERB = ['capital' => 'See the projects', 'permits' => 'See the permits', 'violations' => 'See the violations',
        'contracts' => 'See the contracts', 'solicitations' => 'See the solicitations', 'postings' => 'See the postings'];

    /** Every kind of follow the api's updates carry (routers/follows.py `my_updates`), as From names it, in its order.
     *  Moved from /my/updates' buttons (MyFollowing::KINDS) when the Feed took that page in. */
    public const FOLLOW_LABELS = ['title' => 'Titles', 'list_position' => 'Your place on a list', 'job_search' => 'Job searches',
        'saved_posting' => 'Saved postings', 'project' => 'Project sites', 'place_district' => 'Districts', 'place_building' => 'Buildings',
        'near' => 'Near a place', 'contract' => 'Contracts', 'search' => 'Solicitation alerts', 'vendor' => 'Vendors', 'org' => 'Organizations',
        'capital_project' => 'Capital projects', 'school' => 'Schools', 'facility' => 'Facilities', 'council_bill' => 'Council bills',
        'council_committee' => 'Council committees', 'council_member' => 'Council members', 'council_topic' => 'Council topics', 'notices' => 'City Record notices'];

    /** The updates one page of the Feed reads (the api's page cap); the filters apply to these, Older reads the next. */
    public const PAGE = 200;
    /** The api reads at most offset 5000 (routers/follows.py), so the Feed has at most this many pages. */
    public const MAX_PAGE = 26;

    /** Beneath the person's places (owner, 2026-12-04), the follows of a Places kind tied to none of them: "Other districts". */
    public const REST_LABELS = ['place_district' => 'Other districts', 'place_building' => 'Other buildings', 'near' => 'Near other places'];

    /** The follows a From value names one by one ("f12": follow 12), for the Work group's breakdown by follow (Board 1). */
    public static function fromFollows(array $from): array
    {
        $out = [];
        foreach ($from as $v)
            if (is_string($v) && preg_match('/^f([1-9]\d{0,9})$/', $v, $m))
                $out[] = (int) $m[1];
        return array_values(array_unique($out));
    }

    /** The saved places a From value names ("p3": place 3, Board 1's "Home · 120 Clinton St"). */
    public static function fromPlaces(array $from): array
    {
        $out = [];
        foreach ($from as $v)
            if (is_string($v) && preg_match('/^p([1-9]\d{0,9})$/', $v, $m))
                $out[] = (int) $m[1];
        return array_values(array_unique($out));
    }

    /** The Places kinds a From value names apart from the places ("other-place_district": the districts tied to no place). */
    public static function fromRest(array $from): array
    {
        $out = [];
        foreach ($from as $v)
            if (is_string($v) && str_starts_with($v, 'other-') && isset(self::REST_LABELS[substr($v, 6)]))
                $out[] = substr($v, 6);
        return array_values(array_unique($out));
    }

    /**
     * The person's saved places a follow is tied to (owner, 2026-12-04: a place's districts, its building and its "near"
     * roll up under it), as MyPlaces::recommended makes them: `near` targets the place's id; `place_building` its lot's
     * BBL; `place_district` one of its districts (`cc:33`, `cd:302`, `sd:15`). A district two places share is under both.
     * A precinct, borough or ZIP code is no place's: it stays under its kind. Place ids, in the places' order.
     */
    public static function placesOf(array $follow, array $places): array
    {
        $kind = (string) ($follow['kind'] ?? '');
        $target = strtolower(trim((string) ($follow['target'] ?? '')));
        $out = [];
        foreach ($places as $p) {
            if (!is_array($p) || !isset($p['id']))
                continue;
            $tied = match ($kind) {
                'near' => $target === (string) (int) $p['id'],
                'place_building' => ($bbl = PlaceLabel::bbl($p['bbl'] ?? null)) !== null && PlaceLabel::bbl($target) === $bbl,
                'place_district' => (bool) preg_match('/^(cc|cd|sd):(\d{1,3})$/', $target, $m)
                    && is_numeric($p[$m[1]] ?? null) && (int) $p[$m[1]] === (int) $m[2],
                default => false,
            };
            if ($tied)
                $out[] = (int) $p['id'];
        }
        return $out;
    }

    /** The follow kinds a From value stands for: a group's kinds, or the one kind. Unknown values stand for nothing. */
    public static function fromKinds(array $from): array
    {
        $groups = FollowKinds::groups();
        $out = [];
        foreach ($from as $v) {
            if (!is_string($v))
                continue;
            if (isset(self::FOLLOW_LABELS[$v]))
                $out[$v] = true;
            elseif (isset($groups[$v]))
                foreach (array_keys(self::FOLLOW_LABELS) as $k)
                    if (self::groupOf($k) === $v)
                        $out[$k] = true;
        }
        return array_values(array_filter(array_keys(self::FOLLOW_LABELS), fn ($k) => isset($out[$k])));
    }

    public static function kindOf(string $event): string
    {
        foreach (self::KINDS as $k => [, $events])
            if (in_array($event, $events, true))
                return $k;
        return self::OTHER;
    }

    /** A follow kind's From group (the kinds file's `group`): work, places or more. */
    public static function groupOf(string $followKind): string
    {
        return (string) (FollowKinds::get($followKind)['group'] ?? 'more');
    }

    /**
     * @param array $items the api's updates (each: kind, event, sentence, created_at, new, …)
     * @param array|null $follows the person's follows (for the From counts of follows with no update yet)
     * @param array $q show (all|new), from (groups and follow kinds), kinds (list of Kinds keys), page (1…)
     * @param int|null $all how many updates there are in all (the api's `total`); null: just these
     * @param array $places the person's saved places (App\Identity\Places::all), for From's Places by place; [] for none
     * @return array{show: string, from: array, kinds: array, sources: array, kindsPresent: array, items: array, total: int, shown: int, buckets: array, page: int, pages: int, all: int}
     */
    public static function build(array $items, ?array $follows, array $q, ?Carbon $now = null, ?int $all = null, array $places = []): array
    {
        $now = ($now ?? Carbon::now('America/New_York'))->copy()->setTimezone('America/New_York');
        $groupLabels = FollowKinds::groups();
        $show = ($q['show'] ?? 'all') === 'new' ? 'new' : 'all';
        $from = self::fromKinds((array) ($q['from'] ?? []));
        $fromFollows = self::fromFollows((array) ($q['from'] ?? []));
        $fromPlaces = self::fromPlaces((array) ($q['from'] ?? []));
        $fromRest = self::fromRest((array) ($q['from'] ?? []));
        $page = max(1, min(self::MAX_PAGE, (int) ($q['page'] ?? 1)));
        $all = max($all ?? 0, count($items) + ($page - 1) * self::PAGE);
        $kinds = array_values(array_intersect((array) ($q['kinds'] ?? []), array_merge(array_keys(self::KINDS), [self::OTHER])));

        // From: only the kinds the person has (a follow, or an update), each with its count of updates on this page,
        // under its group, each group with the sum. A kind the file does not name is never offered.
        // Work is broken down follow by follow (Board 1: "Work → each follow"); Places and More follows by kind.
        $items = self::tidy($items);
        $has = [];
        $byFollow = [];
        foreach ((array) $follows as $f)
            if (is_array($f) && isset(self::FOLLOW_LABELS[$f['kind'] ?? ''])) {
                $has[$f['kind']] ??= 0;
                if (self::groupOf($f['kind']) === 'work' && is_numeric($f['id'] ?? null))
                    $byFollow[(int) $f['id']] ??= ['label' => (string) ($f['label'] ?? ''), 'kind' => $f['kind'], 'count' => 0];
            }
        foreach ($items as $u)
            if (isset(self::FOLLOW_LABELS[$u['kind'] ?? ''])) {
                $has[$u['kind']] = ($has[$u['kind']] ?? 0) + 1;
                if (self::groupOf($u['kind']) === 'work' && is_numeric($u['follow_id'] ?? null)) {
                    $byFollow[(int) $u['follow_id']] ??= ['label' => (string) ($u['label'] ?? ''), 'kind' => $u['kind'], 'count' => 0];
                    $byFollow[(int) $u['follow_id']]['count']++;
                }
            }
        // A follow From names that the person no longer has stands for nothing, like an unknown kind.
        $fromFollows = array_values(array_filter($fromFollows, fn ($id) => isset($byFollow[$id])));

        // Places by place (owner, 2026-12-04; Board 1 without its radius picker, which is the follow's, so Following's):
        // each saved place a follow is tied to, by its name and main address, then the follows tied to none under their
        // kinds. A Places kind with both is split: its rest is "other-<kind>". Every count below is the filter's own.
        $placeOf = [];                                   // follow id => [place id, …]
        foreach ((array) $follows as $f)
            if (is_array($f) && is_numeric($f['id'] ?? null) && isset(self::REST_LABELS[$f['kind'] ?? '']))
                $placeOf[(int) $f['id']] = self::placesOf($f, $places);
        $tiedPlaces = array_values(array_unique(array_merge([], ...array_values($placeOf))));
        $atPlaces = fn (array $u): array => $placeOf[(int) ($u['follow_id'] ?? 0)] ?? [];
        $isRest = fn (array $u): bool => isset(self::REST_LABELS[$u['kind'] ?? '']) && !$atPlaces($u);
        $atSome = $restHas = [];                         // Places kinds with a follow at a place; with one (or an update) at none
        foreach ((array) $follows as $f)
            if (is_array($f) && is_numeric($f['id'] ?? null) && isset(self::REST_LABELS[$f['kind'] ?? '']))
                if ($placeOf[(int) $f['id']])
                    $atSome[$f['kind']] = true;
                else
                    $restHas[$f['kind']] = true;
        foreach ($items as $u)
            if ($isRest($u))
                $restHas[$u['kind']] = true;
        $split = array_keys(array_intersect_key($atSome, $restHas));
        // A place From names that is not the person's, or has no follow, stands for nothing; so does the rest of a kind
        // that is not split (the kind itself is its row).
        $fromPlaces = array_values(array_filter($fromPlaces, fn ($id) => in_array($id, $tiedPlaces, true)));
        $fromRest = array_values(array_intersect($fromRest, $split));

        // A follow kind named like an update kind ("Contracts", "City Record notices") says it is the follow (re-review
        // 2026-12-04, N6: From's "Contracts 0" beside Kinds' "Contracts 4" read as a contradiction): "Contracts you follow".
        $kindLabels = array_column(self::KINDS, 0);
        $sources = [];
        foreach (array_keys($groupLabels) as $g)
            foreach (self::FOLLOW_LABELS as $k => $label)
                if (array_key_exists($k, $has) && self::groupOf($k) === $g) {
                    $sources[$g] ??= ['label' => $groupLabels[$g], 'count' => 0, 'kinds' => []];
                    $sources[$g]['count'] += $has[$k];
                    $sources[$g]['kinds'][$k] = ['label' => in_array($label, $kindLabels, true) ? $label . ' you follow' : $label, 'count' => $has[$k]];
                }
        if (isset($sources['work']))
            foreach ($byFollow as $id => $f)
                if ($f['label'] !== '')
                    $sources['work']['follows']['f' . $id] = $f;
        foreach ($sources as $g => $s)
            $sources[$g]['has'] = array_keys($s['kinds']);
        if (isset($sources['places']) && $tiedPlaces) {
            // Each place, Home first (Places::all's order), with the kinds of follow it holds, counted as the filter lists.
            foreach ($places as $p)
                if (is_array($p) && in_array((int) ($p['id'] ?? 0), $tiedPlaces, true)) {
                    $pid = (int) $p['id'];
                    $kindsAt = [];
                    foreach ((array) $follows as $f)
                        if (is_array($f) && in_array($pid, $placeOf[(int) ($f['id'] ?? 0)] ?? [], true))
                            $kindsAt[$f['kind']] = true;
                    $sources['places']['places']['p' . $pid] = ['label' => (string) ($p['name'] ?? ''),
                        'address' => PlaceLabel::label($p['label'] ?? null, $p['bin'] ?? null, $p['bbl'] ?? null),
                        'kinds' => array_values(array_intersect(array_keys(self::REST_LABELS), array_keys($kindsAt))),
                        'count' => count(array_filter($items, fn ($u) => in_array($pid, $atPlaces($u), true)))];
                }
            // Beneath them, the follows at no place, by kind: the whole kind when none of it is at a place.
            $rest = [];
            foreach (array_keys($sources['places']['kinds']) as $k)
                if (isset($restHas[$k]))
                    $rest[in_array($k, $split, true) ? 'other-' . $k : $k] = ['label' => self::REST_LABELS[$k], 'kind' => $k,
                        'count' => count(array_filter($items, fn ($u) => ($u['kind'] ?? '') === $k && $isRest($u)))];
            $sources['places']['kinds'] = $rest;
        }

        // Kinds: only those present, with counts, before the Kinds filter (so the menu never empties itself).
        $present = [];
        foreach ($items as $u) {
            $k = self::kindOf((string) ($u['event'] ?? ''));
            $present[$k] = ($present[$k] ?? 0) + 1;
        }
        $kindsPresent = [];
        foreach (array_merge(array_keys(self::KINDS), [self::OTHER]) as $k)
            if (isset($present[$k]))
                $kindsPresent[$k] = ['label' => self::KINDS[$k][0] ?? 'Other updates', 'count' => $present[$k]];

        // What the phone sheet counts as its ticks change ("Show N updates", Board 9; N7): each update of this page with
        // what the filters below read, so the page counts exactly as this does.
        $facets = array_map(fn ($u) => ['k' => (string) ($u['kind'] ?? ''),
            'g' => isset(self::FOLLOW_LABELS[$u['kind'] ?? '']) ? self::groupOf((string) $u['kind']) : null,
            'f' => is_numeric($u['follow_id'] ?? null) && in_array((int) $u['follow_id'], array_keys($byFollow), true) ? (int) $u['follow_id'] : null,
            't' => $u['feed_kind'], 'n' => (bool) ($u['new'] ?? false)]
            + ($atPlaces($u) ? ['p' => $atPlaces($u)] : []) + ($isRest($u) && in_array($u['kind'], $split, true) ? ['o' => true] : []), $items);

        $shown = array_values(array_filter($items, function ($u) use ($show, $from, $fromFollows, $fromPlaces, $fromRest, $atPlaces, $isRest, $kinds) {
            if ($show === 'new' && !($u['new'] ?? false))
                return false;
            if (($from || $fromFollows || $fromPlaces || $fromRest) && !in_array((string) ($u['kind'] ?? ''), $from, true)
                && !in_array((int) ($u['follow_id'] ?? 0), $fromFollows, true)
                && !array_intersect($atPlaces($u), $fromPlaces)
                && !(in_array((string) ($u['kind'] ?? ''), $fromRest, true) && $isRest($u)))
                return false;
            if ($kinds && !in_array(self::kindOf((string) ($u['event'] ?? '')), $kinds, true))
                return false;
            return true;
        }));

        // Today · Yesterday · This week · a week's counts rolled up · Older, by the EVENT's own date (design review M2:
        // they were sorted by when Databook saw them, so a backfill put two-week-old news under Today), never a day after
        // Databook saw it. An update the City published no date for is Older, never Today.
        $today = $now->copy()->startOfDay();
        foreach ($shown as $i => $u) {
            $shown[$i]['day'] = self::dayOf($u, $now);
            // A roll-up's head names its week (Board 1: "Council District 33 · the week of November 23"; N5).
            if (!empty($u['week']) && ($w = self::weekStart($u['week'])))
                $shown[$i]['week_label'] = 'the week of ' . $w->format($w->year === $now->year ? 'F j' : 'F j, Y');
        }
        $order = array_keys($shown);
        usort($order, fn ($a, $b) => [$shown[$b]['day'] ? $shown[$b]['day']->timestamp : PHP_INT_MIN, $a]
            <=> [$shown[$a]['day'] ? $shown[$a]['day']->timestamp : PHP_INT_MIN, $b]);
        $shown = array_map(fn ($i) => $shown[$i], $order);

        // Numbered as the map numbers its pins (App\Custom\FeedMap): the update's place in what is shown.
        foreach ($shown as $i => $u)
            $shown[$i]['n'] = $i + 1;

        $buckets = ['Today' => [], 'Yesterday' => [], 'This week' => []];
        $weeks = [];
        $older = [];
        foreach ($shown as $u) {
            if (!empty($u['week'])) {
                $weeks[$u['week']][] = $u;
                continue;
            }
            $days = $u['day'] ? (int) $u['day']->diffInDays($today) : 99;
            if ($days <= 0)
                $buckets['Today'][] = $u;
            elseif ($days === 1)
                $buckets['Yesterday'][] = $u;
            elseif ($days < 7)
                $buckets['This week'][] = $u;
            else
                $older[] = $u;
        }
        // A week's counts, one block per district with a line per measure (Board 1, design review M4): the newest is
        // "This week, rolled up" while it is the last full week; an older one is named by its week.
        $first = true;
        foreach ($weeks as $week => $us) {
            $start = self::weekStart($week);
            $recent = $first && $start && $start->copy()->addDays(13)->gte($today);
            $buckets[$recent ? 'This week, rolled up' : 'Week of ' . $week . ', rolled up'] = $us;
            $first = false;
        }
        $buckets['Older'] = $older;
        $buckets = array_filter($buckets);

        return ['show' => $show, 'from' => $from, 'fromFollows' => $fromFollows, 'fromPlaces' => $fromPlaces,
            'fromValues' => array_merge($from, array_map(fn ($id) => 'f' . $id, $fromFollows), array_map(fn ($id) => 'p' . $id, $fromPlaces),
                array_map(fn ($k) => 'other-' . $k, $fromRest)), 'kinds' => $kinds, 'sources' => $sources,
            'kindsPresent' => $kindsPresent, 'facets' => $facets, 'total' => count($items), 'shown' => count($shown), 'buckets' => $buckets, 'items' => $shown,
            'unseen' => count(array_filter($items, fn ($u) => $u['new'] ?? false)),
            'page' => $page, 'pages' => min(self::MAX_PAGE, max(1, (int) ceil($all / self::PAGE))), 'all' => $all];
    }

    /** The day an update is filed under: the event's own date, never later than the day Databook saw it (a later date is
     *  a deadline the sentence states, not when it happened); null when the City published none. New York time. */
    public static function dayOf(array $u, Carbon $now): ?Carbon
    {
        $today = $now->copy()->setTimezone('America/New_York')->startOfDay();
        $seen = null;
        try {
            if (!empty($u['created_at']))
                $seen = Carbon::parse((string) $u['created_at'])->setTimezone('America/New_York')->startOfDay();
        } catch (\Throwable) {
            $seen = null;
        }
        $on = (string) ($u['occurred_on'] ?? '');
        if (!preg_match('/^\d{4}-\d{2}-\d{2}/', $on))
            return null;
        try {
            $d = Carbon::parse(substr($on, 0, 10), 'America/New_York')->startOfDay();
        } catch (\Throwable) {
            return null;
        }
        $cap = $seen && $seen->lt($today) ? $seen : $today;
        return $d->gt($cap) ? $cap : $d;
    }

    private static function weekStart(string $week): ?Carbon
    {
        try {
            return Carbon::parse($week, 'America/New_York')->startOfDay();
        } catch (\Throwable) {
            return null;
        }
    }

    /**
     * Each update as Board 0/1 draws it, and the feed without repeats (design review 2026-12-03, M3, M4, M6):
     * - `feed_kind`, `icon`, `noun`, `verb`; `text`: the sentence without a leading "<the follow's name>:" that the
     *   label line already shows; `href`: its record, else (a City Record notice) its City source;
     * - a week's counts ("Week of November 23, 2026 in Council District 33: 406 HPD violations (29 class C, …), 88 DOB
     *   permits issued.") becomes `week` and `lines`, one per measure, the measures that counted none dropped; a week
     *   that counted nothing at all ("0 NYPD complaints reported") is dropped;
     * - the same bill or solicitation heard twice by one follow ("was referred" and "was referred again"; "open for
     *   responses" and "status Released") is one update: the first the api lists, its newest.
     * Pure: the api's items in, in their order.
     */
    public static function tidy(array $items): array
    {
        $out = [];
        $seen = [];
        foreach ($items as $u) {
            if (!is_array($u))
                continue;
            $k = self::kindOf((string) ($u['event'] ?? ''));
            [$icon, $noun, $verb] = self::KIND_LOOK[$k] ?? self::KIND_LOOK['other'];
            $sentence = trim((string) ($u['sentence'] ?? ''));
            $u['feed_kind'] = $k;
            $u += ['icon' => $icon, 'noun' => $noun, 'verb' => $verb];
            $u['href'] = !empty($u['record_url']) ? (string) $u['record_url'] : null;
            if (!$u['href'] && in_array($k, ['notices', 'news'], true) && !empty($u['source_url']))
                $u['href'] = (string) $u['source_url'];
            if (preg_match('/^Week of ([A-Z][a-z]+ \d{1,2}, \d{4}) (?:in|at) (.+?): (.+?)\.?$/u', $sentence, $m)) {
                $lines = array_values(array_filter(array_map('trim', self::measures($m[3])),
                    fn ($l) => $l !== '' && !preg_match('/^0(\s|$)/', $l)));
                if (!$lines)
                    continue;
                $u['week'] = $m[1];
                $u['lines'] = array_map(fn ($l) => self::upperFirst($l), $lines);
                $n = array_sum(array_map(fn ($l) => preg_match('/^([\d,]+)\s/', $l, $c) ? (int) str_replace(',', '', $c[1]) : 0, $lines));
                if ($n > 1 && isset(self::PLURAL_VERB[$k]))
                    $u['verb'] = self::PLURAL_VERB[$k];
                $u['text'] = implode('; ', $lines) . '.';
            } else {
                $u['text'] = self::withoutName($sentence, (string) ($u['label'] ?? ''));
            }
            if (in_array($k, ['council', 'solicitations'], true)) {
                $id = $u['href'] ?: (preg_match('/\b(?:Int|Res|LU|T|M|SLR)\s?\d{1,5}-\d{4}\b|\b\d{5}[A-Z]\d{4}\b/', $sentence, $mm) ? $mm[0] : null);
                if ($id !== null) {
                    $key = ($u['follow_id'] ?? '') . '|' . $k . '|' . $id;
                    if (isset($seen[$key]))
                        continue;
                    $seen[$key] = true;
                }
            }
            $out[] = $u;
        }
        return $out;
    }

    /** "2 contracts registered ($10,973,912 committed), 1 amended" → its measures, split on commas outside brackets. */
    private static function measures(string $s): array
    {
        $out = [''];
        $depth = 0;
        foreach (preg_split('//u', $s, -1, PREG_SPLIT_NO_EMPTY) as $ch) {
            if ($ch === '(')
                $depth++;
            elseif ($ch === ')')
                $depth = max(0, $depth - 1);
            if ($ch === ',' && $depth === 0) {
                $out[] = '';
                continue;
            }
            $out[count($out) - 1] .= $ch;
        }
        return $out;
    }

    /** The sentence without a leading "<name>: " when the name is the follow's own (the label line shows it). */
    private static function withoutName(string $sentence, string $label): string
    {
        $p = strpos($sentence, ': ');
        if ($p === false || $p > 160 || trim($label) === '')
            return $sentence;
        $lead = mb_strtolower(trim(substr($sentence, 0, $p)));
        $name = mb_strtolower(trim($label));
        if ($lead === '' || ($lead !== $name && !str_ends_with($name, ' ' . $lead)))
            return $sentence;
        $rest = trim(substr($sentence, $p + 2));
        return $rest === '' ? $sentence : self::upperFirst($rest);
    }

    private static function upperFirst(string $s): string
    {
        return mb_strtoupper(mb_substr($s, 0, 1)) . mb_substr($s, 1);
    }
}
