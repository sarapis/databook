<?php
namespace App\Http\Controllers;

use Illuminate\Http\Request;
use App\Custom\Breadcrumbs;
use App\Custom\DatabookAPI;


class People extends Controller
{

    /**
     * Show districts main view.
     *
     * @return \Illuminate\View\View
     */
    public function main()
    {
        return view('people', [
					'breadcrumbs' => Breadcrumbs::people(),
					'url' => DatabookAPI::url("/get/titles/positionschedule_positions"),
				   ####### seo ########
					'pagetitle' => 'People',
					'snippet' => '',
				]);
    }
	
    /**
     * Show district section.
     *
     * @return \Illuminate\View\View
     */
    public function search($req, $tbl)
    {
		return view('peoplesearchresults', [
					'breadcrumbs' => Breadcrumbs::people(),
					'url' => DatabookAPI::url("/search/people/{$req}/{$tbl}"),
					'req' => urldecode($req),
					'tbl' => $tbl,
				   ####### seo ########
					'pagetitle' => 'People',
					'snippet' => '',
				]);
    }

    /**
     * Show district section.
     *
     * @return \Illuminate\View\View
     */
    public function person($id, $slug)
    {
		$person = DatabookAPI::req("/get/people/{$id}?name=" . urlencode($slug))[0] ?? [];
		if (!$person) {
			return abort(404);
		}
		$prefix = preg_replace('~\d~', '', $id);
		$map = ['cl' => 'civillist', 'cla' => 'civillistactive', 'gb' => 'nycgreenbook', 'pr' => 'payrolldata'];
		if (!array_key_exists($prefix, $map)) {
			// Fallback or abort if ID format is invalid
			return abort(404);
		}
		$tbl = $map[$prefix];
		$uid = preg_replace('~[a-z]~si', '', $id);
		$name = ['civillistactive' => implode(' ', [$person['First Name'] ?? '', $person['MI'] ?? '', $person['Last Name'] ?? '']),
				 'civillist' => $person['EMPLOYEE NAME'] ?? '',
				 'nycgreenbook' => implode(' ', [$person['First Name'] ?? '', $person['Middle Initial'] ?? '', $person['Last Name'] ?? '']),
				 'payrolldata' => implode(' ', [$person['First Name'] ?? '', $person['Mid Init'] ?? '', $person['Last Name'] ?? '']),
				][$tbl];
		$req = urlencode($name);
		$ds = DatabookAPI::req('/get/datasets/profile/' . rawurlencode([
				'civillist' => 'Civil List',
				'civillistactive' => 'Civil Service List (Active)',
				'nycgreenbook' => 'Greenbook',
				'payrolldata' => 'Citywide Payroll Data (Fiscal Year)',
			][$tbl]))[0] ?? null;
		// Search engines list only public people: the Green Book and elected officials, both read from
		// the data (api modules/personindex, owner 2026-12-04). Everyone else's page is noindex and
		// keeps a generic title, description and share card, so their name and pay are not put in a result.
		$public = ($person['db-indexable'] ?? false) === true;
		$cleanName = trim((string) preg_replace('~\s+~', ' ', $name));
		$role = trim((string) ($person['Title Description'] ?? $person['Office Title'] ?? $person['wegov-service-title-desc'] ?? ''));
		$agency = trim((string) ($person['wegov-org-name'] ?? ''));
		$personLd = $public ? array_filter(['@context' => 'https://schema.org', '@type' => 'Person', 'name' => $cleanName,
				'jobTitle' => $role ?: null,
				'worksFor' => $agency ? ['@type' => 'GovernmentOrganization', 'name' => $agency] : null]) : null;
		return view('person', [
					'indexable' => $public,
					'personLd' => $personLd,
					'metaDescription' => $public
						? trim($cleanName . ($role ? ", {$role}" : '') . ($agency ? " at {$agency}" : '')
							. (($person['db-indexable-why'] ?? '') === 'greenbook'
								? ": title and agency from the City's Green Book."     // the Green Book carries no pay
								: ': title, agency and pay from City records.'))
						: null,
					'breadcrumbs' => Breadcrumbs::person($id, $slug, preg_replace('~\s+~', ' ', $name)),
					'url' => DatabookAPI::url("/search/people/{$req}/all"),
					'person' => $person,
					'dataset' => $ds,
					'tbl' => $tbl,
					'id' => $id,
					'slug' => $slug,
					'uid' => $uid,
					'name' => $name,
					'req' => $req,
				   ####### seo ########
					'pagetitle' => $public ? \App\Custom\TabTitle::parts($cleanName, $role ?: null, $role ? null : 'People') : 'People',
					'snippet' => '',
				]);
    }
}