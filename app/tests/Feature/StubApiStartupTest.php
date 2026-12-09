<?php

namespace Tests\Feature;

use Tests\TestCase;

/**
 * Tests\Concerns\StartsStubApi, the stub api every Feature test with an api starts.
 * Its old check accepted a port as soon as anything answered on it, so a port still held
 * by another process handed the test someone else's answers (2026-10-13: flaky CI on
 * #806 and #812). Reproduced here with a decoy holding the first candidate port.
 */
class StubApiStartupTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    /** @var resource|null */
    private $decoy;
    private array $files = [];

    protected function tearDown(): void
    {
        self::stopStubApi($this->server);
        self::stopStubApi($this->decoy);
        foreach ($this->files as $f)
            if (file_exists($f))
                unlink($f);
        parent::tearDown();
    }

    /** A `php -S` that answers every path with {"i_am":"the decoy"}, on a free port. */
    private function decoyPort(): int
    {
        $script = $this->files[] = tempnam(sys_get_temp_dir(), 'decoy') . '.php';
        file_put_contents($script, '<?php header("Content-Type: application/json"); echo json_encode(["i_am" => "the decoy"]);');
        for ($try = 0; $try < 20; $try++) {
            $port = random_int(41000, 49000);
            $proc = proc_open([PHP_BINARY, '-S', "127.0.0.1:$port", $script],
                [['pipe', 'r'], ['file', '/dev/null', 'w'], ['file', '/dev/null', 'w']], $pipes);
            for ($i = 0; $i < 40; $i++) {
                if (@file_get_contents("http://127.0.0.1:$port/") === '{"i_am":"the decoy"}') {
                    $this->decoy = $proc;
                    return $port;
                }
                usleep(50000);
            }
            self::stopStubApi($proc);
        }
        $this->fail('the decoy never came up');
    }

    public function test_a_port_another_server_holds_is_skipped_never_used(): void
    {
        $taken = $this->decoyPort();
        $free = $taken + 1;
        $log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $routes = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($routes, json_encode(['/hello' => ['from' => 'the stub']]));

        $port = $this->startStubApi(['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $routes], [$taken, $free]);

        $this->assertSame($free, $port, 'the taken port is never handed over');
        $this->assertSame('{"from":"the stub"}', file_get_contents("http://127.0.0.1:$port/hello"));
        $this->assertSame('{"i_am":"the decoy"}', file_get_contents("http://127.0.0.1:$taken/hello"), 'the decoy was left alone');
        // The nonce probes are never recorded: tests that read recorded()[0] are unaffected.
        $lines = array_values(array_filter(explode("\n", (string) file_get_contents($log))));
        $this->assertCount(1, $lines);
        $this->assertSame('/hello', json_decode($lines[0], true)['uri']);
    }

    public function test_no_test_starts_the_stub_with_the_old_check(): void
    {
        // One helper: a copy of the old loop (accept whatever answers the port) is the bug.
        foreach (glob(base_path('tests/Feature/*.php')) as $f) {
            if (basename($f) === basename(__FILE__))
                continue;                       // this guard names the pattern it forbids
            $src = file_get_contents($f);
            if (!str_contains($src, "tests/stubs/api-recorder.php')"))
                continue;
            $this->fail(basename($f) . ' starts api-recorder.php itself: use Tests\Concerns\StartsStubApi');
        }
        foreach (array_diff(glob(base_path('tests/Feature/*.php')), [__FILE__]) as $f)
            $this->assertStringNotContainsString("@fsockopen('127.0.0.1', \$port", file_get_contents($f), basename($f));
    }
}
