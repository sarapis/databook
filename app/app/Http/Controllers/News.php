<?php

namespace App\Http\Controllers;

use App\Custom\CROLDatasets;
use App\Custom\DatabookAPI;
use App\Custom\NewsPage;
use App\Custom\OrgNews;
use Illuminate\Http\Request;

/**
 * The News section (owner, 2026-12-07; docs/PROJECT-NEWS-PLAN.md §8): one menu, News, with Front page, All news,
 * Calendar, Notices (the City Record's lists, Notices::section), City Council, Community boards and My feed.
 * Each page reads /oce/city-news/all once (OrgNews::newsPage, cached 10 minutes); App\Custom\NewsPage filters it.
 * The api down, a page says so and still renders (the front page keeps the City Record's notices).
 */
class News extends Controller
{
    /** The front page (/news): the lead, the top stories, a column per group, this week, on the record, in the data. */
    public function front(Request $request)
    {
        $city = OrgNews::newsPage();
        $ds = new CROLDatasets();
        $details = $ds->get('events');
        $crolLastUpdated = null;
        $lastUpdatedResult = DatabookAPI::req('/get/notices/lastupdated');
        if (!empty($lastUpdatedResult[0]['last_updated']))
            $crolLastUpdated = \App\Custom\DateText::date($lastUpdatedResult[0]['last_updated']);
        $following = NewsPage::following();
        return $this->private(view('news', [
            'breadcrumbs' => \App\Custom\Breadcrumbs::notices(),
            'slist' => $ds->list,
            'cityNews' => $city,
            'week' => $city ? NewsPage::week($city) : [],
            'dataWeek' => NewsPage::dataWeek(),
            'followingLine' => $city ? NewsPage::followingLine($city, $following) : null,
            'signedIn' => $following !== null,
            'dataset' => DatabookAPI::req('/get/datasets/profile/' . rawurlencode($details['fullname']))[0] ?? null,
            'crolLastUpdated' => $crolLastUpdated,
            'news' => DatabookAPI::req('/get/notices/frontnews') ?: [],
            'events' => DatabookAPI::req('/get/notices/frontevents') ?: [],
            'stats' => DatabookAPI::req('/get/notices/last30daysstats') ?: [],
            'globStats' => DatabookAPI::reqOCE('/pipeline/globstats') ?: json_decode(file_get_contents(public_path('data/globStats.json')), true),
            'pagetitle' => 'NYC government news, hearings, board meetings and City Record notices',
        ]), $following);
    }

    /** All news (/news/all): every newsroom's releases of the last month, filtered by the chips in the address. */
    public function all(Request $request)
    {
        $city = OrgNews::newsPage();
        $f = NewsPage::newsFilters($request);
        $following = NewsPage::following();
        if ($f['following'] && $following === null)
            $f['following'] = null;                        // signed out: the filter is offered, never applied
        return $this->private(view('news.all', [
            'cityNews' => $city, 'f' => $f, 'following' => $following,
            'model' => $city ? NewsPage::news($city, $f, $following) : null,
            'notRead' => NewsPage::NOT_READ[$f['group'] ?? ''] ?? [],
            'pagetitle' => 'All NYC government news',
        ]), $following);
    }

    /** The Calendar (/news/calendar): every hearing and board meeting of the next two weeks, each once. */
    public function calendar(Request $request)
    {
        $city = OrgNews::newsPage();
        $f = NewsPage::calendarFilters($request);
        $following = NewsPage::following();
        if ($f['following'] && $following === null)
            $f['following'] = null;
        return $this->private(view('news.calendar', [
            'cityNews' => $city, 'f' => $f, 'following' => $following,
            'model' => $city ? NewsPage::calendar($city, $f, $following) : null,
            'pagetitle' => 'NYC hearings and community board meetings',
        ]), $following);
    }

    /** City Council (/news/council): its releases, its hearings ahead and the bills introduced this week. */
    public function council()
    {
        $city = OrgNews::newsPage();
        $dataWeek = NewsPage::dataWeek();
        return view('news.council', [
            'cityNews' => $city, 'dataWeek' => $dataWeek,
            'model' => $city ? NewsPage::council($city, $dataWeek) : null,
            'pagetitle' => 'NYC City Council news, hearings and bills',
        ]);
    }

    /** Community boards (/news/boards): every board meeting ahead, by borough and board. */
    public function boards(Request $request)
    {
        $city = OrgNews::newsPage();
        $borough = $request->textQuery('borough', '');
        $borough = in_array($borough, NewsPage::BOROUGHS, true) ? $borough : null;
        return view('news.boards', [
            'cityNews' => $city, 'borough' => $borough,
            'model' => $city ? NewsPage::boards($city, $borough) : null,
            'pagetitle' => 'NYC community board meetings',
        ]);
    }

    /**
     * My feed (/news/my-feed): a signed-in reader's feed is /my, so they go there; anyone else sees what the feed
     * does and how to start one (owner, 2026-12-07).
     */
    public function myFeed(Request $request)
    {
        if ($request->attributes->get('me'))
            return redirect('/my');
        return view('news.my-feed', ['pagetitle' => 'My feed: follow NYC government']);
    }

    /** A page that read the reader's follows is theirs alone: never shared by a cache. */
    private function private($view, ?array $following)
    {
        $res = response($view);
        return $following !== null ? $res->header('Cache-Control', 'no-store, private') : $res;
    }
}
