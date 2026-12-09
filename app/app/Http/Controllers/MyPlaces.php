<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Identity\Places;
use App\Identity\YourPlace;
use Illuminate\Http\Request;

/**
 * /my/places, Places (docs/WORKSPACE-PLAN.md §3, owner 2026-12-01; replaces Where I Live at /my/place):
 * several saved addresses, one of them Home. Each place is the profile of that place, as Where I Live
 * was (the api's GET /get/place/{bin}, laid out by the same view), with a left sidebar of the places
 * and the page's sections, and a band of the follows Databook recommends for it (Following plan §10b):
 * its council and community districts' capital projects, its building when residential, what happens
 * within half a mile, all ticked; its school district unticked. Nothing is followed until the click.
 *
 * Private (workspace:person, no-store): only the person's own record (App\Identity\Places) is read,
 * and only a building's BIN, which is public, goes to the api for the profile. A `near` follow carries
 * the place's point in its own private params (the api blanks them when it stops); it is stopped when
 * its place is removed or moved to another address.
 */
class MyPlaces extends Controller
{
    public const TIMEOUT = 20;

    public function index(Request $request)
    {
        return $this->page($request, null);
    }

    public function show(Request $request, int $place)
    {
        return $this->page($request, $place);
    }

    private function page(Request $request, ?int $id)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        // Private to the person: a view never opens it (review 2026-11-14 M2; App\Identity\ViewAs).
        $hidden = \App\Identity\ViewAs::active($request);
        $places = $hidden ? [] : Places::all((int) $me['id']);
        $place = null;
        if ($id !== null) {
            foreach ($places as $p)
                if ($p['id'] === $id)
                    $place = $p;
            abort_unless($place || $hidden, 404);
        } else {
            $place = $places[0] ?? null;
        }
        $data = null;
        if ($place && !empty($place['bin'])) {
            $r = DatabookAPI::reqOCE('/get/place/' . rawurlencode((string) $place['bin']), self::TIMEOUT);
            $data = is_array($r) && !empty($r['available']) ? $r : null;
        }
        $recs = $place ? self::recommended($place, $data) : [];
        $followed = $place ? self::followed() : null;
        foreach ($recs as &$r)
            $r['following'] = $followed !== null && isset($followed[$r['kind'] . '|' . $r['target']]);
        unset($r);
        $adding = $request->boolean('add') || ($place === null && !$hidden);
        return response()->view('my.place', [
            'pagetitle' => ($adding ? 'Add a place · ' : ($place ? $place['name'] . ' · ' : '')) . 'Places',
            'places' => $places,
            'place' => $place,
            'placeHidden' => $hidden,
            'placeLinks' => $place ? YourPlace::links($place) : [],
            'p' => $data,
            'recs' => $recs,
            'followsRead' => $followed !== null,
            'adding' => $adding,
        ])->header('Cache-Control', 'no-store, private');
    }

    /** POST /my/places: add a place (the address the browser looked up, and a name). */
    public function store(Request $request)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        $clean = YourPlace::clean($request->only(['label', 'bin', 'bbl', 'cd', 'cc', 'sd']));
        if (!$clean)
            return redirect()->to(route('my.places', ['add' => 1]))->with('place_address_error', 'We could not find that address in New York City. Start typing it and pick it from the list.');
        $id = Places::add((int) $me['id'], YourPlace::withDistricts($clean), Places::name($request->textInput('name', '')));
        if (!$id)
            return redirect()->to(route('my.places'))->with('my_error', 'You have ' . Places::MAX . ' places already; remove one first.');
        return redirect()->to(route('my.places.show', ['place' => $id]))->with('my_ok', 'Your place is saved. Only you see it.');
    }

    /** POST /my/places/{place}: rename, a new address, make it Home, or remove. */
    public function update(Request $request, int $place)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        $pid = (int) $me['id'];
        $p = Places::get($pid, $place);
        abort_unless($p, 404);
        $back = redirect()->to(route('my.places.show', ['place' => $place]));
        switch ($request->textInput('action', '')) {
            case 'rename':
                $name = Places::name($request->textInput('name', ''));
                if (!$name)
                    return $back->with('my_error', 'Give the place a name, such as Home or Work.');
                Places::update($pid, $place, ['name' => $name]);
                return $back->with('my_ok', 'Renamed.');
            case 'address':
                $clean = YourPlace::clean($request->only(['label', 'bin', 'bbl', 'cd', 'cc', 'sd']));
                if (!$clean)
                    return $back->with('place_address_error', 'We could not find that address in New York City. Start typing it and pick it from the list.')->with('place_manage_open', 'address');
                Places::update($pid, $place, YourPlace::withDistricts($clean));
                $stopped = self::stopNear($place);
                return $back->with('my_ok', 'The address is changed.' . ($stopped ? ' Your follow of what happens near the old address has stopped; follow the new one below.' : ''));
            case 'home':
                Places::makeHome($pid, $place);
                return $back->with('my_ok', $p['name'] . ' is now your home: it is the address "Who represents me" uses.');
            case 'remove':
                Places::remove($pid, $place);
                $stopped = self::stopNear($place);
                return redirect()->to(route('my.places'))->with('my_ok', $p['name'] . ' is removed.'
                    . ($stopped ? ' Your follow of what happens near it has stopped.' : ''));
        }
        return $back;
    }

    /** POST /my/places/{place}/follow: follow the ticked recommendations, in the daily email. */
    public function follow(Request $request, int $place)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        $p = Places::get((int) $me['id'], $place);
        abort_unless($p, 404);
        $back = redirect()->to(route('my.places.show', ['place' => $place]) . '#follow-here');
        $data = null;
        if (!empty($p['bin'])) {
            $r = DatabookAPI::reqOCE('/get/place/' . rawurlencode((string) $p['bin']), self::TIMEOUT);
            $data = is_array($r) && !empty($r['available']) ? $r : null;
        }
        $want = array_flip(array_map('strval', (array) $request->input('follow', [])));
        $made = $failed = [];
        foreach (self::recommended($p, $data) as $r) {
            if (!isset($want[$r['key']]))
                continue;
            [$status, $body] = DatabookAPI::adminReq('/follows/mine', 'post', ['kind' => $r['kind'], 'target' => $r['target'],
                'params' => (object) $r['params'], 'options' => (object) [], 'delivery' => 'digest'], 15);
            if ($status === 200 && ($body['ok'] ?? false) === true)
                $made[] = $r['label'];
            else
                $failed[] = $r['label'];
        }
        if (!$made && !$failed)
            return $back->with('my_error', 'Tick at least one to follow.');
        $msg = $made ? 'You follow ' . count($made) . ' ' . (count($made) === 1 ? 'thing' : 'things') . ' here, in your daily email. Change how you hear, or stop, under Following.' : '';
        if ($failed)
            return $back->with('my_error', trim($msg . ' These could not be followed just now: ' . implode('; ', $failed) . '.'));
        return $back->with('my_ok', $msg);
    }

    /**
     * What Databook recommends following for a place (WORKSPACE-PLAN §3; Following plan §12 second
     * round item 7): each [key, kind, target, params, label, what, ticked, section]. The building only
     * when the profile says it has homes; the school district offered unticked; `near` only with a point.
     */
    public static function recommended(array $place, ?array $data): array
    {
        $out = [];
        $dist = $data['districts'] ?? [];
        $cc = $dist['cc'] ?? $place['cc'];
        $cd = $dist['cd'] ?? $place['cd'];
        $sd = $dist['sd'] ?? $place['sd'];
        $mine = $place['is_home'];
        $units = $data['home']['units'] ?? null;
        if (!empty($place['bbl']) && is_numeric($units) && (int) $units > 0)
            $out[] = ['key' => 'building', 'kind' => 'place_building', 'target' => (string) $place['bbl'],
                'params' => $place['bin'] ? ['bin' => (string) $place['bin']] : [],
                'label' => ($mine ? 'Your building' : 'This building') . ', ' . $place['label'],
                'what' => 'new HPD violations (class C), vacate orders, housing court cases and DOB permits', 'ticked' => true, 'section' => 'home'];
        if ($cc)
            $out[] = ['key' => 'cc', 'kind' => 'place_district', 'target' => 'cc:' . (int) $cc, 'params' => [],
                'label' => 'Council District ' . (int) $cc, 'what' => 'its capital projects: new, a new phase, later, a budget change', 'ticked' => true, 'section' => 'represent'];
        if ($cd && preg_match('/^[1-5]\d\d$/', (string) $cd))
            $out[] = ['key' => 'cd', 'kind' => 'place_district', 'target' => 'cd:' . $cd, 'params' => [],
                'label' => \App\Custom\DistrictName::name('cd', $cd),
                'what' => 'its capital projects: new, a new phase, later, a budget change', 'ticked' => true, 'section' => 'represent'];
        if ($place['lat'] !== null && $place['lng'] !== null)
            $out[] = ['key' => 'near', 'kind' => 'near', 'target' => (string) $place['id'],
                'params' => ['lat' => $place['lat'], 'lng' => $place['lng'], 'radius' => '0.5', 'name' => $place['name']],
                'label' => 'Within ½ mile of ' . $place['name'], 'what' => 'capital projects, new buildings and demolitions nearby', 'ticked' => true, 'section' => 'nearby'];
        if ($sd)
            $out[] = ['key' => 'sd', 'kind' => 'place_district', 'target' => 'sd:' . (int) $sd, 'params' => [],
                'label' => 'School District ' . (int) $sd, 'what' => 'its school construction and capital projects', 'ticked' => false, 'section' => 'services'];
        return $out;
    }

    /** {kind|target: follow} for what the person follows now, or null when it could not be read. */
    public static function followed(): ?array
    {
        [$status, $body] = DatabookAPI::adminReq('/follows/mine', 'get', null, 10);
        if ($status !== 200 || !is_array($body['follows'] ?? null))
            return null;
        $out = [];
        foreach ($body['follows'] as $f)
            if (is_array($f) && isset($f['kind'], $f['target']))
                $out[$f['kind'] . '|' . $f['target']] = $f;
        return $out;
    }

    /** Stop this place's `near` follow (its point is the old address's). Whether one was stopped. */
    public static function stopNear(int $placeId): bool
    {
        $f = (self::followed() ?? [])['near|' . $placeId] ?? null;
        if (!$f || !isset($f['id']))
            return false;
        [$status] = DatabookAPI::adminReq('/follows/mine/' . (int) $f['id'], 'post', ['stop' => true], 10);
        return $status === 200;
    }

    /** A district page (its default tab, or `$section`), as the district pages link themselves. */
    public static function districtUrl(string $type, ?string $id, ?string $section = null): ?string
    {
        return MyPlace::districtUrl($type, $id, $section);
    }
}
