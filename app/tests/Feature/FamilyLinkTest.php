<?php

namespace Tests\Feature;

use App\Custom\FamilyLink;
use Illuminate\Support\Facades\Blade;
use Tests\TestCase;

/**
 * A product family without a slug renders as text, never a 500 (2026-10-05: one
 * unmapped family in the top 8 took down the Digital Services Overview). The
 * static half, that every view links a family through FamilyLink, is
 * api/tests/test_family_links.py.
 */
class FamilyLinkTest extends TestCase
{
    public function test_no_slug_means_no_url(): void
    {
        foreach (['', '  ', null, 0] as $none)
            $this->assertNull(FamilyLink::href($none));
        $this->assertStringEndsWith('/sites/digital-services/products/axon', FamilyLink::href('axon'));
    }

    public function test_the_link_the_views_use_renders_either_way(): void
    {
        // The exact construct every family link in the views now uses.
        $tpl = '<a class="ds-rank-row" @if ($famHref = \App\Custom\FamilyLink::href($s)) href="{{ $famHref }}" @endif>{{ $k }}</a>';
        $with = Blade::render($tpl, ['s' => 'axon', 'k' => 'Axon']);
        $this->assertStringContainsString('href="http://localhost/sites/digital-services/products/axon"', $with);
        $without = Blade::render($tpl, ['s' => '', 'k' => 'Keefe Commissary Software']);
        $this->assertStringContainsString('>Keefe Commissary Software</a>', $without);
        $this->assertStringNotContainsString('href=', $without);
    }
}
