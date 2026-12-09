<?php

namespace App\Custom;

/**
 * The product-family page for a slug, or null when there is none.
 *
 * ⚠ A family without a slug is normal, not an error: a licence product the
 * enrichment has named but `license_family` has not mapped yet (that table is
 * rebuilt monthly) is reported under its raw name with slug ''. route() with an
 * empty slug THROWS, and one such family in a top-8 list took down the whole
 * Digital Services Overview (2026-10-05: "Keefe Commissary Software", one of 107
 * unmapped after PASSPort went live). So every family link goes through here and
 * renders as plain text when there is no page to link to
 * (test_every_family_link_survives_a_family_without_a_slug).
 */
class FamilyLink
{
    public static function href($slug): ?string
    {
        $slug = is_string($slug) ? trim($slug) : '';
        return $slug === '' ? null : route('research.digital-reform.product-family', ['slug' => $slug]);
    }
}
