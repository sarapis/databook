<?php

namespace App\Custom;

/**
 * The master agreement page (/sites/digital-services/master-agreements/{id}): ONE owner
 * of its URL, so every page that names a master agreement links it the same way
 * (2026-10-16). A master's id is matched in any spelling: dashes and case are dropped.
 */
class MasterAgreementPage
{
    /** The id the page is keyed on: MA1-858-20171202597 -> MA185820171202597. */
    public static function key($contractId): string
    {
        return strtoupper(preg_replace('/[^A-Za-z0-9]/', '', (string) $contractId));
    }

    /** True for a master agreement's id (MA…/MMA…), the only ids that have a page. */
    public static function isMaster($contractId): bool
    {
        return (bool) preg_match('/^M?MA\d/', self::key($contractId));
    }

    public static function href($contractId): ?string
    {
        return self::isMaster($contractId)
            ? route('research.digital-reform.agreement', ['id' => self::key($contractId)])
            : null;
    }
}
