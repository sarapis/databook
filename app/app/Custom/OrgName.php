<?php

namespace App\Custom;

/**
 * The name an organization is SHOWN by: the app's one owner (the api's is modules/orgname.py,
 * the same rule; api/tests/test_org_shown_name.py holds both to it and refuses an inline copy).
 *
 * `display_name` is the editable name a reader sees (NYC's official name from the OTI registry;
 * "Manhattan Community Board 8" for the City's published "Manhattan Community Board # 8", owner
 * 2026-12-04). ⚠ Display ONLY: `name` stays the join key (contracts.agency, /oce/agency/summary?name=)
 * and the source of every /o/{id}-{slug} URL, so slugs, canonical links, procurement lookups and
 * cache keys keep using $org['name'].
 */
class OrgName
{
    /** The shown name of an org row: the api's `shown_name` when it sent one, else display_name, else name. */
    public static function shown($org): string
    {
        if (!is_array($org))
            return '';
        $served = trim((string) ($org['shown_name'] ?? ''));
        if ($served !== '')
            return $served;
        $display = trim((string) ($org['display_name'] ?? ''));
        return $display !== '' ? $display : trim((string) ($org['name'] ?? ''));
    }

    /**
     * The register's `name` when it says something the shown name does not, else null. A name that
     * differs only by the City's "#" ("Manhattan Community Board # 8") is not printed again.
     */
    public static function filedAs($org): ?string
    {
        if (!is_array($org))
            return null;
        $name = trim((string) ($org['name'] ?? ''));
        $fold = fn ($s) => strtolower(preg_replace('~\s+~', ' ', trim(str_replace('#', ' ', (string) $s))));
        return ($name !== '' && $fold($name) !== $fold(self::shown($org))) ? $name : null;
    }
}
