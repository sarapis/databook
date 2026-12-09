<?php

namespace Tests\Unit;

use App\Custom\HelpIcon;
use PHPUnit\Framework\TestCase;

/** Help text behind an icon that opens on hover, focus and click (owner, 2026-09-30). */
class HelpIconTest extends TestCase
{
    public function test_the_text_is_a_popover_not_a_native_title(): void
    {
        $i = HelpIcon::info('What ordinary contracts obligate.');
        $this->assertStringContainsString('class="bi bi-info-circle text-muted ms-1 db-help"', $i);
        $this->assertStringContainsString('data-bs-content="What ordinary contracts obligate."', $i);
        $this->assertStringContainsString('tabindex="0"', $i, 'focusable, so a click or tap opens it');
        $this->assertStringContainsString('role="button"', $i);
        $this->assertStringNotContainsString(' title=', $i, 'a native title would open a second tooltip');
    }

    public function test_the_warning_is_the_yellow_triangle(): void
    {
        $this->assertStringContainsString('bi-exclamation-triangle-fill text-warning', HelpIcon::warn('Incomplete.'));
    }

    public function test_no_text_means_no_icon_and_text_is_escaped(): void
    {
        $this->assertSame('', HelpIcon::info(null));
        $this->assertSame('', HelpIcon::info('  '));
        $this->assertStringNotContainsString('<b>', HelpIcon::info('a "q" <b>'));
    }
}
