<?php

namespace App\Custom;

/**
 * A civil-service title as words, the way its follow is labelled: "POLICE OFFICER (RECURRING NIGHT SHIFT)" ->
 * "Police Officer (Recurring Night Shift)". The app's twin of api/modules/follows._readable (the follow's label):
 * an apostrophe stays inside its word, an acronym or a word with a digit stays upper ("EMS", "DC37", "III"), a short
 * joining word after the first is lower case, and a name already in mixed case is the source's own spelling.
 * The lists are pinned equal to the api's (test_title_readable_twin.py). Used where the Following Find box offers a
 * title (owner, 2026-12-03), so what you follow reads as it will be named.
 */
class TitleName
{
    public const ACRONYMS = [
        'ACS', 'ALS', 'BIC', 'BOA', 'BOE', 'BXDA', 'CCHR', 'CCRB', 'CDA', 'CFB', 'CJCC', 'CUNY', 'CWA', 'DA', 'DANY',
        'DCA', 'DCAS', 'DDC', 'DEP', 'DGS', 'DHS', 'DEI', 'DJJ', 'DOB', 'DOC', 'DOE', 'DOF', 'DOH', 'DOHMH', 'DOI',
        'DOP', 'DOS', 'DOT', 'DSNY', 'DSS', 'DVS', 'DYCD', 'EEO', 'EEPC', 'EMS', 'EMT', 'EOC', 'FDNY', 'FLSA', 'HDA',
        'HHC', 'HMH', 'HPD', 'HR', 'HRA', 'HUD', 'IBO', 'IT', 'KCDA', 'LPC', 'MA', 'MOPD', 'NM', 'NY', 'NYC',
        'NYCHA', 'NYPD', 'OATH', 'OCB', 'OCME', 'OEM', 'OLR', 'OMB', 'OMLR', 'OTI', 'PVB', 'TLC', 'UFT', 'I', 'II',
        'III', 'IIIA', 'IIIB', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X', 'XI', 'XII'];

    public const SMALL = ['a', 'an', 'and', 'as', 'at', 'by', 'for', 'in', 'of', 'on', 'or', 'the', 'to', 'with'];

    public static function readable(string $name): string
    {
        $n = trim($name);
        if ($n === '' || $n !== mb_strtoupper($n) || !preg_match('/[A-Z]/', $n))
            return $n;
        $first = true;
        return preg_replace_callback("/[A-Za-z0-9][A-Za-z0-9']*/", function ($m) use (&$first) {
            $w = $m[0];
            $wasFirst = $first;
            $first = false;
            if (in_array($w, self::ACRONYMS, true) || preg_match('/[0-9]/', $w))
                return $w;
            $low = mb_strtolower($w);
            if (!$wasFirst && in_array($low, self::SMALL, true))
                return $low;
            return mb_strtoupper(mb_substr($low, 0, 1)) . mb_substr($low, 1);
        }, $n);
    }
}
