<?php

namespace App\Custom;

/**
 * The title pages' small line charts, drawn on the server as SVG (the Overview's trend, the
 * Positions and Employees tabs): one owner of the geometry, so every line reads the same
 * way. The y axis runs from the series' own low to its high, so the chart shows change, and
 * the page says the figures in words beside it.
 */
class LineChart
{
    /**
     * SVG polyline points for $values in a $width x $height box with $pad around it.
     * One value or a flat series draws a level line at mid-height.
     */
    public static function points(array $values, int $width = 480, int $height = 72, int $pad = 8): string
    {
        $values = array_values(array_map('floatval', $values));
        $n = count($values);
        if (!$n)
            return '';
        [$lo, $hi] = [min($values), max($values)];
        $pts = [];
        foreach ($values as $i => $v) {
            $x = $n > 1 ? $pad / 2 + $i * ($width - $pad) / ($n - 1) : $width / 2;
            $y = $height - $pad - ($hi > $lo ? ($v - $lo) / ($hi - $lo) : .5) * ($height - 2 * $pad);
            $pts[] = round($x, 1) . ',' . round($y, 1);
        }
        return implode(' ', $pts);
    }
}
