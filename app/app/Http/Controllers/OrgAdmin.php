<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use Illuminate\Http\Request;

/**
 * The org register's editing UI — Phase 5's second half.
 *
 * A PURE CONSUMER of /admin/orgs (api/routers/org_admin.py). Every invariant —
 * the type vocabulary, the rename confirmation, cycle rejection,
 * retirement-not-deletion, unknown-field rejection — is enforced by the API and
 * deliberately NOT re-implemented here. This layer's job is to surface the
 * refusals in a form a human can act on.
 *
 * ⚠ That split is the point. Re-checking a rule here would mean two copies that
 * can disagree, and the API's copy is the one that also governs curl and bulk
 * scripts. So when the API answers 409 "needs confirm_rename", this page shows
 * the reason and the blast radius and offers the confirmation — it does not
 * decide for itself whether a rename is safe.
 *
 * WHERE (owner, 2026-11-24; docs/WORKSPACE-REGROUP-PLAN.md §4): a members-only page of the
 * Databook Ops site, /sites/ops/org-register. Ops Members READ it, its Managers / Project
 * admins and admins WRITE it: the routes' `project-member:ops[,manager]` and the api's
 * org_admin READ / WRITE, the same people. /admin/orgs* 301 here.
 *
 * ⚠⚠ AUTHENTICATION IS NOT IN THIS FILE, AND THAT IS A DELIBERATE, DOCUMENTED
 * CHOICE. The Laravel app has no user system: everything under /about/* is
 * public by design, and there is no session, guard or middleware to hang an
 * editor role on. Since 2026-10-01 the gate is the signed-in person's admin
 * grant (workspace:admin on every route), and the api checks it again on every
 * write (org_admin.gate). It stays in the app, not at Cloudflare: the origin
 * answers direct connections (task dda13bf3). If that gate is ever removed, this
 * becomes an unauthenticated write surface onto the register — the Phase 0
 * finding, repeated.
 */
class OrgAdmin extends Controller
{
	/** Searchable list of orgs to edit. */
	public function index(Request $request)
	{
		$q = trim($request->textQuery('q', ''));
		// The directory endpoint already excludes retired rows and is cached by
		// the browser; filtering client-side keeps this page dependency-free.
		$orgs = DatabookAPI::req('/get/orgs/all') ?: [];
		// Embedded rather than fetched: one fewer request, one fewer failure
		// mode, and the page still cannot invent a type.
		list($vstatus, $vocab) = DatabookAPI::adminReq('/admin/orgs/vocabulary');

		// The register's recent edits (its audit log); null when unread, and the page shows none.
		list($astatus, $audit) = DatabookAPI::adminReq('/admin/orgs/audit?limit=50');

		return view('maintenance.org-register.index', [
			'orgs' => $orgs,
			'types' => ($vstatus === 200 ? ($vocab['types'] ?? []) : []),
			'q' => $q,
			'editor' => $request->attributes->get('me')['name'] ?? $this->actor($request),
			'canEdit' => self::canEdit($request),
			'recent' => $astatus === 200 ? ($audit['audit'] ?? null) : null,
			'pagetitle' => 'Org register | Databook Ops',
		]);
	}

	/** The edit form for one org. */
	public function edit(Request $request, $id)
	{
		list($status, $body) = DatabookAPI::adminReq('/admin/orgs/' . (int)$id);
		if ($status === 404)
			abort(404);
		if ($status !== 200)
			return view('workspace.unavailable', [
				'status' => $status,
				'detail' => $body['detail'] ?? null,
				'pagetitle' => 'Org register | Databook Ops',
				'section' => 'orgs',
				'surface' => 'Org register',
				'headline' => 'The register could not be read',
				'endpoint' => '/admin/orgs',
				'backHref' => route('maintenance.org-register'),
				'backLabel' => 'Back to the register',
			]);

		list($vstatus, $vocab) = DatabookAPI::adminReq('/admin/orgs/vocabulary');

		return view('maintenance.org-register.edit', [
			'org' => $body['org'] ?? [],
			'audit' => $body['audit'] ?? [],
			'aliases' => $body['aliases'] ?? [],
			'renameImpact' => $body['rename_impact'] ?? [],
			'editableFields' => $body['editable_fields'] ?? [],
			'types' => ($vstatus === 200 ? ($vocab['types'] ?? []) : []),
			'orgs' => DatabookAPI::req('/get/orgs/all') ?: [],
			'editor' => $request->attributes->get('me')['name'] ?? $this->actor($request),
			'canEdit' => self::canEdit($request),
			'pagetitle' => ($body['org']['name'] ?? 'Org') . ' | Org register',
		]);
	}

