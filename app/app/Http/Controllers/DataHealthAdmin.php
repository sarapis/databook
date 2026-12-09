<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;

/**
 * The Data Health page's (/review/data-health) two check buttons, for a signed-in admin.
 *
 * A PURE PROXY to the api's /admin/pipeline/* (routers/pipeline_admin.py), which
 * verifies the same person again and owns the 409 while a run is going. It sends
 * what every workspace call sends (DatabookAPI::adminReq: this app's credential
 * plus the person's token), never the machine key: the app does not hold it.
 *
 * ⚠ THE LOCK is `workspace:admin` on both routes
 * (test_every_admin_route_is_gated_by_the_admin_grant_in_the_app). 404 while
 * identity is off: the api accepts these only for a verified person.
 */
class DataHealthAdmin extends Controller
{
    /** POST /admin/data-health/check */
    public function checkAll()
    {
        return $this->forward('/admin/pipeline/check');
    }

    /** POST /admin/data-health/check/{table} */
    public function checkOne($table)
    {
        return $this->forward('/admin/pipeline/check/' . rawurlencode((string) $table));
    }

    private function forward(string $uri)
    {
        abort_unless(config('identity.enabled'), 404);
        list($status, $body) = DatabookAPI::adminReq($uri, 'post', []);
        return response()->json($body ?? [], $status ?: 502);
    }
}
