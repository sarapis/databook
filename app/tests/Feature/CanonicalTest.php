<?php

namespace Tests\Feature;

use App\Custom\Canonical;
use Illuminate\Support\Facades\Request;
use Tests\TestCase;

/**
 * One canonical per page, a <link> (App\Custom\Canonical; SEO review 2026-12-01). Before, 46 views
 * declared `<meta rel="canonical">`, which no search engine reads, many naming the wrong page (every
 * title tab named /titles), and the org profile linked getbootstrap.com's docs.
 */
class CanonicalTest extends TestCase
{
    private function at(string $path, ?string $given = null): string
    {
        config(['app.url' => 'https://databook.nyc']);
        $this->app->instance('request', Request::create($path));
        Request::clearResolvedInstances();
        return Canonical::url($given);
    }

    public function test_the_rule(): void
    {
        $this->assertSame('https://databook.nyc', $this->at('/'));
        $this->assertSame('https://databook.nyc/t/70210/candidates', $this->at('/t/70210/candidates?from=/sites/x&sort=a'), 'no query string');
        $this->assertSame('https://databook.nyc/t/70210/overview', $this->at('/t/70210-police-officer/overview'), 'the long title form folds');
        $this->assertSame('https://databook.nyc/t/3008G/overview', $this->at('/t/3008G-x/overview'));
        $org = 'https://databook.nyc/o/170010133-equal-employment-practices-commission';
        $this->assertSame($org . '/public-contacts', $this->at('/o/170010133-wrong-slug/public-contacts', $org), 'the org\'s own slug, its own tab');
        $this->assertSame('https://databook.nyc/o/170010133-wrong-slug', $this->at('/o/170010133-wrong-slug', 'https://databook.nyc/o/999-other'), 'only the same org\'s slug');
        $this->assertSame('https://databook.nyc/glossary', $this->at('/glossary/', 'https://getbootstrap.com/docs/4.6/components/modal/'));
    }

    public function test_a_page_carries_exactly_one_canonical_link_and_no_view_declares_its_own(): void
    {
        config(['apis.fapi_entry' => 'http://127.0.0.1:1', 'cache.default' => 'array', 'app.url' => 'https://databook.nyc']);
        $html = $this->get('/glossary?x=1')->assertOk()->getContent();
        preg_match_all('/<(link|meta)[^>]*rel="canonical"[^>]*>/', $html, $m);
        $this->assertSame(['<link rel="canonical" href="https://databook.nyc/glossary">'], $m[0]);
        foreach (glob(resource_path('views') . '/{,*/,*/*/,*/*/*/}*.blade.php', GLOB_BRACE) as $f)
            if (!str_ends_with($f, 'sub/head.blade.php'))
                $this->assertDoesNotMatchRegularExpression('/rel=["\']canonical/', file_get_contents($f), $f . ': the canonical is App\Custom\Canonical\'s alone');
    }
}
