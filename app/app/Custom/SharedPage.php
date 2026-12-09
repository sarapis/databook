<?php

namespace App\Custom;

use Illuminate\Support\Str;
use Symfony\Component\HttpFoundation\Response;

/**
 * A page a person made, shown outside their workspace (design study 2026-11-21, phase C): the
 * owner's Preview of an artifact (C1), its shared page /artifact/{token} (C2) and a preview
 * link /preview/{token} (C3). Every one of them goes out through self::headers(), so they
 * share ONE strict policy:
 *
 * - Content-Security-Policy: scripts only from this site (no inline script: the layout,
 *   layouts/shared.blade.php, has none, and a table travels as a JSON data block that no
 *   browser runs); styles and fonts from this site and the two CDNs the layout names; no
 *   plugin, no <base>, forms post only here, framed only by this site.
 * - private, no-store, no-transform (nothing at the edge or in a browser cache, and nothing
 *   injected by the edge), noindex (never in a search
 *   engine; not in robots.txt, which would hide the noindex from a crawler) and no-referrer
 *   (the address may be a key: sub/head.blade.php's key pages).
 *
 * A document's text is the model's or its author's: self::markdown escapes its HTML and drops
 * unsafe links, so a <script> or a javascript: link in it renders as inert text.
 * Tests\Feature\SharedPageTest.
 */
class SharedPage
{
    public const CSP = "default-src 'self'; script-src 'self'; "
        . "style-src 'self' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
        . "font-src 'self' https://cdn.jsdelivr.net https://fonts.gstatic.com; img-src 'self' data:; "
        . "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'";

    public static function headers(Response $response): Response
    {
        $h = $response->headers;
        $h->set('Content-Security-Policy', self::CSP);
        // no-transform: Cloudflare injects its Web Analytics beacon and bot-detection script into
        // HTML at the edge; the CSP blocks both, and the beacon would send this page's address (a
        // key) to Cloudflare. Seen live 2026-11-23; no-transform asks the edge to leave the page as sent.
        $h->set('Cache-Control', 'private, no-store, no-transform');
        $h->set('X-Robots-Tag', 'noindex, nofollow');
        $h->set('Referrer-Policy', 'no-referrer');
        $h->set('X-Content-Type-Options', 'nosniff');
        return $response;
    }

    /** A page through the headers above. */
    public static function respond($view, int $status = 200): Response
    {
        return self::headers(response($view, $status));
    }

    /**
     * Markdown with its HTML escaped and unsafe links refused; a link off databook.nyc is
     * marked and carries rel="nofollow noopener noreferrer" (a person's own words on a
     * Databook-branded page, review 2026-11-23 L4). [^n] marks become links to the sources
     * (all of them when $sources is null: the owner's own page).
     */
    public static function markdown(string $md, ?array $sources): string
    {
        $html = Str::markdown($md, ['html_input' => 'escape', 'allow_unsafe_links' => false,
            'external_link' => ['internal_hosts' => ['databook.nyc', 'www.databook.nyc'], 'open_in_new_window' => false,
                'html_class' => 'db-ext-link', 'nofollow' => 'external', 'noopener' => 'external', 'noreferrer' => 'external']],
            [new \League\CommonMark\Extension\ExternalLink\ExternalLinkExtension()]);
        $have = $sources === null ? null : array_flip(array_map(fn ($s) => (int) $s['n'], $sources));
        return self::citeMarks(self::noImages($html), $have);
    }

    /**
     * A body's source marks as plain numbers, for the embed, which lists no sources (re-review
     * 2026-11-23 U6: a mark opened a second copy of the embed in a new tab).
     */
    public static function plainCites(string $html): string
    {
        return preg_replace('#<a href="\#src-\d+" class="db-art-cite">(\d+)</a>#', '$1', $html);
    }

    /**
     * A Markdown image becomes its alt text (review 2026-11-22 S8): a typed `![](https://…)` would
     * load from any host on a project site's page, which has no CSP, and see every reader's
     * address. The only <img> here is CommonMark's own (html_input escapes typed HTML).
     */
    public static function noImages(string $html): string
    {
        return preg_replace_callback('#<img\b[^>]*>#i', function ($m) {
            // Its alt text, without a [^n] mark (a mark belongs to text, not to a picture's words).
            $alt = preg_match('#\balt="([^"]*)"#', $m[0], $a) ? trim(preg_replace('/\[\^\d+\]/', '', $a[1])) : '';
            return $alt !== '' ? '<span class="db-art-img-alt">[' . $alt . ']</span>' : '';
        }, $html);
    }

