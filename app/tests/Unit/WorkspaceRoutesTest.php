<?php

namespace Tests\Unit;

use Illuminate\Support\Facades\Route;
use Tests\TestCase;

/**
 * Route-table invariants for the logged-in workspace, read from the router the
 * app actually builds — not from web.php's text.
 */
class WorkspaceRoutesTest extends TestCase
{
    private function workspaceRoutes(): array
    {
        return array_values(array_filter(Route::getRoutes()->getRoutes(), function ($r) {
            $uri = $r->uri();
            return $uri === 'review' || str_starts_with($uri, 'review/')
                || str_starts_with($uri, 'admin/');
        }));
    }

    public function test_the_workspace_has_routes(): void
    {
        // ⚠ A route scan that finds nothing passes every assertion below.
        $this->assertGreaterThanOrEqual(10, count($this->workspaceRoutes()));
    }

    public function test_every_workspace_parameter_is_constrained(): void
    {
        // ⚠ An unconstrained {id} swallows every literal path beneath it —
        // /admin/orgs/vocabulary would arrive as id "vocabulary" (web.php).
        foreach ($this->workspaceRoutes() as $r) {
            preg_match_all('/\{(\w+)\??\}/', $r->uri(), $m);
            foreach ($m[1] as $param) {
                $this->assertArrayHasKey($param, $r->wheres,
                    "{$r->uri()} leaves {{$param}} unconstrained");
            }
        }
    }

    public function test_every_workspace_route_runs_the_web_group(): void
    {
        // The web group is what carries CSRF verification and the session.
        foreach ($this->workspaceRoutes() as $r) {
            $this->assertContains('web', $r->gatherMiddleware(),
                "{$r->uri()} is outside the web middleware group");
        }
    }
}
