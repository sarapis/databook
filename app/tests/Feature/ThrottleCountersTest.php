<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Route;
use Tests\TestCase;

/**
 * Review 2026-11-22 S10: an unnamed `throttle:N,M` keys its counter on the domain and the IP alone,
 * so every throttled route shared ONE counter. Ten loads of a shared page used up a report's 10 a
 * minute (the report was lost to a bare 429), and one busy NAT blocked the emailed sign-in links.
 * Each throttle now names its counter (its third argument).
 */
class ThrottleCountersTest extends TestCase
{
    public function test_every_throttle_names_its_own_counter(): void
    {
        $seen = 0;
        foreach (Route::getRoutes() as $route) {
            foreach ($route->gatherMiddleware() as $m) {
                if (!is_string($m) || !str_starts_with($m, 'throttle:'))
                    continue;
                $seen++;
                $args = explode(',', substr($m, strlen('throttle:')));
                $this->assertCount(3, $args, $route->uri() . ' throttles on the shared counter: name it (' . $m . ')');
                $this->assertNotSame('', trim($args[2]), $route->uri());
            }
        }
        $this->assertGreaterThanOrEqual(7, $seen, 'the scan found the throttled routes');
    }

    public function test_page_loads_do_not_use_up_the_report_limit(): void
    {
        $token = str_repeat('Ab3dEf6hIj', 4) . 'Kl9';
        for ($i = 0; $i < 12; $i++)
            $this->get('/artifact/' . $token);
        $status = $this->post('/artifact/' . $token . '/report', ['kind' => 'problem', 'message' => 'Sample report.'])->status();
        $this->assertNotSame(429, $status, 'a report has its own 10 a minute');
    }
}
