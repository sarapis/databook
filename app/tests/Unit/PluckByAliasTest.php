<?php

namespace Tests\Unit;

use PHPUnit\Framework\TestCase;

/**
 * A query result's column is read by its NAME, and an unaliased expression's name
 * differs by driver: Postgres calls `lower(email)` "lower", sqlite "lower(email)".
 * Plucking (or ->value(), ->keyBy()) by the expression therefore passes every sqlite
 * test and 500s on prod: /admin/people/invite, 2026-10-22 ("Undefined property:
 * stdClass::$lower(email)"). Alias it in the select and pluck the alias.
 */
class PluckByAliasTest extends TestCase
{
    public function test_no_code_reads_a_result_column_by_a_raw_expression(): void
    {
        $root = dirname(__DIR__, 2) . '/app';
        $bad = [];
        $it = new \RecursiveIteratorIterator(new \RecursiveDirectoryIterator($root, \FilesystemIterator::SKIP_DOTS));
        foreach ($it as $f) {
            if ($f->getExtension() !== 'php')
                continue;
            $src = file_get_contents($f->getPathname());
            // ->pluck(DB::raw(…)), ->pluck('x', DB::raw(…)), ->value('count(*)'), ->keyBy('lower(x)') …
            if (preg_match_all('/->(pluck|value|keyBy)\(\s*(?:[\'"][\w.]+[\'"]\s*,\s*)?(DB::raw\(|[\'"][^\'"]*\()/', $src, $m, PREG_OFFSET_CAPTURE))
                foreach ($m[0] as [$hit, $at])
                    $bad[] = substr($f->getPathname(), strlen($root) + 1) . ':' . (substr_count($src, "\n", 0, $at) + 1) . "  $hit";
        }
        $this->assertSame([], $bad, "Read by an alias (select 'expr as name', then pluck('name')):\n" . implode("\n", $bad));
    }
}
