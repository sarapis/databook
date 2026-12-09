<?php

namespace Tests\Unit;

use App\Custom\DisplayCase;
use App\Custom\PlaceLabel;
use PHPUnit\Framework\TestCase;

/**
 * A name or a building's address in normal case (owner, 2026-12-04): ONE rule with the api's
 * modules/displaycase.py and the maps' DBMapShell.ui.name/address, all pinned to one table of cases.
 */
class DisplayCaseTest extends TestCase
{
    private static function cases(): array
    {
        return json_decode(file_get_contents(__DIR__ . '/../fixtures/display-case.json'), true);
    }

    public function test_every_shared_address_case(): void
    {
        foreach (self::cases()['address'] as [$in, $out])
            $this->assertSame($out, DisplayCase::address($in), $in);
        $this->assertNull(DisplayCase::address(null));
    }

    public function test_every_shared_name_case(): void
    {
        foreach (self::cases()['name'] as [$in, $out])
            $this->assertSame($out, DisplayCase::name($in), $in);
        $this->assertNull(DisplayCase::name(null));
    }

    public function test_a_place_label_leads_with_the_cased_address_and_keeps_its_ids(): void
    {
        $this->assertSame('121 Central Park West', PlaceLabel::label('121 CENTRAL PARK WEST', '1028637', '1011250025'));
        $this->assertSame('BIN 1028637 · BBL 1011250025', PlaceLabel::ids('1028637', '1011250025'));
        $this->assertSame('BIN 1028637', PlaceLabel::label('', '1028637'));
    }
}
