<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Route;
use Tests\TestCase;

/**
 * Review 2026-11-20 L19d: over HTTPS no header stopped another site framing databook.nyc
 * (only nginx's port-80 block set X-Frame-Options). App\Http\Middleware\FrameOptions.
 */
class FrameOptionsTest extends TestCase
{
    public function test_every_page_says_only_this_site_may_frame_it(): void
    {
        config(['apis.fapi_entry' => 'http://127.0.0.1:1', 'cache.default' => 'array']);
        $this->get('/glossary')->assertOk()->assertHeader('X-Frame-Options', 'SAMEORIGIN');
        $this->get('/no-such-page-' . bin2hex(random_bytes(4)))->assertNotFound()->assertHeader('X-Frame-Options', 'SAMEORIGIN');
    }

    public function test_a_response_that_already_decides_is_left_as_it_is(): void
    {
        Route::get('/_frame_deny', fn () => response('x')->header('X-Frame-Options', 'DENY'));
        Route::get('/_frame_csp', fn () => response('x', 200, ['Content-Security-Policy' => "sandbox allow-scripts; frame-ancestors 'self'"]));
        $this->get('/_frame_deny')->assertHeader('X-Frame-Options', 'DENY');
        $this->get('/_frame_csp')->assertHeaderMissing('X-Frame-Options');
    }
}
