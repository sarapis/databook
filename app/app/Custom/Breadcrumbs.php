<?php
Namespace App\Custom;
use Illuminate\Support\Str;
use App\Custom\CapitalSlug;

/**
 * Page trails. ⚠ The Capital chain is the nav's (SiteNav): the section is Capital Projects
 * (/projects), and Capital (/projects/about) is one of its pages, never its parent.
 * Whether a trail shows is SiteNav::showCrumbs; no view writes its own.
 */
class Breadcrumbs
{
	static public $root = [];

	static function root()
	{
		$rr = self::$root;
		return $rr;
	}

	static function about()
	{
		return array_merge(self::$root, [['', 'About']]);
	}

	static function orgsHome()
	{
		return array_merge(self::$root, [['', 'Organizations']]);
	}

	static function orgs()
	{
		// Organizations › City Agencies (/organizations is the section's overview).
		return array_merge(self::$root, [[route('orgs'), 'Organizations'], [route('orgsAgencies'), 'City Agencies']]);
	}

	static function orgsChart()
	{
		return array_merge(self::$root, [[route('orgs'), 'Organizations'], [route('orgsChart'), 'Chart']]);
	}

	static function orgsAll()
	{
		return array_merge(self::$root, [[route('orgs'), 'Organizations'], [route('orgsAll'), 'All']]);
	}

	static function org($id, $name)
	{
		return array_merge(self::$root, [
				[route('orgs'), 'Organizations'], 
				[route('orgProfile', ['id' => $id, 'orgslug' => Str::slug($name, '-')]), $name]
			]);
	}

	static function orgSect($id, $name, $sect, $sectN)
	{
		return array_merge(self::$root, [
				[route('orgs'), 'Organizations'], 
				[route('orgProfile', ['id' => $id, 'orgslug' => Str::slug($name, '-')]), $name],
				[route('orgSection', ['id' => $id, 'orgslug' => Str::slug($name, '-'), 'section' => $sect]), $sectN]
				//["/organization/{$id}/{$sect}", $sectN]
			]);
	}

	static function orgPrj($id, $name, $sect, $sectN, $prjId, $prjN)
	{
		return array_merge(self::$root, [
				[route('projects'), 'Capital Projects'],
				[route('orgProfile', ['id' => $id, 'orgslug' => Str::slug($name, '-')]), $name], 		//["/o/{$id}-" . Str::slug($name, '-'), $name], 
				[route('project', ['prjId' => $prjId, 'prjslug' => Str::slug($prjN, '-')]), $prjId], 		//["/organization/{$id}/{$sect}/{$prjId}", $prjId]
			]);
	}

	static function purePrj($prjId, $prjN)
	{
		return array_merge(self::$root, [
				[route('projects'), 'Capital Projects'], 												//['/capitalprojects', 'Capital Projects'], 
				[route('project', ['prjId' => $prjId, 'prjslug' => Str::slug($prjN, '-')]), $prjId], 		//["/organization/{$id}/{$sect}/{$prjId}", $prjId]
			]);
	}

	/** A district type's list: Districts / its submenu label (SiteNav, one owner). */
	static function districtType($type)
	{
		$href = route('districtsPresetType', ['type' => $type]);
		$label = collect(SiteNav::sections()['districts']['items'])->firstWhere(1, $href)[0] ?? 'Districts';
		return array_merge(self::$root, [[route('districts'), 'Districts'], [$href, $label]]);
	}

	static function districts()
	{
		return array_merge(self::$root, [[route('districts'), 'Districts']]);
	}


	static function schools()
	{
		return array_merge(self::$root, [
				[route('schools'), 'Schools'], 
			]);
	}


	static function schoolSect($distId, $distName, $code, $schoolName, $sect, $sectN)
	{
		return array_merge(self::$root, [
				[route('schools'), 'Schools'],
				[route('districtsPreset', ['type'=> 'sd', 'id' => $distId, 'section' => 'schools', 'dslug' => Str::slug($distName, '-')]), $distName],
				[route('school', ['code' => $code, 'slug' => Str::slug($schoolName, '-')]), $schoolName],
				[route('schoolSection', ['code' => $code, 'slug' => Str::slug($schoolName, '-'), 'section' => $sect]), $sectN]
			]);
	}


	static function auctions()
	{
		return array_merge(self::$root, [[route('auctions'), 'Auctions']]);
	}

	static function capital()
	{
		// Its label is the Capital Projects submenu's ("Capital"; "Introduction" from #993).
		$label = collect(SiteNav::sections()['projects']['items'])->firstWhere(1, route('capital'))[0] ?? 'Capital';
		return array_merge(self::$root, [[route('projects'), 'Capital Projects'], [route('capital'), $label]]);
	}

	static function projects()
	{
		return array_merge(self::$root, [[route('projects'), 'Capital Projects']]);
	}

	static function mProjects()
	{
		return array_merge(self::$root, [[route('projects'), 'Capital Projects'], [route('mProjects'), 'Minor Projects']]);
	}

	static function mProject($maprojid, $pName)
	{
		return array_merge(self::$root, [[route('projects'), 'Capital Projects'], [route('mProjects'), 'Minor Projects'], [route('mProject', ['maprojid' => $maprojid]), "{$pName} ({$maprojid})"]]);
	}

	static function prjTypes()
	{
		return array_merge(self::$root, [[route('projects'), 'Capital Projects'], [route('prjTypes'), 'Project Types']]);
	}

	static function prjType($tname)
	{
		return array_merge(self::$root, [
				[route('projects'), 'Capital Projects'], 
				[route('prjTypes'), 'Project Types'],
				[route('prjType', ['tslug' => CapitalSlug::make($tname)]), $tname],
			]);
	}

