<?php

namespace App\Identity;

use Illuminate\Support\Facades\DB;
use Throwable;

/**
 * Places (docs/WORKSPACE-PLAN.md §3, owner 2026-12-01): a person's saved addresses, each with a name,
 * ONE of them Home. Home is the address "Who represents me" uses; another place reads "Who represents
 * this place" and offers "Make this my home". Accounts table `person_places` (migration
 * 2026_12_03_000000). Private: only the person's own /my/places reads it, never the api.
 *
 * An address is checked by YourPlace::clean and its districts and point read by
 * YourPlace::withDistricts, the one path for every saved address. The first place is Home; removing
 * Home makes the oldest remaining place Home.
 */
class Places
{
    public const MAX = 10;
    private const COLS = ['label', 'bin', 'bbl', 'cd', 'cc', 'sd', 'lat', 'lng'];

    /** Every place, Home first, then oldest first; [] when the table is not there yet. */
    public static function all(int $personId): array
    {
        try {
            return DB::connection('accounts')->table('person_places')->where('person_id', $personId)
                ->orderByDesc('is_home')->orderBy('id')->get()->map(fn ($r) => self::row($r))->all();
        } catch (Throwable $e) {
            return [];
        }
    }

    public static function get(int $personId, int $id): ?array
    {
        foreach (self::all($personId) as $p)
            if ($p['id'] === $id)
                return $p;
        return null;
    }

    public static function home(int $personId): ?array
    {
        $all = self::all($personId);
        return $all && $all[0]['is_home'] ? $all[0] : null;
    }

    /** A place's name as kept: 1 to 40 characters, one line; null when empty. */
    public static function name($v): ?string
    {
        $n = trim(preg_replace('/\s+/', ' ', (string) $v));
        return $n === '' ? null : mb_substr($n, 0, 40);
    }

    /** Add a place (an address already cleaned and with its districts); the first is Home. Its id, or null at MAX. */
    public static function add(int $personId, array $place, ?string $name = null): ?int
    {
        $db = DB::connection('accounts');
        return $db->transaction(function () use ($db, $personId, $place, $name) {
            // ⚠ lock the rows, then count them: Postgres refuses FOR UPDATE with an aggregate (count()), sqlite ignores it
            $n = $db->table('person_places')->where('person_id', $personId)->lockForUpdate()->pluck('id')->count();
            if ($n >= self::MAX)
                return null;
            return (int) $db->table('person_places')->insertGetId(array_intersect_key($place, array_flip(self::COLS)) + [
                'person_id' => $personId, 'name' => $name ?: ($n === 0 ? 'Home' : 'Place ' . ($n + 1)),
                'is_home' => $n === 0, 'created_at' => now(), 'updated_at' => now()]);
        });
    }

    /** Change a place's address (and the districts and point that come with it) or its name. */
    public static function update(int $personId, int $id, array $changes): bool
    {
        $set = array_intersect_key($changes, array_flip([...self::COLS, 'name']));
        if (!$set)
            return false;
        foreach (self::COLS as $c)
            if (array_key_exists('label', $set) && !array_key_exists($c, $set))
                $set[$c] = null;                         // a new address: nothing of the old one stays
        return DB::connection('accounts')->table('person_places')->where('person_id', $personId)->where('id', $id)
            ->update($set + ['updated_at' => now()]) > 0;
    }

    public static function makeHome(int $personId, int $id): bool
    {
        $db = DB::connection('accounts');
        return $db->transaction(function () use ($db, $personId, $id) {
            if ($db->table('person_places')->where('person_id', $personId)->where('id', $id)->lockForUpdate()->first() === null)
                return false;
            $db->table('person_places')->where('person_id', $personId)->where('is_home', true)->update(['is_home' => false]);
            $db->table('person_places')->where('person_id', $personId)->where('id', $id)->update(['is_home' => true, 'updated_at' => now()]);
            return true;
        });
    }

