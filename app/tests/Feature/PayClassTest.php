<?php

namespace Tests\Feature;

use App\Custom\PayClass;
use Tests\TestCase;

/** The Civil List's pay class codes (Civil Service Reform T6): one owner, shown with its mark. */
class PayClassTest extends TestCase
{
    public function test_a_known_code_is_described_and_an_unknown_one_is_not_guessed(): void
    {
        $this->assertSame('Full-time · Civilian · Annual rate', PayClass::describe('A'));
        $this->assertSame('Part-time · Per diem · Hourly rate', PayClass::describe(' x '));
        foreach (['04', 'BW', 'WK', '', null] as $code) {
            $this->assertNull(PayClass::describe($code), "code {$code}");
        }
        $this->assertCount(26, PayClass::LEGEND);
    }

    public function test_the_glossary_shows_the_legend_under_its_entry_with_the_volunteer_mark(): void
    {
        $page = $this->get('/glossary')->assertOk();
        $page->assertSee('id="pay-class"', false)
             ->assertSee('db-prov--volunteer', false)
             ->assertSee('<code>X</code>', false)
             ->assertSee('Prorated annual')
             ->assertSee(PayClass::sourceHref(), false);
    }

    public function test_the_civil_list_tables_link_the_legend(): void
    {
        foreach ([\App\Custom\TitlesDatasets::class, \App\Custom\OrgsDatasets::class] as $cls) {
            $src = file_get_contents((new \ReflectionClass($cls))->getFileName());
            $this->assertStringContainsString('href="/glossary#pay-class"', $src, $cls);
        }
    }
}
