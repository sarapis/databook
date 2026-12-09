<?php

namespace Tests\Feature;

use Illuminate\Http\Request;
use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * `?x[]=…` where a string is read: every `(string) $request->input('x')` was "Array to string
 * conversion", a 500 (review 2026-11-14 L29). Request::textInput / textQuery
 * (AppServiceProvider) read one string, an array reading as the default;
 * api/tests/test_request_text_input.py keeps controllers off the bare cast.
 */
class ArrayInputTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private string $routes = '';

    protected function setUp(): void
    {
        parent::setUp();
        config(['apis.fapi_entry' => 'http://127.0.0.1:1', 'cache.default' => 'array']);
        Cache::flush();
    }

    protected function tearDown(): void
    {
        if ($this->server)
            self::stopStubApi($this->server);
        if ($this->routes && file_exists($this->routes))
            unlink($this->routes);
        parent::tearDown();
    }

    private function api(array $routes): void
    {
        $this->routes = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($this->routes, json_encode($routes));
        $port = $this->startStubApi(['API_RECORDER_LOG' => '/dev/null', 'API_RECORDER_ROUTES' => $this->routes]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    public function test_text_input_is_the_cast_for_a_scalar_and_the_default_for_an_array(): void
    {
        $r = Request::create('/x?to[]=a&n=5&s=abc', 'GET');
        $this->assertSame('', $r->textQuery('to'));
        $this->assertSame('fallback', $r->textQuery('to', 'fallback'));
        $this->assertSame('5', $r->textQuery('n'));
        $this->assertSame('abc', $r->textInput('s'));
        $this->assertSame('', $r->textInput('missing'));
        $this->assertSame('d', $r->textInput('missing', 'd'));
        $j = Request::create('/x', 'POST', [], [], [], ['CONTENT_TYPE' => 'application/json'], json_encode(['n' => 7, 'b' => true, 'a' => [1]]));
        $this->assertSame(['7', '1', ''], [$j->textInput('n'), $j->textInput('b'), $j->textInput('a')]);
    }

    public function test_array_parameters_are_never_a_500(): void
    {
        $live = json_decode(file_get_contents(base_path('tests/stubs/project-site-live.json')), true);
        $this->api([
            '/get/orgs/profile/' => ['rows' => [['id' => 170020034, 'name' => 'New York City Housing Authority', 'type' => 'Public Authority']]],
            '/project-sites/sample-site' => $live,
        ]);
        $this->post('/follow', ['kind' => ['title'], 'target' => ['x'], 'email' => ['a@b.c']])->assertRedirect();
        $this->post('/t/70210/follow', ['email' => ['a@b.c'], 'delivery' => ['x']])->assertRedirect();
        foreach (['/o/170020034-nycha/procurement-nycha-budget?fiscal_year[]=1&sort[]=x&order[]=y',
                  '/o/170020034-nycha/procurement-nycha-contracts?fiscal_year[]=1&q[]=x',
                  '/sites/sample-site/questions?to[]=x',
                  '/sites/sample-site/activity?type[]=x'] as $url)
            $this->assertLessThan(500, $this->get($url)->getStatusCode(), $url);
    }
}
