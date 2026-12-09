<?php

namespace Tests\Unit;

use App\Custom\TitleRates;
use App\Custom\TitleTabCounts;
use PHPUnit\Framework\TestCase;

/**
 * Every shape a title's rate lines take, on the City titles dataset's own rows
 * (NYC Open Data nzjr-3966, read 2026-10-26), and the tab counts' failure rule.
 */
class TitleRatesTest extends TestCase
{
    private static function line($min, $max, $hours = '35.00', $level = '00'): array
    {
        return ['Minimum Salary Rate' => $min, 'Maximum Salary Rate' => $max,
                'Standard Hours' => $hours, 'Assignment Level' => $level];
    }

    public function test_one_line_is_one_range(): void
    {
        // Sanitation Worker (70112)
        $r = TitleRates::of([self::line('47752.00', '95316.00', '40.00')]);
        $this->assertSame('range', $r['shape']);
        $this->assertSame([47752.0, 95316.0], [$r['low'], $r['high']]);
        $this->assertSame(['40'], $r['hours']);
        $this->assertNull($r['other']);
    }

    public function test_several_lines_at_one_rate_are_one_range_with_their_hours(): void
    {
        // Community Assistant (56056): four lines, same rate, hours and union local differ
        $r = TitleRates::of([self::line('43460', '49030'), self::line('43460', '49030'),
            self::line('43460', '49030', '37.50'), self::line('43460', '49030', '40.00')]);
        $this->assertSame('range', $r['shape']);
        $this->assertCount(1, $r['ranges']);
        $this->assertSame(4, $r['lines']);
        $this->assertSame('35, 37.5 or 40', TitleRates::hoursText($r['hours']));
    }

    public function test_levels_are_ranges_on_one_axis_and_hourly_lines_stay_off_it(): void
    {
        // Clerical Associate (10251): four levels, each with a yearly and an hourly line
        $rows = [];
        foreach ([['01', '16.77', '23.65', '39402', '55507'], ['02', '18.68', '24.22', '43899', '56872'],
                  ['03', '20.72', '29.15', '48631', '68509'], ['04', '22.79', '31.07', '53479', '73002']] as [$lv, $hl, $hh, $yl, $yh]) {
            $rows[] = self::line($hl, $hh, '35.00', $lv);
            $rows[] = self::line($yl, $yh, '35.00', $lv);
        }
        $r = TitleRates::of($rows);
        $this->assertSame('levels', $r['shape']);
        $this->assertCount(4, $r['ranges']);
        $this->assertSame([39402.0, 73002.0], [$r['low'], $r['high']], 'an hourly rate reached the yearly axis');
        $this->assertSame(['low' => 16.77, 'high' => 31.07], $r['other']);
        $this->assertSame(['01'], $r['ranges'][0]['levels']);
        // Level 4 starts 41.9% along $39,402–$73,002 and runs to its end.
        $this->assertSame([41.9, 58.1], [$r['ranges'][3]['left'], $r['ranges'][3]['width']]);
    }

    public function test_single_figures_are_fixed_rates(): void
    {
        // Staff Nurse (50910): six lines, four distinct fixed rates
        $r = TitleRates::of([self::line('65897', '65897', '32.00'), self::line('65897', '65897'),
            self::line('80265', '80265', '35.00', '01'), self::line('80265', '80265', '35.00', '02'),
            self::line('84744', '84744', '37.50'), self::line('112775', '112775', '40.00')]);
        $this->assertSame('fixed', $r['shape']);
        $this->assertCount(4, $r['ranges']);
        $this->assertSame(['32', '35', '37.5', '40'], $r['hours']);
    }

    public function test_only_hourly_or_daily_lines_draw_no_yearly_axis(): void
    {
        // 0667A: $65.43 at "1.00" hours
        $r = TitleRates::of([self::line('65.430000', '65.430000', '1.00')]);
        $this->assertSame('other', $r['shape']);
        $this->assertNull($r['low']);
        $this->assertNull(TitleRates::hoursText($r['hours']), '"1.00" read as a one-hour working week');
        $this->assertSame(['low' => 65.43, 'high' => 65.43], $r['other']);
    }

    public function test_a_line_with_no_rate_is_unpublished_never_zero(): void
    {
        // 82203: no rate published
        $r = TitleRates::of([self::line('0', '0'), self::line('', '')]);
        $this->assertSame('none', $r['shape']);
        $this->assertSame(2, $r['unpublished']);
        $r = TitleRates::of([self::line('47752', '95316'), self::line('0', '')]);
        $this->assertSame([47752.0, 1], [$r['low'], $r['unpublished']], 'a zero line pulled the range to $0');
    }

    public function test_a_code_the_city_omits_has_no_rate_block(): void
    {
        $this->assertSame('none', TitleRates::of([])['shape']);
    }

    public function test_tab_counts_come_from_the_rollup_and_a_failed_call_shows_none(): void
    {
        $this->assertSame([], TitleTabCounts::of(false), 'a failed profile call rendered zeros');
        $this->assertSame([], TitleTabCounts::of(['available' => false, 'summary' => null]));
        $c = TitleTabCounts::of(['summary' => ['positions' => 6970, 'open_postings' => null, 'lists' => 1, 'exam_windows_5y' => 2,
            'people' => 7653, 'list_eligibles' => 31309, 'provisionals' => null]]);
        $this->assertSame(['text' => '6,970', 'empty' => false], $c['positions']);
        $this->assertSame(['text' => '0', 'empty' => true], $c['jobs']);
        $this->assertSame(['text' => '2 in 5 yrs', 'empty' => false], $c['exams'], 'Exams counts windows, not lists');
        $this->assertSame(['text' => '31,309', 'empty' => false], $c['candidates']);
        $this->assertTrue($c['provisionals']['empty']);
        $this->assertSame('none in 5 yrs', TitleTabCounts::of(['summary' => ['lists' => 3, 'exam_windows_5y' => 0]])['exams']['text']);
        $this->assertArrayNotHasKey('overview', $c);
        $this->assertArrayNotHasKey('description', $c);
    }
}
