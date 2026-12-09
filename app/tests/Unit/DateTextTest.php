<?php

namespace Tests\Unit;

use App\Custom\DateText;
use PHPUnit\Framework\TestCase;

/**
 * ONE date format site-wide, "March 31, 2030" (owner, 2026-12-04): the same table of cases
 * as the api's modules/datetext.py and the scripts' DBDate.
 */
class DateTextTest extends TestCase
{
    public function test_every_shared_case(): void
    {
        $cases = json_decode(file_get_contents(__DIR__ . '/../fixtures/date-text.json'), true);
        foreach (['date', 'dateTime', 'month', 'monthDay', 'order', 'sentence'] as $k)
            foreach ($cases[$k] as [$in, $out])
                $this->assertSame($out, DateText::$k($in), "$k($in)");
        $this->assertNull(DateText::date(null));
        $this->assertSame('', DateText::order(null));
    }

    public function test_a_php_date_is_read_in_new_york(): void
    {
        $this->assertSame('December 4, 2026, 10:05 am', DateText::dateTime(new \DateTimeImmutable('2026-12-04T15:05:00Z')));
        $this->assertSame('March 31, 2030', DateText::date(new \DateTimeImmutable('2030-03-31 12:00', new \DateTimeZone('America/New_York'))));
    }

    public function test_a_date_object_at_midnight_is_the_day_it_says(): void
    {
        // Carbon::create(y, m, d) is midnight UTC: shifted to New York it was the evening before (review of #1639).
        $this->assertSame('March 2028', DateText::month(\Carbon\Carbon::create(2028, 3, 1)));
        $this->assertSame('March 1, 2028', DateText::date(\Carbon\Carbon::create(2028, 3, 1)));
        $this->assertSame('2028-03-01', DateText::order(new \DateTimeImmutable('2028-03-01', new \DateTimeZone('UTC'))));
    }
}
