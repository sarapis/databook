<?php
Namespace App\Custom;

class DatabookAPI
{
	static function req($uri)
	{
		// Short timeout prevents page render hangs when API is under load
		$resp = Curl2::exec(config('apis.fapi_entry') . $uri, 'get', [
			CURLOPT_HTTPHEADER => [
                'Authorization: Bearer ' . config('apis.fapi_key')
            ],
			CURLOPT_TIMEOUT => 5,
			CURLOPT_CONNECTTIMEOUT => 3
		]);
		#echo DB_API_ENTRY . "{$uri}<br/>";
		#echo 'Authorization: Bearer ' . DB_API_KEY . "<br/>";
		#echo $resp;
		$jj = json_decode($resp, true);
		return $jj['rows'] ?? false;
	}

    static function reqOCE($uri, $timeout = 5)
	{
		// Milliseconds, so a fractional limit (the home page's 1.5s) is honoured:
		// CURLOPT_TIMEOUT takes whole seconds.
		$ms = (int) round($timeout * 1000);
		$resp = Curl2::exec(config('apis.fapi_entry') . $uri, 'get', [
			CURLOPT_HTTPHEADER => [
                'Authorization: Bearer ' . config('apis.fapi_key')
            ],
			// ⚠ The whole-second options are set too, and BEFORE the _MS ones:
			// Curl2 appends its defaults (TIMEOUT 600, CONNECTTIMEOUT 30) after
			// these unless the same keys are here, and the last one set wins.
			CURLOPT_TIMEOUT => (int) ceil($ms / 1000),
			CURLOPT_CONNECTTIMEOUT => (int) ceil(min(3000, $ms) / 1000),
			CURLOPT_TIMEOUT_MS => $ms,
			CURLOPT_CONNECTTIMEOUT_MS => min(3000, $ms),
			// Without it, a sub-second timeout can be ignored where libcurl
			// resolves names with signals (the documented TIMEOUT_MS caveat).
			CURLOPT_NOSIGNAL => 1,
		]);
		return json_decode($resp, true) ?? false;
	}

	/**
	 * reqOCE for several uris AT ONCE (curl_multi): the wait is the slowest
	 * call, not the sum. $uris maps any key => uri; returns key => decoded JSON,
	 * or false for a call that failed or timed out (as reqOCE does).
	 */
	static function reqOCEMany(array $uris, $timeout = 5): array
	{
		$ms = (int) round($timeout * 1000);
		$mh = curl_multi_init();
		$handles = [];
		foreach ($uris as $key => $uri) {
			$ch = Curl2::init(config('apis.fapi_entry') . $uri, 'get', [
				CURLOPT_HTTPHEADER => ['Authorization: Bearer ' . config('apis.fapi_key')],
				// As in reqOCE: whole seconds first, so Curl2's defaults
				// (TIMEOUT 600) cannot be appended after the _MS limits.
				CURLOPT_TIMEOUT => (int) ceil($ms / 1000),
				CURLOPT_CONNECTTIMEOUT => (int) ceil(min(3000, $ms) / 1000),
				CURLOPT_TIMEOUT_MS => $ms,
				CURLOPT_CONNECTTIMEOUT_MS => min(3000, $ms),
				CURLOPT_NOSIGNAL => 1,
			]);
			curl_multi_add_handle($mh, $ch);
			$handles[$key] = $ch;
		}
		do {
			$status = curl_multi_exec($mh, $running);
			if ($running)
				curl_multi_select($mh, 0.1);
		} while ($running && $status === CURLM_OK);
		$out = [];
		foreach ($handles as $key => $ch) {
			$body = curl_errno($ch) ? false : curl_multi_getcontent($ch);
			$out[$key] = $body === false || $body === null ? false : (json_decode($body, true) ?? false);
			curl_multi_remove_handle($mh, $ch);
		}
		curl_multi_close($mh);
		return $out;
	}
	
	/**
	 * Call an authenticated /admin/* endpoint SERVER-SIDE and return
	 * [status, decoded-body].
	 *
	 * ⚠ Why the browser never talks to the API directly here: the credential is
	 * a long-lived write-scoped bearer token in this app's .env. Handing it to a
	 * page would publish it to anyone who opens devtools. So the editing UI
	 * posts to Laravel, Laravel calls the API, and the token stays on the server.
	 *
	 * ⚠ Unlike req()/reqOCE() this returns the STATUS as well as the body,
	 * because the whole point of the org-admin endpoints is that they refuse
	 * things — a 409 on an unconfirmed rename and a 400 on an invalid type are
	 * the feature. Collapsing them to false (as req() does) would turn every
	 * refusal into a generic failure and hide the reason from the human.
	 */
	/**
	 * A project site as THIS viewer may see it (PROJECT-SITES-PLAN decisions 38-39): the
	 * machine key plus, when someone is signed in, their token, so the api can include
	 * what only the project's members (or editors) may see. A token the api refuses is
	 * not an error page: the call is repeated as a public viewer, who sees less, never
	 * more. Returns the decoded payload or false, as reqOCE does.
	 */
	static function siteReq($uri, $timeout = 5)
	{
		$token = self::viewerToken();
		if (!$token)
			return self::reqOCE($uri, $timeout);
		// A manager's "View as" (design study 2026-11-21, D1), only on the site's own pages: the
		// api narrows what it returns (never widens it). A failed narrowed read is never retried
		// unnarrowed below: the public fallback (reqOCE) shows less, not more.
		if (preg_match('#^/project-sites/([a-z0-9-]+)#', $uri, $m) && ($as = self::siteViewAs($m[1])))
			$uri .= (str_contains($uri, '?') ? '&' : '?') . 'as=' . $as;
		[$status, $body] = self::adminReq($uri, 'get', null, $timeout);
		if ($status === 200 && is_array($body))
			return $body;
		return self::reqOCE($uri, $timeout);
	}

