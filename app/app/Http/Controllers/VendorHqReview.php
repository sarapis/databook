<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Cache;

/**
 * /admin/vendor-hq: where a Digital Services vendor is headquartered, decided by
 * a person holding the `vendor-review` grant (admin covers it).
 *
 * A PURE CONSUMER of /admin/vendor-hq on the api (api/routers/vendor_hq_review.py),
 * exactly as OrgAdmin is of /admin/orgs: the queue's flagging rule, the state and
 * country vocabulary and every validation live in the api (modules/vendorhq.py)
 * and are deliberately NOT re-implemented here. This layer renders the evidence
 * and surfaces the api's refusals.
 *
 * ⚠ THE LOCK is the `workspace:vendor-review` middleware on every route
 * (RequireWorkspaceRole; api/tests/test_org_admin.py
 * test_every_admin_route_is_gated_by_the_admin_grant_in_the_app), and the api
 * checks the same grant again on every call (org_admin.gate).
 */
class VendorHqReview extends Controller
{
	/** GET /admin/vendor-hq */
	public function index(Request $request)
	{
		list($status, $body) = DatabookAPI::adminReq('/admin/vendor-hq');
		if ($status !== 200)
			return response()->view('workspace.unavailable', [
				'status' => $status,
				'detail' => $body['detail'] ?? null,
				'personal' => $status === 403 && config('identity.enabled'),
				'pagetitle' => 'Vendor HQ review | Admin',
				'section' => 'vendor-hq',
				'surface' => 'Vendor HQ review',
				'headline' => 'The vendor HQ queue could not be read',
				'endpoint' => '/admin/vendor-hq',
				'backHref' => route('admin.vendor-hq'),
				'backLabel' => 'Try again',
			], $status === 403 ? 403 : 503);

		return view('admin.vendor-hq', [
			'available' => (bool)($body['available'] ?? false),
			'queue' => $body['queue'] ?? [],
			'curated' => $body['curated'] ?? [],
			'decided' => $body['decided'] ?? [],
			'vocab' => $body['vocabulary'] ?? ['states' => [], 'countries' => [], 'decisions' => []],
			'vendorCount' => (int)($body['vendors'] ?? 0),
			'deciders' => $this->deciders($body['decided'] ?? []),
			'pagetitle' => 'Vendor HQ review | Admin',
		]);
	}

	/**
	 * POST /admin/vendor-hq/{key}/decision — proxy to the api, then forget the
	 * Vendors page's cached map so the decision shows on its next view.
	 */
	public function decide(Request $request, $key)
	{
		$payload = $request->json()->all();
		if (!is_array($payload) || !$payload)
			$payload = $request->except(['_token']);
		// ⚠ `actor` is the audit record, so it never comes from the browser: the
		// same rule as OrgAdmin::proxy. With identity on the api takes the person
		// from the forwarded token; off, the gate's verified credential.
		unset($payload['actor']);
		if (!config('identity.enabled')) {
			$actor = $request->server('PHP_AUTH_USER') ?: $request->server('REMOTE_USER') ?: null;
			if ($actor)
				$payload['actor'] = $actor;
		}
		list($status, $body) = DatabookAPI::adminReq('/admin/vendor-hq/' . rawurlencode((string)$key) . '/decision',
			'post', $payload);
		if ($status === 200) {
			Cache::forget(ProcurementController::VENDOR_LOCATIONS_CACHE_KEY);
			\App\Custom\WorkspaceNav::forget($request->attributes->get('me'));   // the sidebar's queue count
		}
		return response()->json($body ?? [], $status ?: 502);
	}

	/** Display names for the `decided_by` values (`person:<id>` with identity on). */
	private function deciders(array $decided): array
	{
		$actors = [];
		foreach ($decided as $d)
			if (!empty($d['review']['decided_by']))
				$actors[] = $d['review']['decided_by'];
		if (!$actors || !config('identity.enabled'))
			return array_combine($actors, $actors) ?: [];
		try {
			return app(\App\Identity\People::class)->actorNames($actors);
		} catch (\Throwable $e) {
			return array_combine($actors, $actors);
		}
	}
}
