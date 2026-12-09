<?php

namespace Tests\Feature;

use Tests\TestCase;

/**
 * Third-party scripts load ONCE, pinned (audit 2026-10-23): sub/head loaded jQuery 3.5.1 and
 * DataTables twice, and the bundle that loads last replaced both; pages loaded Chart.js
 * themselves in three versions, 13 of them unpinned.
 */
class FrontendLibrariesTest extends TestCase
{
    /** Views on Chart.js 3.8.0 (v3 to v4 has breaking changes: a move of their own). */
    private const CHARTJS_3 = [
        'budgetLineA.blade.php', 'budgetLinesA.blade.php', 'capitalproject.blade.php', 'categoriesA.blade.php',
        'categoryA.blade.php', 'organization.blade.php', 'org_workforce.blade.php', 'prjCommitmentsA.blade.php',
        'prjTypeA.blade.php', 'prjTypesA.blade.php', 'orgCharts/headcount.blade.php',
        'orgCharts/headcount-actuals.blade.php', 'orgCharts/payroll.blade.php', 'orgCharts/positions.blade.php',
    ];

    private function views(): array
    {
        $out = [];
        foreach (new \RecursiveIteratorIterator(new \RecursiveDirectoryIterator(resource_path('views'))) as $f)
            if (str_ends_with($f->getFilename(), '.blade.php'))
                // Blade comments hold retired tags (orgproject's old 3.8.0 line): not loaded.
                $out[str_replace(resource_path('views') . '/', '', $f->getPathname())] =
                    preg_replace('/\{\{--.*?--\}\}/s', '', file_get_contents($f->getPathname()));
        return $out;
    }

    public function test_the_head_loads_one_pinned_jquery_then_datatables_without_its_own(): void
    {
        $head = file_get_contents(resource_path('views/sub/head.blade.php'));
        // jQuery once, current, pinned with its integrity hash; never one inside the bundle
        // (`jq-3.3.1/` quietly made the site run 3.3.1, older than 3.5.0's security fix).
        preg_match_all('#<script[^>]+jquery-(\d+\.\d+\.\d+)\.min\.js"[^>]*>#', $head, $jq);
        $this->assertCount(1, $jq[0], 'one jQuery');
        $this->assertTrue(version_compare($jq[1][0], '3.5.0', '>='), 'jQuery ' . $jq[1][0] . ' predates the 3.5.0 security fix');
        $this->assertStringContainsString('integrity="sha384-', $jq[0][0]);
        $this->assertSame(1, preg_match_all('#<script[^>]+datatables[^>]*>#i', $head), 'one DataTables script: the bundle');
        $this->assertStringContainsString('cdn.datatables.net/v/dt/dt-1.10.23/', $head);
        $this->assertDoesNotMatchRegularExpression('#cdn\.datatables\.net/v/[a-z]+/jq-#', $head, 'a bundle that carries jQuery replaces the pinned one');
        $this->assertLessThan(strpos($head, 'cdn.datatables.net/v/dt/dt-'), strpos($head, $jq[0][0]), 'jQuery loads first');
    }

    public function test_no_html_string_closes_a_non_void_tag_before_more_markup(): void
    {
        // jQuery 3.5+ no longer expands `<div/>` to `<div></div>`: in `'<div/><span>'` the
        // span lands INSIDE the div. A lone `$('<tr/>')` or `$('<td colspan="99"/>')` is fine.
        $void = ['area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'];
        $svg = ['svg', 'path', 'circle', 'rect', 'line', 'polyline', 'polygon', 'ellipse', 'use', 'stop', 'g', 'animate'];
        $bad = [];
        $files = array_merge(array_keys($this->views()), array_map(fn ($f) => '../../public/js/' . basename($f), glob(public_path('js/*.js'))));
        foreach ($files as $rel) {
            $src = file_get_contents(resource_path('views/' . $rel));
            foreach (explode("\n", $src) as $n => $line)
                if (preg_match_all('#<([a-zA-Z][a-zA-Z0-9-]*)\b[^<>]*?/>\s*<(?!/\1)#', $line, $m, PREG_SET_ORDER))
                    foreach ($m as $hit)
                        if (!in_array(strtolower($hit[1]), [...$void, ...$svg], true) && !str_starts_with(strtolower($hit[1]), 'x-')
                            && preg_match('/[\'"`]/', substr($line, 0, strpos($line, $hit[0]))))
                            $bad[] = "$rel:" . ($n + 1);
        }
        $this->assertSame([], $bad);
    }

    public function test_chartjs_4_has_one_pinned_include_and_no_view_loads_it_itself(): void
    {
        $own = [];
        foreach ($this->views() as $path => $src) {
            if ($path === 'sub/chartjs.blade.php')
                continue;
            if (preg_match('#<script[^>]+(npm/chart\.js|Chart\.js/)#', $src)) {
                $legacy = in_array($path, self::CHARTJS_3, true) && str_contains($src, 'Chart.js/3.8.0/')
                    && !preg_match('#npm/chart\.js#', $src);
                if (!$legacy)
                    $own[] = $path;
            }
        }
        $this->assertSame([], $own, 'load Chart.js 4 with @include(\'sub.chartjs\')');
        $inc = file_get_contents(resource_path('views/sub/chartjs.blade.php'));
        $this->assertMatchesRegularExpression('#npm/chart\.js@\d+\.\d+\.\d+/#', $inc, 'pinned to an exact version');
        $this->assertStringContainsString('@once', $inc);
    }
}
