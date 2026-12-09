<?php

namespace Tests\Feature;

use App\Custom\TabTitle;
use Tests\TestCase;

/**
 * Every page's <title> has ONE owner (SEO review 2026-12-03): App\Custom\TabTitle. Controllers, routes and
 * views pass only the page part ("CAC INDUSTRIES INC · Vendor"); sub/head adds " · Databook NYC" on the
 * public pages and layouts/workspace " · Databook" on the Workspace. Before this, sixteen controllers typed
 * their own ending in six spellings ("- NYC Databook", "| WeGovNYC Databook", "by NYC Databook",
 * "- Databook.nyc", "| Databook", "· Databook NYC"), so the brand read four ways across the site.
 */
class TitleOwnerTest extends TestCase
{
    /** A site ending typed into a title: the brand, or a separator then "Databook" closing a string. */
    private const TYPED_ENDING = '/NYC\s+Databook|WeGov\s*NYC|Databook\.nyc|DataBook|[-|·–—]\s*Databook\s*[\'"]/u';

    /** Every line that names a page's title: a `pagetitle` key or variable, or the Data tab's attribute. */
    private static function titleLines(): array
    {
        $roots = [app_path(), base_path('routes'), resource_path('views')];
        $out = [];
        foreach ($roots as $root) {
            $it = new \RecursiveIteratorIterator(new \RecursiveDirectoryIterator($root, \FilesystemIterator::SKIP_DOTS));
            foreach ($it as $f) {
                if (!str_ends_with($f->getFilename(), '.php') || $f->getFilename() === 'TabTitle.php')
                    continue;
                foreach (file($f->getPathname()) as $i => $line)
                    if (preg_match('/pagetitle|db\.tab_title/', $line))
                        $out[] = [substr($f->getPathname(), strlen(base_path()) + 1) . ':' . ($i + 1), $line];
            }
        }
        return $out;
    }

    public function test_no_controller_route_or_view_types_the_sites_name_into_a_title(): void
    {
        $lines = self::titleLines();
        $this->assertGreaterThan(150, count($lines), 'the scan found the title lines (it looked)');
        $typed = array_values(array_filter($lines, fn ($l) => preg_match(self::TYPED_ENDING, $l[1])));
        $this->assertSame([], array_map(fn ($l) => $l[0] . ': ' . trim($l[1]), $typed),
            'pass only the page part; App\Custom\TabTitle adds the site\'s name');
    }

    public function test_the_scan_catches_each_ending_the_site_used(): void
    {
        foreach (["'pagetitle' => 'Glossary - NYC Databook',", "'pagetitle' => \"\$n | WeGovNYC Databook\",",
                  "'pagetitle' => 'People - Profiles by NYC Databook',", "'pagetitle' => 'NYC Jobs - Databook.nyc',",
                  "'pagetitle' => 'City finances | Databook',", "'pagetitle' => 'Projects · Databook'];"] as $line)
            $this->assertMatchesRegularExpression(self::TYPED_ENDING, $line, $line);
        foreach (["'pagetitle' => 'Ask Databook',", "'pagetitle' => 'MCP tools | Databook Ops',", "'pagetitle' => 'Glossary',"] as $line)
            $this->assertDoesNotMatchRegularExpression(self::TYPED_ENDING, $line, $line);
    }

    public function test_one_public_form_with_the_brand_once_at_the_end(): void
    {
        foreach (['CAC INDUSTRIES INC · Vendor' => 'CAC INDUSTRIES INC · Vendor · Databook NYC',
                  // every ending the site carried comes off before the brand goes on
                  'Glossary - NYC Databook' => 'Glossary · Databook NYC',
                  'New York City Housing Authority — Contracts | WeGovNYC Databook' => 'New York City Housing Authority — Contracts · Databook NYC',
                  'People - People Profiles by NYC Databook' => 'People - People Profiles · Databook NYC',
                  'NYC Jobs - Databook.nyc' => 'NYC Jobs · Databook NYC',
                  'SUPERVISOR (SANITATION) - NYC Databook Profile' => 'SUPERVISOR (SANITATION) · Databook NYC',
                  'Projects · Databook' => 'Projects · Databook NYC',
                  // a name that holds the word keeps it
                  'Databook Update 8: the City Record remix' => 'Databook Update 8: the City Record remix · Databook NYC',
                  'Ask Databook' => 'Ask Databook · Databook NYC',
                  "  Two\n spaces  " => 'Two spaces · Databook NYC',
                  '' => 'Databook NYC'] as $in => $out) {
            $this->assertSame($out, TabTitle::page($in), $in);
            $this->assertSame(1, substr_count(TabTitle::page($in), 'Databook NYC'), $in);
        }
        $this->assertSame('Databook NYC', TabTitle::page(null));
        $this->assertSame('Acme · Vendor', TabTitle::parts('Acme', null, ' ', 'Vendor'));
    }

