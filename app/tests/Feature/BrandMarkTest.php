<?php

namespace Tests\Feature;

use Tests\TestCase;

/**
 * The brand mark and link-preview card (owner, 2026-12-04), RENDERED: every page shares the
 * 1200x630 card as a large preview, once, and the styleguide shows the generated marks.
 */
class BrandMarkTest extends TestCase
{
    protected function setUp(): void
    {
        parent::setUp();
        // as OpsAboutTest: the api refuses every call; the Ops site's restricted list is known (empty)
        config(['apis.fapi_entry' => 'http://127.0.0.1:9', 'cache.default' => 'array',
            'services.payload.url' => 'http://127.0.0.1:9']);
        \Illuminate\Support\Facades\Cache::put('site_restricted:ops', [], 3600);
    }

    public function test_a_page_shares_the_card_once_as_a_large_preview(): void
    {
        $html = $this->get('/about')->assertOk()->getContent();
        $this->assertSame(1, preg_match_all('/property="og:image"/', $html), 'exactly one og:image');
        $this->assertSame(1, preg_match_all('/property="og:title"/', $html), 'exactly one og:title');
        $this->assertSame(1, preg_match_all('/property="og:description"/', $html), 'exactly one og:description');
        $this->assertMatchesRegularExpression('#property="og:image" content="[^"]*/brand/share-card\.png\?v=\d+"#', $html);
        $this->assertStringContainsString('name="twitter:card" content="summary_large_image"', $html);
        $this->assertStringContainsString('property="og:image:width" content="1200"', $html);
    }

    public function test_the_header_carries_the_lockup_through_its_one_component(): void
    {
        // option C (owner, 2026-12-04): the mark, then DATABOOK over NEW YORK CITY
        $html = $this->get('/about')->assertOk()->getContent();
        $this->assertMatchesRegularExpression('#class="db-brand db-brand-lockup">\s*<img class="db-brand-mark" src="[^"]*/brand/databook-icon-flat\.svg\?v=\d+" alt=""#', $html);
        $this->assertStringContainsString('<span class="db-brand-word">DATABOOK</span><span class="db-brand-place">NEW YORK CITY</span>', $html);
        $this->assertSame(2, substr_count($html, 'class="db-brand db-brand-lockup">'), 'header and footer both carry the lockup');
        $this->assertStringContainsString('<x-db.brand tone="light" />', file_get_contents(resource_path('views/components/db/site-footer.blade.php')));
        foreach (['sub/menubar.blade.php', 'components/db/appbar.blade.php', 'components/db/left-menu.blade.php', 'layout.blade.php'] as $v) {
            $this->assertStringContainsString('<x-db.brand', file_get_contents(resource_path('views/' . $v)), $v);
        }
    }

    public function test_the_pages_the_review_found_without_a_description_now_have_one(): void
    {
        foreach (['/sites/ops/styleguide' => 'design system', '/sites/ops/mcp-tools' => 'MCP server'] as $u => $words) {
            $html = $this->get($u)->assertOk()->getContent();
            $this->assertMatchesRegularExpression('#<meta name="description" content="[^"]*' . preg_quote($words, '#') . '#', $html, $u);
        }
    }

    public function test_the_styleguide_shows_every_generated_mark_and_the_card(): void
    {
        $html = $this->get('/sites/ops/styleguide')->assertOk()->getContent();
        $this->assertStringContainsString('id="brand"', $html);
        foreach (['databook-icon-flat.svg', 'databook-icon-navy.svg', 'databook-icon-on-navy.svg', 'share-card.png'] as $f) {
            $this->assertStringContainsString('/brand/' . $f, $html, $f);
            $this->assertFileExists(public_path('brand/' . $f));
        }
    }

    public function test_no_mark_relies_on_an_svg_mask_or_clip(): void
    {
        // The letter and the windows are even-odd holes in the shapes themselves. A <mask> in an <img> was dropped
        // by some browsers and the header showed an orange blob with no D (owner, 2026-12-08).
        foreach (glob(public_path('brand/*.svg')) as $f) {
            $svg = file_get_contents($f);
            $this->assertDoesNotMatchRegularExpression('#<(mask|clipPath)\b|\bmask=|clip-path=#', $svg, basename($f));
            $this->assertStringContainsString('fill-rule="evenodd"', $svg, basename($f));
        }
    }
}