	/** Whether this person may WRITE the register (the write routes and the api decide again). */
	private static function canEdit(Request $request): bool
	{
		return \App\Custom\WorkspaceProjects::manager($request->attributes->get('me'), \App\Custom\ProjectSites::OPS);
	}

	/** Roll back one field edit from the audit log (the api refuses one a later edit overwrote). */
	public function revert(Request $request, $id, $audit)
	{
		return $this->proxy('/admin/orgs/' . (int)$id . '/audit/' . (int)$audit . '/revert', 'post', $request);
	}

	/**
	 * Proxy a mutation to the API and hand the verdict back as JSON.
	 *
	 * The page's JS renders whatever comes back, including the refusals — a 409
	 * carries the reason and the contract count, and the human decides.
	 */
	public function save(Request $request, $id)
	{
		return $this->proxy('/admin/orgs/' . (int)$id, 'patch', $request);
	}

	public function create(Request $request)
	{
		return $this->proxy('/admin/orgs', 'post', $request);
	}

	public function retire(Request $request, $id)
	{
		return $this->proxy('/admin/orgs/' . (int)$id . '/retire', 'post', $request);
	}

	public function unretire(Request $request, $id)
	{
		return $this->proxy('/admin/orgs/' . (int)$id . '/unretire', 'post', $request);
	}

	public function addAlias(Request $request, $id)
	{
		return $this->proxy('/admin/orgs/' . (int)$id . '/aliases', 'post', $request);
	}

	public function removeAlias(Request $request, $id)
	{
		return $this->proxy('/admin/orgs/' . (int)$id . '/aliases/remove', 'post', $request);
	}

	private function proxy($uri, $method, Request $request)
	{
		$payload = $request->json()->all();
		if (!is_array($payload) || !$payload)
			$payload = $request->except(['_token']);
		// ⚠ The payload is passed THROUGH, not whitelisted here. The API rejects
		// unknown fields with a 400 that names them; re-filtering would silently
		// drop a typo instead, which is the failure mode the API's rule exists
		// to prevent.
		//
		// ⚠ ONE KEY IS OVERWRITTEN, NEVER PASSED THROUGH: `actor`. It becomes the
		// audit trail's record of who edited, so it comes only from the gate's
		// verified credential. A browser-sent `actor` is discarded, and with no
		// gate identity (local dev) the key is removed so the API falls back to
		// the token's user rather than trusting the page.
		unset($payload['actor']);
		if ($actor = $this->actor($request))
			$payload['actor'] = $actor;
		list($status, $body) = DatabookAPI::adminReq($uri, $method, $payload);
		return response()->json($body ?? [], $status ?: 502);
	}

	/**
	 * Who is editing, per the origin's basic-auth gate.
	 *
	 * ⚠ This value is SENT to the API (see proxy()) and becomes the durable
	 * audit record — it used to be only a label on screen while the API recorded
	 * the service token's user, so every edit read as `devin`. It is not an
	 * authorization decision; nginx already made that. It must come from the
	 * server var nginx sets from the verified credential, never from input.
	 */
	private function actor(Request $request)
	{
		// Identity on: the api takes the editor from the forwarded token
		// (org_admin.gate) and records `person:<id>`; no name is sent beside it.
		if (config('identity.enabled'))
			return null;
		return $request->server('PHP_AUTH_USER')
			?: $request->server('REMOTE_USER')
			?: null;
	}
}
