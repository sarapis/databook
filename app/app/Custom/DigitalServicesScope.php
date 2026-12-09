<?php

namespace App\Custom;

use Illuminate\Support\Facades\Cache;

/**
 * Which org profiles carry a Digital tab (/oce/digital-reform/agency-orgs):
 * the orgs behind the agency strings in the section's contract scope, whose tab
 * carries the section's bands, PLUS every other org with a web-estate host,
 * whose tab is the Web estate band alone (owner, 2026-10-01).
 *
 * ⚠ FAILS SOFT. The org header calls this on every profile page; an api outage
 * must remove the tab, not the page. A failed fetch is cached briefly so a
 * down api is not asked again on every request.
 */
class DigitalServicesScope
{
    private const KEY = 'ds_agency_orgs_v2';   // v2: + estate_org_ids

    public static function scope(): array
    {
        $cached = Cache::get(self::KEY);
        if (is_array($cached)) {
            return $cached;
        }
        $d = DatabookAPI::reqOCE('/oce/digital-reform/agency-orgs', 20);
        $ok = is_array($d) && isset($d['org_ids']) && is_array($d['org_ids']);
        $scope = $ok
            ? ['org_ids' => array_map('intval', $d['org_ids']),
               'estate_org_ids' => array_map('intval', $d['estate_org_ids'] ?? []),
               'spellings' => $d['spellings'] ?? []]
            : ['org_ids' => [], 'estate_org_ids' => [], 'spellings' => []];
        Cache::put(self::KEY, $scope, $ok ? 3600 : 60);
        return $scope;
    }

    /** The org has a Digital tab (either scope). */
    public static function has($orgId): bool
    {
        $s = self::scope();
        return in_array((int) $orgId, $s['org_ids'], true)
            || in_array((int) $orgId, $s['estate_org_ids'] ?? [], true);
    }

    /** The org is in the CONTRACT scope: its tab carries the section's bands. */
    public static function hasContracts($orgId): bool
    {
        return in_array((int) $orgId, self::scope()['org_ids'], true);
    }

    /**
     * ⚠⚠ THE ONE OWNER OF WHERE AN AGENCY NAME LINKS IN THE DIGITAL SERVICES
     * SECTION: an org with a Digital tab links to it; anything else
     * keeps the link the page already had (`$fallback`), or none.
     */
    public static function tabUrl($orgId, $name = ''): string
    {
        return route('orgSection', ['id' => (int) $orgId,
            'orgslug' => \Illuminate\Support\Str::slug((string) $name, '-') ?: 'org',
            'section' => 'digital']);
    }

    /** One web-estate host's page, under the org it is attributed to. */
    public static function hostUrl($orgId, $name, $host): string
    {
        return route('orgDigitalHost', ['id' => (int) $orgId,
            'orgslug' => \Illuminate\Support\Str::slug((string) $name, '-') ?: 'org',
            'host' => strtolower((string) $host)]);
    }

    /**
     * A web-estate host's page from a row carrying host, org_id and org_name: under its
     * org when it has one, else its page on the Digital Services site. Every host has one.
     */
    public static function estateHref(array $h): string
    {
        if (!empty($h['org_id']) && !empty($h['org_name'])) {
            return self::hostUrl($h['org_id'], $h['org_name'], $h['host']);
        }
        return route('research.digital-reform.web-estate.host', ['host' => strtolower((string) $h['host'])]);
    }

    /** For a link that has the org id: the tab if in scope, else the org profile. */
    public static function orgHref($orgId, $name = ''): ?string
    {
        if (!$orgId) {
            return null;
        }
        return self::has($orgId)
            ? self::tabUrl($orgId, $name)
            : route('orgProfile', ['id' => (int) $orgId,
                'orgslug' => \Illuminate\Support\Str::slug((string) $name, '-') ?: 'org']);
    }

    /**
     * For a link that has only the PUBLISHED agency string (a table cell): the
     * tab of the org that string resolves to, else `$fallback`. Exact strings
     * only, the same ones the section's agency filter offers — never a pattern.
     *
     * ⚠ Pass `$orgId` when the row carries one (a row grouped by agency identity,
     * agencyalias): a merged row is labelled with the org's registered name, which
     * is none of the published spellings, so only the id can link it.
     */
    public static function agencyHref($agency, ?string $fallback = null, $orgId = null): ?string
    {
        if (!empty($orgId)) {
            return self::orgHref($orgId, (string) $agency);
        }
        $agency = trim((string) $agency);
        if ($agency === '') {
            return $fallback;
        }
        foreach (self::scope()['spellings'] as $orgId => $names) {
            if (in_array($agency, $names, true)) {
                return self::tabUrl($orgId, $agency);
            }
        }
        return $fallback;
    }

    /** The published agency strings this org appears under in the section. */
    public static function spellings($orgId): array
    {
        return self::scope()['spellings'][(string) (int) $orgId] ?? [];
    }
}
