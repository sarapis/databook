<?php

namespace App\Http\Controllers;


/**
 * ⚠ The page moved to /my/places (MyPlaces, WORKSPACE-PLAN §3, 2026-12-03); /my/place 301s there. This
 * class keeps `districtUrl`, which the district links on many pages use.
 *
 * Was: /my/place, Where I live (owner, 2026-11-09): everything about the address a person saved on /my,
 * from a resident's point of view, in the owner's order: My home, Who represents me, What's
 * happening near me, My services. Private (workspace:person, no-store), like /my: the address is
 * read from the person's own record (App\Identity\YourPlace, accounts DB) and only its building's
 * BIN, which is public, goes to the api.
 *
 * A PURE CLIENT of the api's GET /get/place/{bin} (routers/place.py, modules/yourplace.py): every
 * figure, match and link is decided there; this only lays it out. Each section says when its source
 * could not be read; the api down, the page still shows the address and its district links.
 */
class MyPlace extends Controller
{
    /** A district page (its default tab, or `$section`), as the district pages link themselves. */
    public static function districtUrl(string $type, ?string $id, ?string $section = null): ?string
    {
        if (!$id)
            return null;
        $slugs = ['cd' => 'community-district', 'cc' => 'city-council-district', 'sd' => 'community-school-district'];
        if (!isset($slugs[$type]))                  // a service district (bb, pp, zipcode): its own page's address
            return $section ? null : \App\Custom\DistrictName::href($type, $id);
        $p = ['type' => $type, 'id' => $id, 'dslug' => $slugs[$type] . '-' . $id];
        return $section ? route('districtsPreset', $p + ['section' => $section]) : route('district', $p);
    }
}
