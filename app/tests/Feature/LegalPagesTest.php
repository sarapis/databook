<?php

namespace Tests\Feature;

use Tests\TestCase;

/**
 * /about/privacy and /about/terms (App\Http\Controllers\Legal): they
 * must not reach the public until approved, with a contact, and with no
 * unresolved [[OWNER: ...]] marker left in the text.
 */
class LegalPagesTest extends TestCase
{
    private string $dir = '';

    protected function tearDown(): void
    {
        if ($this->dir && is_dir($this->dir)) {
            array_map('unlink', glob($this->dir . '/*'));
            rmdir($this->dir);
        }
        parent::tearDown();
    }

    /** A copy of the real drafts with every marker resolved, as approval would. */
    private function approvedCopy(string $extra = ''): void
    {
        $this->dir = sys_get_temp_dir() . '/legal-' . bin2hex(random_bytes(4));
        mkdir($this->dir);
        foreach (['privacy.md', 'user-terms.md'] as $f) {
            $text = file_get_contents(resource_path('legal/' . $f));
            $text = preg_replace('/\[\[OWNER:[^\]]*\]\]/', 'resolved', $text) . $extra;
            file_put_contents($this->dir . '/' . $f, $text);
        }
        config(['identity.legal_dir' => $this->dir]);
    }

    public function test_the_pages_404_until_published(): void
    {
        config(['identity.terms_published' => false, 'identity.contact_email' => 'hello@databook.test']);
        $this->approvedCopy();
        $this->get('/about/privacy')->assertNotFound();
        $this->get('/about/terms')->assertNotFound();
    }

    public function test_the_pages_404_without_a_contact_address(): void
    {
        config(['identity.terms_published' => true, 'identity.contact_email' => '']);
        $this->approvedCopy();
        $this->get('/about/privacy')->assertNotFound();
    }

    public function test_an_unresolved_owner_marker_keeps_a_page_offline(): void
    {
        // Published and with a contact, a page carrying ANY marker must still 404.
        // (The real texts were approved and published 2026-10-01, so the guard is
        // proven on a copy with a marker put back.)
        config(['identity.terms_published' => true, 'identity.contact_email' => 'hello@databook.test']);
        $this->approvedCopy("\n\n[[OWNER: an unfinished fact]]\n");
        $this->get('/about/privacy')->assertNotFound();
        $this->get('/about/terms')->assertNotFound();
    }

    public function test_the_real_pages_are_final_and_render_once_published(): void
    {
        config(['identity.terms_published' => true, 'identity.contact_email' => 'support@wegov.nyc',
                'identity.legal_dir' => null]);
        foreach (['privacy.md', 'user-terms.md'] as $f) {
            $text = file_get_contents(resource_path('legal/' . $f));
            $this->assertStringNotContainsString('[[OWNER:', $text, "$f still has an unresolved marker");
            $this->assertStringNotContainsString('Draft for approval', $text, "$f still says it is a draft");
        }
        $this->get('/about/privacy')->assertOk()->assertSee('Last updated: 2 December 2026', false)
            ->assertSee('Following.')->assertSee('list number')->assertSee('we keep your address as a Databook')
            ->assertSee('support@wegov.nyc')->assertSee('Ashburn, Virginia');
        $this->get('/about/terms')->assertOk()->assertSee('User terms')->assertSee('18 or older', false);
    }

    public function test_approved_pages_render_with_the_contact_filled_in(): void
    {
        config(['identity.terms_published' => true, 'identity.contact_email' => 'hello@databook.test']);
        $this->approvedCopy();
        $this->get('/about/privacy')->assertOk()
            ->assertSee('Privacy note')->assertSee('hello@databook.test')
            ->assertDontSee('{{contact_email}}', false)->assertSee('Google Analytics')
            // A public page still loads GA (the account pages must not: IdentityTest).
            ->assertSee('googletagmanager.com', false);
        $this->get('/about/terms')->assertOk()
            ->assertSee('User terms')->assertSee('CC BY 4.0')
            ->assertSee('href="/about/privacy"', false);
    }

    public function test_raw_html_in_the_text_is_escaped_not_rendered(): void
    {
        config(['identity.terms_published' => true, 'identity.contact_email' => 'hello@databook.test']);
        $this->approvedCopy("\n\n<script>alert(1)</script>\n");
        $this->get('/about/privacy')->assertOk()
            ->assertDontSee('<script>alert(1)</script>', false)
            ->assertSee('&lt;script&gt;', false);
    }
}