    /** Past 60 characters the brand is left off: Google names the site on its own line (WebSite JSON-LD). */
    public function test_the_brand_goes_on_only_when_the_title_fits(): void
    {
        $fits = str_repeat('a', TabTitle::MAX_BRANDED - mb_strlen(TabTitle::SEP . TabTitle::BRAND));
        $this->assertSame($fits . ' · Databook NYC', TabTitle::page($fits));
        $this->assertSame(TabTitle::MAX_BRANDED, mb_strlen(TabTitle::page($fits)));
        $this->assertSame($fits . 'b', TabTitle::page($fits . 'b'));
        $long = 'CAPTAIN (CORRECTION) TED < 11/1/92 · Candidates · Title 70467';
        $this->assertSame($long, TabTitle::page($long . ' - NYC Databook'), 'an old ending still comes off');
        $this->assertSame('Glossary · Databook NYC', TabTitle::page('Glossary · Databook NYC'), 'the brand is never doubled');
        $this->assertSame('Glossary · Databook NYC', TabTitle::page('Glossary - NYC Databook'), 'the old spelling becomes the new one');
    }

    public function test_the_home_page_names_the_site_for_search_results_and_no_other_page_does(): void
    {
        $home = $this->get('/')->getContent();
        $this->assertMatchesRegularExpression('#"@type":"WebSite","name":"Databook NYC"#', $home);
        $this->assertStringNotContainsString('"@type":"WebSite"', $this->get('/about')->getContent());
    }

    public function test_the_head_prints_the_title_once_and_the_share_tags_say_the_same(): void
    {
        $html = view('sub.head', ['pagetitle' => 'CAC INDUSTRIES INC · Vendor', 'metaDescription' => 'A vendor of the City.'])->render();
        $want = 'CAC INDUSTRIES INC · Vendor · Databook NYC';
        $this->assertSame(1, preg_match_all('#<title>(.*?)</title>#', $html, $t));
        $this->assertSame($want, html_entity_decode($t[1][0]));
        foreach (['property="og:title"', 'name="twitter:title"'] as $tag) {
            $this->assertMatchesRegularExpression('#<meta ' . $tag . ' content="([^"]*)">#', $html, $tag);
            preg_match('#<meta ' . $tag . ' content="([^"]*)">#', $html, $m);
            $this->assertSame($want, html_entity_decode($m[1]), $tag);
        }
        $this->assertSame(1, preg_match_all('#<meta name="description"#', $html), 'one description');
        $this->assertStringContainsString('<meta property="og:description" content="A vendor of the City.">', $html);
        $this->assertStringContainsString('<meta property="og:url" content="', $html);
    }

    public function test_a_views_own_description_wins_and_is_printed_once(): void
    {
        $html = $this->get('/about')->assertOk()->getContent();
        $this->assertSame(1, preg_match_all('#<meta name="description"#', $html), 'one description on a page');
        preg_match('#<meta name="description" content="([^"]*)"#', $html, $d);
        preg_match('#<meta property="og:description" content="([^"]*)"#', $html, $o);
        $this->assertSame($d[1] ?? null, $o[1] ?? null);
        $this->assertStringContainsString('<title>About · Databook NYC</title>', $html);
        $this->assertNotSame('', $d[1] ?? '');
    }

    public function test_a_data_pages_head_description_is_its_meta_description_when_the_view_has_none(): void
    {
        $r = \Illuminate\Http\Request::create('http://localhost/finances/budget');
        $this->app->instance('request', $r);
        \Illuminate\Support\Facades\Request::clearResolvedInstance('request');
        app('url')->setRequest($r);
        \Illuminate\Support\Facades\Blade::render('<x-db.page-head title="Budget" description="What the City plans to spend &amp; spent." />');
        $head = view('sub.head', ['pagetitle' => 'Expense budget · Finances'])->render();
        $this->assertStringContainsString('<title>Budget · Finances · Databook NYC</title>', $head);
        $this->assertStringContainsString('<meta name="description" content="What the City plans to spend &amp; spent.">', $head);
        $this->assertSame(1, preg_match_all('#<meta name="description"#', $head));
    }
}
