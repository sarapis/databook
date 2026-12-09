<?php

namespace Tests\Feature;

use App\Custom\SiteNav;
use Illuminate\Support\Facades\Request;
use Tests\TestCase;

/**
 * Google Analytics (2026-10-27). The tag reports to the stream whose tag Google serves
 * (G-W87EE6PCQC; the databook.nyc stream's G-NRF1THLSQJ is a 404, 2026-11-18), and every page
 * view carries its section as content_group, so a report by section needs no regex over
 * paths. The workspace pages never load it (IdentityTest, AskTest pin that).
 */
class AnalyticsTagTest extends TestCase
{
    private function groupAt(string $path): string
    {
        $this->app->instance('request', Request::create($path));
        Request::clearResolvedInstances();
        return SiteNav::contentGroup();
    }

    public function test_the_tag_reports_to_the_stream_google_serves_with_the_pages_section(): void
    {
        config(['apis.fapi_entry' => 'http://127.0.0.1:1', 'cache.default' => 'array']);
        $html = $this->get('/glossary')->assertOk()->getContent();
        $this->assertStringContainsString('googletagmanager.com/gtag/js?id=G-W87EE6PCQC', $html);
        $this->assertStringContainsString('gtag(\'config\', "G-W87EE6PCQC", {content_group: "About"})', $html);
        $this->assertStringNotContainsString('G-NRF1THLSQJ', $html, 'its tag is a 404 at googletagmanager.com: GA received nothing 10-28 to 11-18');
        $this->assertStringNotContainsString('no-referrer', $html, 'only a key\'s page drops the Referer (review 2026-11-20 M1)');
    }

    public function test_each_section_is_one_content_group(): void
    {
        $this->assertSame('Home', $this->groupAt('/'));
        $this->assertSame('Search', $this->groupAt('/search'));
        $this->assertSame('Jobs', $this->groupAt('/t/70210/candidates'));
        $this->assertSame('Jobs', $this->groupAt('/jobs-exams'));
        $this->assertSame('Organizations', $this->groupAt('/o/170010133-equal-employment-practices-commission/public-contacts'));
        $this->assertSame('Procurement', $this->groupAt('/procurement/vendor/1622801'));
        $this->assertSame('Projects', $this->groupAt('/sites/civil-service-reform'));
        $this->assertSame('About', $this->groupAt('/about/methods'));
    }

    public function test_the_two_new_events_are_sent_where_they_happen(): void
    {
        $ta = file_get_contents(resource_path('views/sub/search-typeahead.blade.php'));
        $this->assertStringContainsString("gtag('event', 'select_content', {content_type: 'search_suggestion'", $ta);
        $js = file_get_contents(public_path('js/script.js'));
        $this->assertStringContainsString("gtag('event', 'newsletter_subscribe')", $js);
        $this->assertStringNotContainsString("'sign_up'", $js, 'sign_up is one per account made (AccountEvent), never a newsletter request');
    }
}
