<?php

namespace App\Custom;

use Illuminate\Http\Request;

/**
 * What the Feed's map draws (docs/WORKSPACE-PLAN.md §2; js/db-feed-map.js): the small sticky map beside the Feed on /my
 * and "Your feed on the map" (/my/map, behind its Expand). Moved here from MyFollowing::mapOf when the Feed took in
 * /my/updates (owner, 2026-12-03: "integrate the design and functionality of Updates into Feed").
 */
class FeedMap
{
    /** The most updates the map page reads (its list and its pins), newest first: the api's page cap. */
    public const MAP_MAX = 200;

    /**
     * Null when there is nothing to draw ("only what a person has shows", WORKSPACE-PLAN §2): pins for the given
     * updates that have a point (each {n, id, follow, lat, lng}; n is the update's place in the list, its `n` when the
     * Feed numbered it), the person's Home and, when they follow what happens near it, its circle in miles. Home's
     * address stays in the page; only its point is drawn, and never while an admin views as someone. `always` keeps
     * the map page's map with nothing on it.
     */
    public static function of(Request $request, array $items, bool $always = false): ?array
    {
        $pins = [];
        foreach (array_values($items) as $i => $u)
            if (is_array($u['point'] ?? null) && is_numeric($u['point']['lat'] ?? null) && is_numeric($u['point']['lng'] ?? null))
                $pins[] = ['n' => (int) ($u['n'] ?? $i + 1), 'id' => (int) ($u['id'] ?? 0), 'follow' => (int) ($u['follow_id'] ?? 0),
                    'lat' => (float) $u['point']['lat'], 'lng' => (float) $u['point']['lng']];
        $home = null;
        $me = $request->attributes->get('me');
        if ($me && !\App\Identity\ViewAs::active($request)) {
            $h = \App\Identity\Places::home((int) $me['id']);
            if ($h && $h['lat'] !== null && $h['lng'] !== null) {
                $home = ['lat' => (float) $h['lat'], 'lng' => (float) $h['lng'], 'name' => $h['name'], 'radius' => null];
                $near = (\App\Http\Controllers\MyPlaces::followed() ?? [])['near|' . $h['id']] ?? null;
                $r = (string) ($near['params']['radius'] ?? '');
                if ($near && in_array($r, ['0.25', '0.5', '1'], true))
                    $home['radius'] = (float) $r;
            }
        }
        if (!$pins && !$home && !$always)
            return null;
        return ['pins' => $pins, 'home' => $home, 'total' => count($items)];
    }
}
