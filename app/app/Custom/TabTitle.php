<?php

namespace App\Custom;

/**
 * The ONE owner of every page's <title> (SEO review 2026-12-03). Callers pass the PAGE PART only, most
 * specific first ("CAC INDUSTRIES INC · Vendor"); the site's name is added here and nowhere else —
 * Tests\Feature\TitleOwnerTest fails on a controller, route or view that types its own ending.
 *
 * Public pages (sub/head, page()): "<Entity> · <page type> · Databook NYC". Entity first, so a search result
 * cut at ~60 characters loses the brand, never the name; the brand last, written one way.
 * Workspace pages (layouts/workspace, workspace()): "Page · Databook" — signed in, never indexed.
 *
 * One browser-tab format for every Workspace page (design review 2026-12-03, m3): "Page · Databook".
 * Controllers passed four ("Feed - Databook.nyc", "Tasks · Databook", "My feedback | Databook", none);
 * layouts/workspace runs every title through here, so a new page cannot add a fifth. A title that
 * names Databook inside it ("Program names | Databook Ops") is left as it is: the site's name is already in
 * it, as sub/head's rule for the public pages has it. A project's page says its form in full (project()).
 */
final class TabTitle
{
    public const SITE = 'Databook';

    /** The public pages' brand, the one spelling a search result shows. */
    public const BRAND = 'Databook NYC';   // owner 2026-12-04: matches the header lockup and databook.nyc

    public const SEP = ' · ';

    /**
     * The longest public title that still carries the brand. Google shows about 60 characters and
     * names the site on its own line (the WebSite JSON-LD on the Home page), so past this the brand
     * is left off and the page's own words get the room (owner: "do what is best for SEO", 2026-12-04).
     */
    public const MAX_BRANDED = 60;

    /** Any of the site-name endings a controller has used, with its separator. */
    private const ENDING = '/\s*[-|·–—]\s*(?:NYC\s+)?Databook(?:\.nyc|\s+NYC)?\s*$/iu';

    /** Every site ending the public pages have carried (crawl of 2026-12-03), so page() never doubles one. */
    private const PUBLIC_ENDING = '/\s*(?:[-|·–—:]|\bby)\s*(?:WeGov\s*NYC\s+|NYC\s+)?Databook(?:\.nyc|\s+NYC)?(?:\s+Profile)?\s*$/iu';

    /**
     * A public page's <title>: "<page> · Databook NYC" when that fits in MAX_BRANDED characters, else
     * "<page>" alone; the brand alone when the page names nothing.
     * An ending a caller left on (one of the forms the site used: " - NYC Databook", "| WeGovNYC Databook",
     * " by NYC Databook", "- Databook.nyc") is taken off first, so no title ever carries the brand twice.
     */
    public static function page(?string $page): string
    {
        $p = self::pagePart($page);
        if ($p === '') {
            return self::BRAND;
        }
        $branded = $p . self::SEP . self::BRAND;
        return mb_strlen($branded) <= self::MAX_BRANDED ? $branded : $p;
    }

    /** The page part of a title: trimmed, whitespace folded, any old site ending removed. */
    public static function pagePart(?string $page): string
    {
        $p = trim((string) preg_replace('/\s+/u', ' ', (string) $page));
        $p = (string) preg_replace(self::PUBLIC_ENDING, '', $p);
        return (string) preg_replace('/^[\s·|\-–—:]+|[\s·|\-–—:]+$/u', '', $p);
    }

    /** Page parts joined most specific first, the empty ones skipped: parts('Acme', null, 'Vendor') = "Acme · Vendor". */
    public static function parts(?string ...$parts): string
    {
        return implode(self::SEP, array_values(array_filter(array_map(
            fn ($p) => trim((string) preg_replace('/\s+/u', ' ', (string) $p)), $parts), fn ($p) => $p !== '')));
    }

    public static function workspace(?string $title): string
    {
        $t = trim((string) $title);
        if ($t === '')
            return self::SITE;
        if (preg_match(self::ENDING, $t)) {
            $page = trim((string) preg_replace(self::ENDING, '', $t));
            return $page === '' ? self::SITE : $page . ' · ' . self::SITE;
        }
        if (stripos($t, 'databook') !== false)
            return $t;
        return $t . ' · ' . self::SITE;
    }

    /**
     * A project's page (its Your work, Manage site's tabs, Members, Moderation): "Members · Improve Databook AI ·
     * Databook" (re-review 2026-12-04, N12). Said in full, because a project's name may hold "Databook" and
     * workspace() then reads it as already naming the site. workspace() returns this unchanged.
     */
    public static function project(string $page, string $project): string
    {
        return trim($page) . ' · ' . trim($project) . ' · ' . self::SITE;
    }
}
