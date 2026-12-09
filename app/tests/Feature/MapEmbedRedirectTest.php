<?php

namespace Tests\Feature;

use PHPUnit\Framework\Attributes\DataProvider;
use Tests\TestCase;

/**
 * A map's expanded panel loads a profile with ?embed=map (db-map-shell.js expand()), which draws the page without
 * the site's header and footer. Every redirect on a profile address passes the query on, or the whole site loads
 * inside the panel (owner, 2026-11-30: community districts and schools did). Source scan: test_map_embed_redirects.
 */
class MapEmbedRedirectTest extends TestCase
{
    public static function redirects(): array
    {
        return [
            'school' => ['/s/01M015-ps-015-roberto-clemente'],
            'community district' => ['/d/cd-101_manhattan-community-district-1'],
            'legacy hyphen district' => ['/d/cd-101-manhattan-community-district-1'],
        ];
    }

    #[DataProvider('redirects')]
    public function test_a_profile_redirect_keeps_embed_map(string $path): void
    {
        $location = $this->get($path . '?embed=map')->assertRedirect()->headers->get('Location');
        $this->assertStringContainsString('embed=map', (string) $location, "$path dropped ?embed=map");
    }
}
