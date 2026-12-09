<?php

namespace Tests\Feature;

use Tests\TestCase;

/**
 * /council (Following plan §8.4): the hearings page links the stored calendar, all of it and each committee's,
 * and says how often a calendar app looks (api routers/council_calendar.py).
 */
class CouncilPageTest extends TestCase
{
    public function test_the_page_links_the_hearings_calendar_and_each_committees(): void
    {
        config(['apis.fapi_public_entry' => 'https://api.example.test']);
        $html = $this->get('/council')->assertOk()->getContent();
        $this->assertStringContainsString('href="https://api.example.test/get/council/hearings.ics"', $html);
        $this->assertStringContainsString('Add every Council hearing to your calendar', $html);
        $this->assertStringContainsString('Google about once a day', $html);
        $this->assertMatchesRegularExpression('#var icsBase = .*api\.example\.test.*hearings\.ics#', str_replace('\\/', '/', $html));
        $this->assertStringContainsString("'?committee=' + encodeURIComponent(h.committee)", $html);
        $this->assertStringContainsString(route('my.following') . '#follow-new', $html);
    }
}
