<?php
namespace App\Http\Controllers;

use Illuminate\Http\Request;
use App\Custom\CROLDatasets;
use App\Custom\Breadcrumbs;
use App\Custom\DatabookAPI;


class Notices extends Controller
{
    /**
     * Show notice section.
     *
     * @return \Illuminate\View\View
     */
    public function section($section)
    {
		$ds = new CROLDatasets();
		$details = $ds->get($section);
		
		// Get actual CROL last updated date from ingestion log
		$crolLastUpdated = null;
		$lastUpdatedResult = DatabookAPI::req('/get/notices/lastupdated');
		if (!empty($lastUpdatedResult[0]['last_updated'])) {
			$crolLastUpdated = \App\Custom\DateText::date($lastUpdatedResult[0]['last_updated']);
		}
		
		return $details
			? view('noticessection', [
					'section' => $section,
					'slist' => $ds->list,
					'menu' => $ds->menu,
					'breadcrumbs' => Breadcrumbs::noticesSect($section, $ds->list[$section]),
					'url' => DatabookAPI::url(str_replace('-', '', "/get/notices/{$section}/pubdate")),
					'dates_req_url' => DatabookAPI::url('/get/notices/years'),
					'dataset' => DatabookAPI::req('/get/datasets/profile/' . rawurlencode($details['fullname']))[0] ?? null,
					'crolLastUpdated' => $crolLastUpdated,
					'details' => $details,
				   ####### seo ########
					'pagetitle' => 'NYC City Record notices and hearings',
				])
			: abort(404);
    }
	
    /**
     * Return events ical feed.
     *
     * @return \Illuminate\View\View
     */
    public function ical()
    {
		// ⚠ req() is `false` on a failed call, and the view's @foreach over false was a 500;
		// a 503 a feed reader retries instead (review 2026-11-14 M4).
		$data = DatabookAPI::req('/get/notices/icalevents');
		if ($data === false)
			return \App\Custom\Unavailable::feed();
		return response()->view('icalevents', [
					'data' => $data,
					'dataset' => DatabookAPI::req('/get/datasets/profile/' . rawurlencode('City Record Online (CROL)'))[0] ?? null,
				])
				->header('Content-type', 'text/calendar')
			;
    }
	
    /**
     * Return news rss feed.
     *
     * @return \Illuminate\View\View
     */
    public function rss()
    {
		$data = DatabookAPI::req('/get/notices/rssnews');
		if ($data === false)
			return \App\Custom\Unavailable::feed();   // as ical() (review 2026-11-14 M4)
		return response()->view('rss', [
					'data' => $data,
					'dataset' => DatabookAPI::req('/get/datasets/profile/' . rawurlencode('City Record Online (CROL)'))[0] ?? null,
				])
				->header('Content-type', 'text/xml; charset=utf-8')
			;
    }
}