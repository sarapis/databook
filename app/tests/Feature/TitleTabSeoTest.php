<?php

namespace Tests\Feature;

use App\Custom\TitlesDatasets;
use App\Http\Controllers\Titles;
use Tests\TestCase;

/**
 * Each title tab has its own <title> and description (SEO review, 2026-12-01): every tab read
 * "{NAME} - NYC Databook Profile" and one generic description, so a search result could not tell
 * the Candidates tab, a top landing page, from the Overview.
 */
class TitleTabSeoTest extends TestCase
{
    public function test_every_tab_has_its_own_title_and_description_naming_the_title(): void
    {
        $ds = new TitlesDatasets();
        $titles = $snippets = [];
        foreach ($ds->menu as $section) {
            $t = Titles::tabTitle('POLICE OFFICER', '70210', $section, $ds->list[$section]);
            $d = Titles::tabSnippet('POLICE OFFICER', '70210', $section);
            $this->assertArrayHasKey($section, Titles::TAB_SNIPPETS, "$section has its own description");
            foreach ([$t, $d] as $s) {
                $this->assertStringContainsString('POLICE OFFICER', $s);
                $this->assertStringContainsString('70210', $s);
            }
            // The page part only: sub/head adds the site's name (TabTitle::page, TitleOwnerTest).
            $this->assertStringNotContainsString('Databook', $t);
            // The brand goes on only where it fits (TabTitle::MAX_BRANDED); the title's own words never go.
            $this->assertStringStartsWith($t, \App\Custom\TabTitle::page($t));
            $this->assertLessThanOrEqual(170, mb_strlen($d), "$section: a description search engines show whole");
            $this->assertDoesNotMatchRegularExpression('/\d{3,}(?<!70210)/', str_replace('70210', '', $d), 'no figure in a description');
            $titles[] = $t;
            $snippets[] = $d;
        }
        $this->assertSame($titles, array_values(array_unique($titles)), 'no two tabs share a <title>');
        $this->assertSame($snippets, array_values(array_unique($snippets)), 'no two tabs share a description');
        $this->assertStringContainsString('Candidates', Titles::tabTitle('X', '1', 'candidates', $ds->list['candidates']));
    }

    public function test_the_title_page_uses_them(): void
    {
        $src = file_get_contents(app_path('Http/Controllers/Titles.php'));
        $this->assertStringContainsString("'pagetitle' => self::tabTitle(", $src);
        $this->assertStringContainsString("'snippet' => self::tabSnippet(", $src);
        $this->assertStringNotContainsString('NYC Databook Profile', $src);
    }
}
