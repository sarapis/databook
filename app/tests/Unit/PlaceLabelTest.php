<?php

namespace Tests\Unit;

use App\Custom\PlaceLabel;
use PHPUnit\Framework\TestCase;

/**
 * A building or lot by its main address, BIN and BBL beneath (owner, 2026-11-30).
 */
class PlaceLabelTest extends TestCase
{
    public function test_the_address_leads_and_the_ids_follow(): void
    {
        $this->assertSame('250 Broadway', PlaceLabel::label('250 BROADWAY', '1001409', '1001260001'), 'the address in normal case (owner, 2026-12-04)');
        $this->assertSame('BIN 1001409 · BBL 1001260001', PlaceLabel::ids('1001409', '1001260001'));
    }

    public function test_without_an_address_the_bin_then_the_lot_leads(): void
    {
        $this->assertSame('BIN 1001409', PlaceLabel::label('  ', '1001409', '1001260001'));
        $this->assertSame('Lot 1001260001', PlaceLabel::label(null, null, '1001260001.00000000'));
        $this->assertSame('Lot 1001260001', PlaceLabel::label(null, '1000000', '1001260001'), 'B000000 is no building');
        $this->assertSame('', PlaceLabel::label(null, null, null));
    }

    public function test_an_unknown_id_is_left_out_of_the_second_line(): void
    {
        $this->assertSame('BBL 1001260001', PlaceLabel::ids(null, '1001260001'));
        $this->assertSame('BIN 1001409', PlaceLabel::ids('1001409', 'junk'));
        $this->assertSame('', PlaceLabel::ids(null, null));
    }
}
