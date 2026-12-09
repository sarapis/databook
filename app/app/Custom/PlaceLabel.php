<?php

namespace App\Custom;

/**
 * How a page NAMES a building or a tax lot — ONE owner, the pages' twin of the maps' DBMapShell.ui.place().
 *
 * Owner, 2026-11-30: addresses are not protected, so a building or lot is named by its MAIN ADDRESS (the
 * building page's title: PLUTO's address for the lot the building stands on, one address, never a range),
 * and its BIN and BBL follow as a small grey line, for DOB and Finance lookups. Without an address, "BIN n"
 * leads, else "Lot BBL", as before. Rendered by <x-db.place>. The address is shown in normal case (DisplayCase).
 */
class PlaceLabel
{
    /** A BIN as its 7 digits, or null: B000000 is a lot without a building. */
    public static function bin($v): ?string
    {
        $v = preg_replace('/\.0+$/', '', trim((string) $v));
        return preg_match('/^[1-5](?!000000)\d{6}$/', $v) ? $v : null;
    }

    /** A BBL as its 10 digits, or null. */
    public static function bbl($v): ?string
    {
        $v = preg_replace('/\.0+$/', '', trim((string) $v));
        return preg_match('/^[1-5]\d{9}$/', $v) ? $v : null;
    }

    /** The lead: the address, else "BIN n", else "Lot BBL", else ''. The address in normal case ("121 CENTRAL PARK
     *  WEST" reads "121 Central Park West"; owner, 2026-12-04), by DisplayCase::address, the rule the maps
     *  (DBMapShell.ui.place) and the api's follow labels share. Display only: never key on the lead. */
    public static function label($address, $bin = null, $bbl = null): string
    {
        $a = trim((string) $address);
        if ($a !== '') {
            return DisplayCase::address($a);
        }
        if ($b = self::bin($bin)) {
            return 'BIN ' . $b;
        }
        return ($l = self::bbl($bbl)) ? 'Lot ' . $l : '';
    }

    /** The second line: "BIN n · BBL m", either part left out when unknown. */
    public static function ids($bin = null, $bbl = null): string
    {
        return implode(' · ', array_filter([
            ($b = self::bin($bin)) ? 'BIN ' . $b : null,
            ($l = self::bbl($bbl)) ? 'BBL ' . $l : null,
        ]));
    }
}
