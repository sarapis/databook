<?php

namespace App\Custom;

/**
 * An org's website / Twitter / Facebook as an ABSOLUTE link, or null.
 *
 * ⚠⚠ THE HEADER PRINTED THE STORED VALUE STRAIGHT INTO href. Measured on prod
 * 2026-09-30: 99 of 1,757 filled `wegov_orgs` links have no scheme — 96 websites
 * (`www.UNDC.org`, `nyc.gov/ccrb`), 2 Twitter (`@snpnyc`, `twitter.com/uaw`),
 * 1 Facebook — and a few are not links at all (`170030013`, a group's name).
 * A schemeless href is RELATIVE, so on a deprecated `/organization/{id}` page it
 * resolved to `/organization/www.UNDC.org`; crawlers followed those, and each
 * answered the "briefly unavailable" 503 (23 of 179 requests in 24 hours).
 *
 * The data is left as it is (the directory of record is curated by hand); this
 * only decides what the page links to. Anything it cannot make absolute is null,
 * so the icon is simply not shown — never a link to a guess.
 * test_org_links.py runs this file.
 */
class OrgLinks
{
	/** A bare host (+ optional path): `www.x.org`, `nyc.gov/ccrb`, `x.nyc/`. */
	const HOST = '~^(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}(?:[/?#]\S*)?$~i';

	public static function href(string $field, $value): ?string
	{
		$v = trim((string)$value);
		if ($v === '' || preg_match('~\s~', $v))
			return null;
		if (preg_match('~^https?://~i', $v))
			return $v;
		if ($field === 'twitter' && preg_match('~^@([A-Za-z0-9_]{1,15})$~', $v, $m))
			return 'https://twitter.com/' . $m[1];
		if (preg_match('~^//~', $v))
			return 'https:' . $v;
		if (preg_match(self::HOST, $v))
			return 'https://' . $v;
		return null;
	}
}
