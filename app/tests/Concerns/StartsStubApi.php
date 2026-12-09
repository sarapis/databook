<?php

namespace Tests\Concerns;

/**
 * Starts tests/stubs/api-recorder.php under `php -S` on a free port and proves it is
 * THIS test's stub before handing it over.
 *
 * ⚠ The 24 copies this replaces accepted a port as soon as `fsockopen` connected. When
 * the random port was already taken (a previous stub still shutting down after
 * proc_terminate, or anything else), the new server failed to bind and exited, the
 * connect reached the OTHER process, and the page read someone else's answers: a 404
 * or a missing block in CI that never reproduced locally (2026-10-13: ContributeTest on
 * #806, SiteArtifactTest on #812). Reproduced by pre-binding the port with a decoy.
 *
 * Now each start carries a random nonce in API_RECORDER_NONCE, and the stub counts as up
 * only while its own process is running AND `GET /__stub_nonce` returns that nonce. The
 * recorder answers that path before it logs anything, so `recorded()` never sees it.
 *
 * Uses the class's own `$server` property (the process handle its tearDown closes).
 */
trait StartsStubApi
{
    /**
     * Start the stub with this environment; set $this->server and return the port.
     * $ports pins the candidate ports (a test of this helper); otherwise random ones.
     */
    protected function startStubApi(array $env, ?array $ports = null): int
    {
        $nonce = bin2hex(random_bytes(12));
        $env['API_RECORDER_NONCE'] = $nonce;
        $candidates = $ports ?? array_map(fn () => random_int(20000, 40000), range(1, 20));
        foreach ($candidates as $port) {
            $proc = proc_open([PHP_BINARY, '-S', "127.0.0.1:$port", base_path('tests/stubs/api-recorder.php')],
                [['pipe', 'r'], ['file', '/dev/null', 'w'], ['file', '/dev/null', 'w']], $pipes, null, $env);
            if (!is_resource($proc))
                continue;
            for ($i = 0; $i < 50; $i++) {
                if (!proc_get_status($proc)['running'])
                    break;                      // it could not bind: the port is someone else's
                if (self::stubAnswers($port, $nonce)) {
                    $this->addToAssertionCount(1);  // "the stub came up", as each copy asserted
                    $this->server = $proc;
                    return $port;
                }
                usleep(50000);
            }
            self::stopStubApi($proc);
        }
        $this->fail('the stub API never came up (no candidate port answered with its own nonce)');
    }

    /** Stop a stub and WAIT for it to exit, so its port is free before the next start. */
    protected static function stopStubApi($proc): void
    {
        if (!is_resource($proc))
            return;
        proc_terminate($proc);
        proc_close($proc);
    }

    private static function stubAnswers(int $port, string $nonce): bool
    {
        $ctx = stream_context_create(['http' => ['timeout' => 0.3, 'ignore_errors' => true]]);
        $body = @file_get_contents("http://127.0.0.1:$port/__stub_nonce", false, $ctx);
        return $body === $nonce;
    }
}
