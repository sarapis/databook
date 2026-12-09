<?php

namespace Tests\Feature;

use Tests\TestCase;

/**
 * The org register and Security analysis became pages of the Databook Ops site (owner,
 * 2026-11-24; docs/WORKSPACE-REGROUP-PLAN.md §4). Who opens them is SecurityAdminTest's and
 * ReviewGateTest's; this pins what CI's empty stack observes (scripts/frontend-smoke-baseline.tsv).
 */
class OpsPagesMoveTest extends TestCase
{
    public function test_with_identity_off_the_moved_pages_are_refused(): void
    {
        config(['identity.enabled' => false, 'apis.fapi_entry' => 'http://127.0.0.1:9']);   // the api refuses
        foreach (['/sites/ops/org-register', '/sites/ops/security', '/sites/ops/org-register/170100340', '/sites/ops/security/170100340'] as $url)
            $this->assertSame(403, $this->get($url)->status(), $url);
        // their old addresses: a 301 whoever asks, no page
        $this->get('/admin/orgs')->assertStatus(301)->assertRedirect(route('maintenance.org-register'));
        $this->get('/admin/security')->assertStatus(301)->assertRedirect(route('maintenance.security'));
    }
}
