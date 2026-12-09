<?php

namespace App\Custom;

/**
 * Links the whole site shares, so each has ONE owner.
 *
 * ⚠ A class CONSTANT, not config(): the dataset descriptions that use it are
 * property defaults (OrgsDatasets::$dd and friends), and PHP allows only
 * constant expressions there. Blade reads it as \App\Custom\SiteLinks::CONTACT_URL.
 */
class SiteLinks
{
    /**
     * The Contact Us page: a Notion page embedding the site's Airtable contact
     * form. ⚠ Replaced https://wegov.nyc/contact, which returns 404 (2026-09-24)
     * and was still linked from three dataset descriptions.
     */
    const CONTACT_URL = 'https://wegovnyc.notion.site/Contact-Us-54b075fa86ec47ebae48dae1595afc2c';
}
