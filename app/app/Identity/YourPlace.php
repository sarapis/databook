<?php

namespace App\Identity;

use Throwable;

/**
 * Your place (docs/FOLLOWING-PLAN.md §6a, owner 2026-11-08: "start first steps" of Phase 4): one
 * saved address per person and the links it opens on /my: its building (/building/{bin}), its lot's
 * owner (/owner/{bbl}) and its community, council and school districts. The browser finds the
 * address with NYC Planning's address search (GeoSearch, as you type), which gives its building
 * (BIN) and lot (BBL); `withDistricts` reads the districts from Databook's own building profile
 * (PLUTO, /get/building/{bin}). Every value's shape is checked before it is kept. Private: only the person's own /my reads it (accounts DB, never granted to the api).
 */
class YourPlace
{
    /** The person's Home (App\Identity\Places, since 2026-12-03 several places with one Home), or null. */
    public static function of(int $personId): ?array
    {
        return Places::home($personId);
    }

    /** The values as kept, or null when the address could not be read. Every field is checked. */
    public static function clean(array $in): ?array
    {
        $label = trim(preg_replace('/\s+/', ' ', (string) ($in['label'] ?? '')));
        if ($label === '' || mb_strlen($label) > 200)
            return null;
        $pick = fn ($k, $re) => preg_match($re, (string) ($in[$k] ?? '')) ? (string) $in[$k] : null;
        $out = ['label' => $label,
            'bin' => $pick('bin', '/^[1-5]\d{6}$/'),
            'bbl' => $pick('bbl', '/^[1-5]\d{9}$/'),
            'cd' => $pick('cd', '/^[1-5]\d{2}$/'),
            'cc' => ltrim((string) $pick('cc', '/^\d{1,2}$/'), '0') ?: null,
            'sd' => ltrim((string) $pick('sd', '/^\d{1,2}$/'), '0') ?: null];
        // Placeholders Geoclient answers for a lot with no building (BIN x000000).
        if ($out['bin'] !== null && preg_match('/^[1-5]000000$/', $out['bin']))
            $out['bin'] = null;
        return $out['bin'] || $out['bbl'] || $out['cd'] || $out['cc'] ? $out : null;
    }

    /**
     * The districts from Databook's building profile (its PLUTO copy), which win over any the
     * browser sent; the lot too when the browser had none. The profile unreadable, the place keeps
     * what it has (a building and lot with no district links, never an error).
     */
    public static function withDistricts(array $place): array
    {
        if (!$place['bin'])
            return $place;
        try {
            $b = \App\Custom\DatabookAPI::reqOCE('/get/building/' . $place['bin'], 10);
        } catch (Throwable $e) {
            return $place;
        }
        if (!is_array($b) || empty($b['found']))
            return $place;
        $got = [];
        foreach ((array) ($b['boundaries'] ?? []) as $bd)
            if (in_array($bd['type'] ?? null, ['cd', 'cc', 'sd'], true))
                $got[$bd['type']] = (string) ($bd['id'] ?? '');
        $clean = self::clean(['label' => $place['label'], 'bin' => $place['bin'],
            'bbl' => $place['bbl'] ?: (string) ($b['bbl'] ?? '')] + $got);
        if (!$clean)
            return $place;
        foreach (['bbl', 'cd', 'cc', 'sd'] as $k)
            $place[$k] = $clean[$k] ?? $place[$k];
        // The building's point, for a `near` follow from the place (Following plan §6b).
        if (is_numeric($b['lat'] ?? null) && is_numeric($b['lng'] ?? null)
                && abs((float) $b['lat'] - 40.7) < 0.3 && abs((float) $b['lng'] + 73.95) < 0.4)
            [$place['lat'], $place['lng']] = [round((float) $b['lat'], 6), round((float) $b['lng'], 6)];
        return $place;
    }

    /** Save the address as Home: Home's address changes, or Home is added when there is none. */
    public static function save(int $personId, array $place): void
    {
        $home = Places::home($personId);
        if ($home)
            Places::update($personId, $home['id'], $place);
        else
            Places::add($personId, $place, 'Home');
    }

    /** Remove Home (the oldest other place becomes Home). */
    public static function forget(int $personId): void
    {
        if ($home = Places::home($personId))
            Places::remove($personId, $home['id']);
    }

    /** The links the card shows, each [label, url, what]. */
    public static function links(array $p): array
    {
        $out = [];
        if ($p['bin'])
            $out[] = ['Your building', url('/building/' . $p['bin']), 'violations, complaints, permits and sales on record'];
        if ($p['bbl'])
            $out[] = ['Who owns the lot', url('/owner/' . $p['bbl']), 'the owner on record and their other buildings'];
        foreach ([['cd', 'Community District', 'community-district'], ['cc', 'City Council District', 'city-council-district'],
                  ['sd', 'School District', 'community-school-district']] as [$k, $name, $slug])
            if ($p[$k])
                $out[] = [$k === 'cd' ? \App\Custom\DistrictName::name('cd', $p[$k]) : $name . ' ' . $p[$k], route('district', ['type' => $k, 'id' => $p[$k], 'dslug' => $slug . '-' . $p[$k]]),
                    $k === 'sd' ? 'its schools and their results' : 'its capital projects, discretionary funding and services'];
        return $out;
    }
}