    /** Remove a place; Home removed, the oldest remaining place becomes Home. */
    public static function remove(int $personId, int $id): bool
    {
        $db = DB::connection('accounts');
        return $db->transaction(function () use ($db, $personId, $id) {
            $row = $db->table('person_places')->where('person_id', $personId)->where('id', $id)->lockForUpdate()->first();
            if (!$row)
                return false;
            $db->table('person_places')->where('id', $id)->delete();
            if ($row->is_home) {
                $next = $db->table('person_places')->where('person_id', $personId)->orderBy('id')->value('id');
                if ($next)
                    $db->table('person_places')->where('id', $next)->update(['is_home' => true]);
            }
            return true;
        });
    }

    // ── Recasing the address labels saved before #1622 (2026-12-04, once; `php artisan places:recase-labels`).
    // A place's `label` is the address the search picked: house number, the street in the address search's
    // old title case ("1185 Avenue Of The Americas", "433 Mcguinness Boulevard"), a comma and the borough. It is
    // derived, never typed; the place's `name` ("Home", "Parents") is what the person typed, and is never read
    // or written here. Only a label of that exact shape, on a place with a BIN or BBL, is recased.

    public const BOROUGHS = ['Manhattan', 'Bronx', 'Brooklyn', 'Queens', 'Staten Island'];

    /** A saved address label in DisplayCase's casing, or null: not an address the search wrote, or already right. */
    public static function recasedLabel(?string $label): ?string
    {
        $label = (string) $label;
        $boroughs = implode('|', array_map(fn ($b) => preg_quote($b, '/'), self::BOROUGHS));
        if (!preg_match('/^\d[0-9A-Za-z-]* \S.*, (' . $boroughs . ')$/', $label))
            return null;
        $new = \App\Custom\DisplayCase::address(mb_strtoupper($label));
        return $new !== $label ? $new : null;
    }

    /** Every place whose label would change: [[id, before, after], …], oldest first. */
    public static function recaseCandidates(): array
    {
        $out = [];
        DB::connection('accounts')->table('person_places')->where(fn ($q) => $q->whereNotNull('bin')->orWhereNotNull('bbl'))
            ->orderBy('id')->get(['id', 'label'])->each(function ($r) use (&$out) {
                if (($new = self::recasedLabel($r->label)) !== null)
                    $out[] = [(int) $r->id, (string) $r->label, $new];
            });
        return $out;
    }

    /** Write one recased label, only while the row still holds the label read. Whether it changed. */
    public static function recaseLabel(int $id, string $from, string $to): bool
    {
        return DB::connection('accounts')->table('person_places')->where('id', $id)->where('label', $from)
            ->update(['label' => $to]) > 0;
    }

    private static function row($r): array
    {
        $r = (array) $r;
        foreach (['bin', 'bbl', 'cd', 'cc', 'sd'] as $k)
            $r[$k] = $r[$k] !== null && $r[$k] !== '' ? (string) $r[$k] : null;
        return ['id' => (int) $r['id'], 'name' => (string) $r['name'], 'label' => (string) $r['label'],
            'bin' => $r['bin'], 'bbl' => $r['bbl'], 'cd' => $r['cd'], 'cc' => $r['cc'], 'sd' => $r['sd'],
            'lat' => $r['lat'] !== null ? (float) $r['lat'] : null, 'lng' => $r['lng'] !== null ? (float) $r['lng'] : null,
            'is_home' => (bool) $r['is_home']];
    }

    /** An account deleted (App\Identity\AccountDeletion): every place goes, and the one-place table it replaced. */
    public static function forgetAll(int $personId): void
    {
        foreach (['person_places', 'person_place'] as $t)
            if (DB::connection('accounts')->getSchemaBuilder()->hasTable($t))
                DB::connection('accounts')->table($t)->where('person_id', $personId)->delete();
    }
}
