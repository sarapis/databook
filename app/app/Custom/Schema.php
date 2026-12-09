<?php
Namespace App\Custom;
use Illuminate\Support\Str;

class Schema
{
	static function org($dd, $context=true)
	{
		// `address`: the api's one choice (modules/orgaddress), never the raw seed.
		// ⚠ The district pages pass a community board or council row from
		// /get/orgs/bycd|bycc, which carries no choice; the Green Book lists
		// neither, so for those rows the seed IS the choice.
		preg_match_all('~^(.*?)(?:,?\s*(?:New York|NY)\s*)*([-\d]*)$~si', trim($dd['address'] ?? $dd['main_address'] ?? '', '"'), $addr, PREG_SET_ORDER);
		$shown = OrgName::shown($dd);
		$alt = ($shown !== '' && $shown !== trim((string) ($dd['name'] ?? ''))) ? ['alternateName' => $dd['name']] : [];
		return ($context ? ['@context' => 'https://schema.org'] : []) + [
			'@type' => 'GovernmentOrganization',
			// The name the page's <title> and heading show (OrgName::shown), the registry's beside it
			// (SEO review 2026-12-03: 25 profiles' JSON-LD named the org one way and the title another).
			'name' => $shown,
			'address' => 
				$addr[0][1] 
					? [
						'@type' => 'PostalAddress',
						'streetAddress' => $addr[0][1],
						'addressLocality' => 'New York',
						'addressRegion' => 'NY',
						'addressCountry' => 'United States',
						'postalCode' => $addr[0][2]
					]
				: [],
			'description' => preg_replace('~[\r\n]+~si', '; ', $dd['description']),
			'image' => [json_decode($dd['logo'], true)[0]['url'] ?? ''],
			'email' => $dd['email'],
			'telephone' => $dd['main_phone'],
			'faxNumber' => $dd['main_fax'],
			'sameAs' => array_diff([$dd['url'], $dd['facebook'], $dd['twitter']], ['', null]),
			'url' => route('orgProfile', ['id' => $dd['id'], 'orgslug' => Str::slug($dd['name'], '-')]),
		] + $alt;
	}
	
	
	static function place($dd, $context=false)
	{
		return ($context ? ['@context' => 'https://schema.org'] : []) + [
			'@type' => 'Place',
			'name' => $dd['name'],
			'geo'=> [
				'@type' => 'GeoCoordinates',
				'latitude' => $dd['lat'],
				'longitude' => $dd['lng']
			],
		];
	}
	
	
	static function project($dd, $org, $context=true)
	{
		return ($context ? ['@context' => 'https://schema.org'] : []) + [
			'@type' => 'Project',
			'name' => $dd['PROJECT_DESCR'],
			'description' => preg_replace('~[\r\n]+~si', '; ', "{$dd['PROJECT_ID']} - {$dd['PROJECT_DESCR']}"),
			'areaServed' => self::place(['lat' => $dd['LAT'], 'lng' => $dd['LNG'], 'name' => $dd['PROJECT_ID']]),
			'memberOf' => self::org($org, false),
			'url' => route('project', ['prjId' => $dd['PROJECT_ID'], 'prjslug' => Str::slug($dd['PROJECT_DESCR'], '-')]),
		];
	}


	static function districtFromFile($type, $id, $org=null)
	{
		$type = strtolower($type);
		$fn = public_path('data/'. ['cc' => 'cc', 'cd' => 'cd', 'nta' => 'nta', 'sd' => 'sd'][$type] . '.geojson');
		// ⚠ ONE OWNER — this map used to be typed here, in Organizations::sitemap()
		// and in districts.blade.php's JS, and the three disagreed (the sitemap's
		// had no `sd`). See App\Custom\DistrictName.
		$title = DistrictName::PREFIX[$type];
		$geojson = json_decode(file_get_contents($fn), true);
		$f = $type == 'nta' ? 'nameAlt' : 'nameCol';
		foreach ($geojson['features'] as $d)
			if ($d['properties'][$f] == $id)
			{
				$pp = [];
				if ($d['geometry']['type'] == 'MultiPolygon')
				{
					$poly = [];
					foreach ($d['geometry']['coordinates'] as $tmppoly)
						$poly = array_merge($poly, $tmppoly[0]);
				} else
					$poly = $d['geometry']['coordinates'][0];
				foreach ($poly as $point)
					$pp[] = "{$point[1]},{$point[0]}";
				$dd = [
					'name' => $title . $id,
					'geo' => implode(' ', $pp),
					'type' => $type,
					'id' => $id,
				];
				return self::district($dd, $org);
			}
		return [];
	}
	
	
	static function district($dd, $org=null, $context=true)
	{
		return ($context ? ['@context' => 'https://schema.org'] : []) + [
			'@type' => 'AdministrativeArea',
			'name' => $dd['name'],
			'geo' => [
				'@type' => 'GeoShape',
				'polygon' => $dd['geo'],
			],
			// ⚠ Landing section from DistDatasets, never a literal: an sd page's
			// canonical url used to name 'projects', a section sd does not have,
			// so every school-district page that rendered pointed its own
			// canonical at a 404.
			'url' => route('districtsPreset', ['type' => $dd['type'], 'id' => $dd['id'], 'dslug' => Str::slug($dd['name'], '-'), 'section' => (new DistDatasets())->defaultSection($dd['type'])]),
		] + ($org ? ['memberOf' => self::org($org, false)] : []);
	}


	/**
	 * schema.org Occupation for a civil service title's Overview (SEO review, 2026-12-01). Honest:
	 * the page describes the occupation, and its pay is the City's own salary band for the title
	 * (title_summary band_min/band_max, the Overview's figures), never a posting: Databook hires
	 * nobody, so no JobPosting. Null without a name, a band only when both ends are positive.
	 * Tests\Feature\TitleOccupationSchemaTest.
	 */
	static function occupation(?array $summary, string $code, string $url): ?array
	{
		$name = trim((string) ($summary['title'] ?? ''));
		if ($name === '')
			return null;
		$min = (float) ($summary['band_min'] ?? 0);
		$max = (float) ($summary['band_max'] ?? 0);
		return [
			'@context' => 'https://schema.org',
			'@type' => 'Occupation',
			'name' => $name,
			'identifier' => ['@type' => 'PropertyValue', 'propertyID' => 'NYC civil service title code', 'value' => $code],
			'url' => $url,
			'occupationLocation' => ['@type' => 'City', 'name' => 'New York, NY'],
			'description' => "A New York City civil service title (code {$code}).",
		] + ($min > 0 && $max >= $min ? ['estimatedSalary' => [
			'@type' => 'MonetaryAmountDistribution',
			'name' => "The City's salary band for this title",
			'currency' => 'USD',
			'duration' => 'P1Y',
			'minValue' => round($min),
			'maxValue' => round($max),
		]] : []);
	}
}