<?php
Namespace App\Custom;
use Illuminate\Support\Str;

class SchoolsBuilder
{
	// Rows are the school register's (api /get/schools/all, modules/schoolregister). A school the register
	// could not place has no point: it is listed with no map feature, never drawn at 0,0.
	static function schoolsWithGeoJson($rawSchools)
	{
		$rr = [];
		foreach ($rawSchools as $s)
			$rr[] = $s + ['GEO_JSON' => (isset($s['lat'], $s['lng']) && $s['lat'] !== null) ? json_encode(self::schoolsGeoJson($s)) : null];

		return ['rows' => $rr];
	}

	static function schoolsGeoJson($s)
	{
		$lat = (float) $s['lat'];
		$lng = (float) $s['lng'];
		return [
					'type' => 'Feature',
					'properties' => [
						'N' => round($lat + 0.01, 6),
						'W' => round($lng - 0.01, 6),
						'S' => round($lat - 0.01, 6),
						'E' => round($lng + 0.01, 6),
						'SCHOOL_ID' => $s['location_code'],
						'DBN' => $s['dbn'],
						'NAME' => $s['name'],
						'TYPE' => $s['managed'] ?? null,
						'CATEGORY' => $s['level'] ?? null,
						'SCHOOL_DISTRICT' => $s['geo_district'] ?? null,
						'SCHOOL_DISTRICT_NAME' => $s['geo_district'] ?? null,
					],
					'geometry' => [
						'type' => 'Point',
						'coordinates' => [$lng, $lat]
					]
				];
	}

}