    /**
     * [^n] marks in TEXT become source links; a mark inside a tag (a link's title, an image's
     * alt) or inside code is left alone, so the markup stays whole (review 2026-11-23 L3).
     * $have: the source numbers that exist (others are dropped), or null for any.
     */
    public static function citeMarks(string $html, ?array $have): string
    {
        $out = '';
        $code = 0;
        foreach (preg_split('/(<[^>]*>)/', $html, -1, PREG_SPLIT_DELIM_CAPTURE) as $part) {
            if ($part !== '' && $part[0] === '<') {
                if (preg_match('#^<(code|pre)\b#i', $part))
                    $code++;
                elseif (preg_match('#^</(code|pre)>#i', $part))
                    $code = max(0, $code - 1);
                $out .= $part;
                continue;
            }
            $out .= $code ? $part : preg_replace_callback('/\[\^(\d{1,4})\]/', fn ($m) => $have === null || isset($have[(int) $m[1]])
                ? '<sup><a href="#src-' . (int) $m[1] . '" class="db-art-cite">' . (int) $m[1] . '</a></sup>' : '', $part);
        }
        return $out;
    }

    /**
     * The api's page data (routers/artifact_share.py public_page) as the view needs it, or
     * null when it is not the shape that function returns. Only the keys named here reach
     * the view.
     */
    public static function fromApi($p): ?array
    {
        if (!is_array($p) || !in_array($p['kind'] ?? null, ['table', 'doc'], true) || !is_string($p['title'] ?? null))
            return null;
        $part = fn ($t) => is_array($t) && is_array($t['table'] ?? null) ? [
            'table' => $t['table'],
            'caption' => is_string($t['caption'] ?? null) ? $t['caption'] : null,
            'filtered' => ($t['filtered'] ?? false) === true,
            'words_edited' => ($t['words_edited'] ?? false) === true,
            'rows_saved' => (int) ($t['rows_saved'] ?? 0),
            'rows_matching' => (int) ($t['rows_matching'] ?? 0),
            'as_of' => self::date($t['as_of'] ?? null),
        ] : null;
        $out = [
            'kind' => $p['kind'],
            'title' => $p['title'],
            'byline' => is_string($p['byline'] ?? null) ? $p['byline'] : 'A Databook reader',
            'version' => (int) ($p['version'] ?? 0),
            'date' => self::date($p['version_date'] ?? null),
        ];
        if ($p['kind'] === 'table') {
            $t = $part($p);
            return $t ? $out + ['part' => $t] : null;
        }
        if (!is_string($p['body_md'] ?? null))
            return null;
        $sources = self::sources($p['sources'] ?? null);
        return $out + [
            'body' => self::markdown($p['body_md'], $sources),
            'tables' => array_values(array_filter(array_map($part, is_array($p['tables'] ?? null) ? $p['tables'] : []))),
            'sources' => $sources,
            'human_edited' => ($p['human_edited'] ?? false) === true,
        ];
    }

    /**
     * THE app's rule for a document's numbered sources (review 2026-11-22 Q3: it was written twice):
     * a number, a title (200 characters, as the api's _sources cuts it) and a link only when it is
     * https with no space. The owner's page (AskArtifacts::sources) uses it too.
     */
    public static function sources($raw): array
    {
        $out = [];
        foreach (is_array($raw) ? $raw : [] as $s) {
            if (!is_array($s) || !is_int($s['n'] ?? null))
                continue;
            $link = is_string($s['link'] ?? null) && str_starts_with($s['link'], 'https://') && !preg_match('/\s/', $s['link'])
                ? $s['link'] : null;
            $out[] = ['n' => $s['n'], 'title' => mb_substr((string) ($s['title'] ?? 'Source ' . $s['n']), 0, 200), 'link' => $link];
        }
        return $out;
    }

    /** "November 21, 2026" in New York, or null. */
    public static function date($iso): ?string
    {
        if (!is_string($iso) || $iso === '')
            return null;
        try {
            return DateText::date(\Illuminate\Support\Carbon::parse($iso));
        } catch (\Exception $e) {
            return null;
        }
    }
}
