<?php

namespace Tests;

use Illuminate\Foundation\Testing\TestCase as BaseTestCase;

abstract class TestCase extends BaseTestCase
{
    use CreatesApplication;

    /**
     * The left menu as a reader sees it: the rail with every folded (hidden) list of
     * children cut out. A parent's arrow folds its children without loading a page
     * (owner, 2026-10-30), so a closed section's pages are in the HTML, hidden.
     */
    protected static function shownMenu(string $html): string
    {
        $at = strpos($html, 'id="wsRail"');
        if ($at === false)
            return '';
        $rail = substr($html, $at);
        return self::withoutFolded(substr($rail, 0, strpos($rail, '</nav>')));
    }

    /** $html with the menu's folded lists of children cut out; every list of children with $all. */
    protected static function withoutFolded(string $html, bool $all = false): string
    {
        $rail = $html;
        $pattern = $all ? '#<ul class="db-ws-children" id="[^"]*"( hidden)?>#' : '#<ul class="db-ws-children" id="[^"]*" hidden>#';
        while (preg_match($pattern, $rail, $m, PREG_OFFSET_CAPTURE)) {
            [$tag, $start] = $m[0];
            $depth = 0;
            $i = $start;
            do {
                $open = strpos($rail, '<ul', $i + 1);
                $close = strpos($rail, '</ul>', $i + 1);
                if ($open !== false && $open < $close) { $depth++; $i = $open; }
                else { $depth--; $i = $close; }
            } while ($depth >= 0);
            $rail = substr($rail, 0, $start) . substr($rail, $i + 5);
        }
        return $rail;
    }

    /** The schema the previous Postgres-backed test used, dropped when the next one starts. */
    private static ?string $pgSchema = null;

    /**
     * The `accounts` connection a test migrates into: sqlite in memory, or, when
     * ACCOUNTS_TEST_PG_HOST is set (CI's second PHPUnit run), a fresh schema on a
     * real Postgres 17. Prod's accounts database IS Postgres, and the drivers differ
     * where a test cannot see it on sqlite: an unaliased `lower(email)` column is
     * named "lower" there and 500'd /admin/people/invite (#980).
     */
    protected static function accountsConnection(): array
    {
        $host = getenv('ACCOUNTS_TEST_PG_HOST');
        if (!$host)
            return ['driver' => 'sqlite', 'database' => ':memory:', 'prefix' => ''];
        $db = getenv('ACCOUNTS_TEST_PG_DATABASE') ?: 'accounts_test';
        $user = getenv('ACCOUNTS_TEST_PG_USER') ?: 'postgres';
        $pwd = getenv('ACCOUNTS_TEST_PG_PASSWORD') ?: '';
        $pdo = new \PDO("pgsql:host=$host;dbname=$db", $user, $pwd, [\PDO::ATTR_ERRMODE => \PDO::ERRMODE_EXCEPTION]);
        if (self::$pgSchema)
            $pdo->exec('DROP SCHEMA IF EXISTS "' . self::$pgSchema . '" CASCADE');
        self::$pgSchema = 't_' . bin2hex(random_bytes(6));
        $pdo->exec('CREATE SCHEMA "' . self::$pgSchema . '"');
        return ['driver' => 'pgsql', 'host' => $host, 'port' => 5432, 'database' => $db, 'username' => $user,
                'password' => $pwd, 'charset' => 'utf8', 'prefix' => '', 'search_path' => self::$pgSchema];
    }
}