	// $timeout: seconds for the whole call. 20 for a page's own data; the
	// workspace sidebar's counts pass 3 (App\Custom\WorkspaceNav), because a
	// count must never hold a page up.
	// $raw: the body as the api sent it, undecoded (a file passed on byte for byte: decoding to an
	// array erases {} vs [], as the recorder notes; Identity::downloadData).
	static function adminReq($uri, $method = 'get', $payload = null, $timeout = 20, bool $asViewer = false, bool $raw = false)
	{
		$headers = [
			'Authorization: Bearer ' . config('apis.fapi_key'),
			'Accept: application/json',
		];
		// The signed-in person, proven by the IdP (docs/VOLUNTEER-ANNOTATION-PLAN.md
		// §4.1). The api verifies this token itself and acts as that person, with
		// their grants; the machine key above only says the caller is this app.
		// $asViewer (keyReq): "what may THIS viewer open?", so no token while an admin views as.
		if ($userToken = $asViewer ? self::viewerToken() : self::userToken())
			$headers[] = 'X-Databook-User: ' . $userToken;
		if (!$asViewer || $userToken)
			$headers = array_merge($headers, self::viewAsHeaders());
		$opts = [
			CURLOPT_HTTPHEADER => $headers,
			CURLOPT_TIMEOUT => $timeout,
			CURLOPT_CONNECTTIMEOUT => min(5, $timeout),
			// A 405/409 must come back as itself, not be chased or swallowed.
			CURLOPT_FOLLOWLOCATION => 0,
			CURLOPT_HEADER => 0,
		];
		$ch = Curl2::init(config('apis.fapi_entry') . $uri, $method, $opts, '',
			$payload === null ? '' : json_encode($payload));
		$body = curl_exec($ch);
		$status = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
		if ($body === false)
			return [0, ['detail' => 'the API could not be reached']];
		return [$status, $raw ? $body : json_decode($body, true)];
	}

	/**
	 * A read by a link's KEY (/artifact/{key}, /preview/{key}): the key in a POST body, and the
	 * viewer's token as viewerToken gives it, so while an admin views as someone the read is
	 * the public's, never the admin's (review 2026-11-22 S12: View as showed more than the
	 * person could open).
	 */
	static function keyReq($uri, array $payload, $timeout = 10)
	{
		return self::adminReq($uri, 'post', $payload, $timeout, true);
	}

	/**
	 * What a manager chose to see this site as on its own pages ('member' or 'public'), or
	 * null: kept in the session per project (ProjectSite::viewAs), applied only while the
	 * request is one of the site's pages (/sites/...).
	 */
	static function siteViewAs(string $project): ?string
	{
		if (!app()->bound('request') || !request()->hasSession() || !request()->is('sites/*'))
			return null;
		$as = request()->session()->get('site_view_as.' . $project);
		return in_array($as, ['member', 'public'], true) ? $as : null;
	}

	/** The signed-in person's access token, or null (identity off, signed out). */
	static function userToken(): ?string
	{
		if (!config('identity.enabled') || !app()->bound('session') || !request()->hasSession())
			return null;
		$token = request()->session()->get('identity.access_token');
		return is_string($token) && $token !== '' && !preg_match('/[\r\n]/', $token) ? $token : null;
	}

	/**
	 * The token for a call that asks "what may THIS viewer see?" (a private project
	 * site, a members-only document): the signed-in person's, but none while an admin
	 * views as someone (App\Identity\ViewAs). The api would answer as the ADMIN, who
	 * sees every private site; as the public, the view shows less, never more.
	 */
	static function viewerToken(): ?string
	{
		return \App\Identity\ViewAs::active() ? null : self::userToken();
	}

	/**
	 * While an admin views as someone, every api call says so (`X-Databook-View-As: <the
	 * viewed person's id>`) beside the ADMIN's own token: the api still acts as the admin,
	 * never as the person, and refuses any write (api/main.py, refuse_writes_while_viewing_as). Empty otherwise.
	 */
	static function viewAsHeaders(): array
	{
		if (!app()->bound('request'))
			return [];
		$me = request()->attributes->get('me');
		return !empty($me['viewing_as']) ? ['X-Databook-View-As: ' . (int) $me['id']] : [];
	}

	static function url($uri)
	{
		return config('apis.fapi_public_entry') . $uri;
	}
}