	static function categories()
	{
		return array_merge(self::$root, [	
				[route('projects'), 'Capital Projects'],
				[route('prjCategories'), 'Project Categories'],
			]);
	}

	static function category($cname)
	{
		return array_merge(self::$root, [
				[route('projects'), 'Capital Projects'],
				[route('prjCategories'), 'Project Categories'],
				[!empty($cname) ? route('prjStratCategory', ['cslug' => CapitalSlug::make($cname)]) : '#', $cname ?: 'Category'],
			]);
	}

	static function budgetLines()
	{
		return array_merge(self::$root, [
				[route('projects'), 'Capital Projects'],
				[route('budgetLines'), 'Budget Lines'],
			]);
	}

	static function budgetLine($blcode, $bltitle)
	{
		return array_merge(self::$root, [
				[route('projects'), 'Capital Projects'],
				[route('budgetLines'), 'Budget Lines'],
				[route('budgetLine', ['blcode' => $blcode]), "{$blcode}-{$bltitle}"],
			]);
	}

	static function prjCommitments()
	{
		return array_merge(self::$root, [
				[route('projects'), 'Capital Projects'],
				[route('prjCommitments'), 'Commitments'],
			]);
	}

	#### archived projects — delegate to /projects/ breadcrumbs #####

		static function capital_a() { return self::capital(); }
		static function prjTypes_a() { return self::prjTypes(); }
		static function prjType_a($tname) { return self::prjType($tname); }
		static function categories_a() { return self::categories(); }
		static function category_a($cname) { return self::category($cname); }
		static function budgetLines_a() { return self::budgetLines(); }
		static function budgetLine_a($blcode, $bltitle) { return self::budgetLine($blcode, $bltitle); }
		static function prjCommitments_a() { return self::prjCommitments(); }

	#### / archived projects #####

	static function titles()
	{
		return array_merge(self::$root, [[route('titles'), 'Titles']]);
	}

	static function titleSect($id, $name, $sect, $sectN)
	{
		return array_merge(self::$root, [
				[route('titles'), 'Titles'], 
				[route('title', ['id' => $id]), $name],									//["/titles/{$id}", $name], 
				[route('titleSection', ['id' => $id, 'section' => $sect]), $sectN],		//["/titles/{$id}/{$sect}", $sectN]
			]);
	}

	static function notices()
	{
		return array_merge(self::$root, [
				[route('news'), 'News']
			]);
	}

	static function noticesSect($sect, $sectN)
	{
		return array_merge(self::$root, [
				[route('news'), 'News'],
				// Notices is a page of News (2026-12-08): its lists sit under it.
				...($sect === 'all' ? [] : [[route('noticesSection', ['section' => 'all']), 'Notices']]),
				[route('noticesSection', ['section' => $sect]), $sectN]
			]);
	}

	static function people()
	{
		return array_merge(self::$root, [[route('people'), 'People']]);
	}

	static function person($id, $slug, $name)
	{
		return array_merge(self::$root, [
				[route('people'), 'People'],
				[route('peoplePerson', ['id' => $id, 'slug' => $slug]), $name]
			]);
	}


	static function procurement()
	{
		return array_merge(self::$root, [[route('procurement.index'), 'Procurement']]);
	}

	static function procurementVendors()
	{
		return array_merge(self::$root, [[route('procurement.index'), 'Procurement'], [route('procurement.vendors'), 'Vendors']]);
	}

	static function procurementContracts()
	{
		return array_merge(self::$root, [[route('procurement.index'), 'Procurement'], [route('procurement.contracts'), 'Contracts']]);
	}

	static function procurementSolicitations()
	{
		return array_merge(self::$root, [[route('procurement.index'), 'Procurement'], [route('procurement.solicitations'), 'Solicitations']]);
	}

	static function procurementAgency($name)
	{
		return array_merge(self::$root, [
				[route('procurement.index'), 'Procurement'],
				[route('procurement.agencies'), 'Agencies'],
				[null, $name]
			]);
	}

	static function procurementVendor($id, $name)
	{
		return array_merge(self::$root, [
				[route('procurement.index'), 'Procurement'],
				[route('procurement.vendors'), 'Vendors'],
				[route('procurement.vendor', ['id' => $id]), $name]
			]);
	}

	static function procurementContract($id, $name)
	{
		return array_merge(self::$root, [
				[route('procurement.index'), 'Procurement'],
				[route('procurement.contracts'), 'Contracts'],
				[route('procurement.contract', ['id' => $id]), $name]
			]);
	}

	static function procurementSolicitation($epin, $name)
	{
		return array_merge(self::$root, [
				[route('procurement.index'), 'Procurement'],
				[route('procurement.solicitations'), 'Solicitations'],
				[route('procurement.solicitation', ['epin' => $epin]), $name]
			]);
	}

	static function procurementTransactions()
	{
		return array_merge(self::$root, [[route('procurement.index'), 'Procurement'], [route('procurement.transactions'), 'Transactions']]);
	}

	static function procurementAgencies()
	{
		return array_merge(self::$root, [[route('procurement.index'), 'Procurement'], [route('procurement.agencies'), 'Agencies']]);
	}

	// The Finances section (docs/FINANCES-SECTION-PLAN.md): Budget, Revenue and Payroll
	// left Procurement on 2026-10-27; their old paths 301 here.
	static function finances()
	{
		return array_merge(self::$root, [[route('finances.index'), 'Finances']]);
	}

	static function financesPage($route, $label)
	{
		return array_merge(self::finances(), [[route($route), $label]]);
	}

	static function financesAgency($orgId, $name)
	{
		return array_merge(self::financesPage('finances.budget', 'Expense budget'),
			[[route('finances.budget.agency', ['id' => $orgId]), $name]]);
	}

}
