<?php

namespace App\Custom;

/**
 * How a City title or name published in capitals (or naively title-cased: "Highways And Sewers
 * Inspector") is shown in a sentence-like line: words capitalised, the small joining words lower
 * case after the first, Roman numerals and common City acronyms kept upper case, and text inside
 * brackets treated the same way. ONE owner, so the pages that show a title agree (design review
 * 2026-12-03, M17 and m15). It changes display only: never compare or key on its output.
 */
class DisplayCase
{
    const SMALL = ['a', 'an', 'and', 'as', 'at', 'by', 'for', 'in', 'of', 'on', 'or', 'the', 'to', 'with', 'vs'];

    const UPPER = ['NYC', 'NY', 'DC', 'EMS', 'EMT', 'HPD', 'DOT', 'DEP', 'DOB', 'DOE', 'DOHMH', 'DSNY', 'FDNY', 'NYPD',
                   'CUNY', 'HRA', 'ACS', 'DCAS', 'MTA', 'NYCHA', 'IT', 'EEO', 'HVAC', 'CDL', 'LLC', 'LLP', 'II',
                   'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X', 'XI', 'XII'];

    public static function title(?string $s): ?string
    {
        if ($s === null || trim($s) === '')
            return $s;
        $first = true;
        // The Civil List cuts long titles at a fixed width ("ASSOCIATE INSPECTOR (HIGHWAYS"): an
        // unclosed bracket is shown as cut, never as the whole title.
        if (substr_count($s, '(') > substr_count($s, ')'))
            $s = rtrim($s) . '…)';
        return preg_replace_callback("/[A-Za-z][A-Za-z']*/", function ($m) use (&$first) {
            $w = $m[0];
            $up = strtoupper($w);
            if (in_array($up, self::UPPER, true)) {
                $first = false;
                return $up;
            }
            $lo = strtolower($w);
            // O'Brien, D'Amico: a one-letter prefix and an apostrophe capitalise both parts.
            $out = !$first && in_array($lo, self::SMALL, true) ? $lo
                : preg_replace_callback("/^([A-Za-z])'([a-z])/", fn ($p) => strtoupper($p[1]) . "'" . strtoupper($p[2]), ucfirst($lo));
            $first = false;
            return $out;
        }, trim($s));
    }

    // ── A NAME or a building's ADDRESS (owner, 2026-12-04). The twin of api/modules/displaycase.py name()/address()
    // and of DBMapShell.ui.name/address (app/public/js/db-map-shell.js): ONE rule in three languages, pinned to one
    // table of cases, app/tests/fixtures/display-case.json (DisplayCaseTest here; test_display_case_twins.py runs
    // the Python and the JS against it and checks the word lists below match the Python's word for word).
    // Display only: never key, compare or search on the result.

    const NAME_ACRONYMS = "ACS ADA AI AIDS ALS AM AT&T BBL BIC BIN BOA BOE BPL BXDA CBO CCHR CCRB CDA CEO CFB CFO CJCC CPA CT CUNY CWA DA DANY DCA DCAS DCP DDC DEI DEP DFTA DGS DHS DJJ DOB DOC DOE DOF DOH DOHMH DOI DOITT DOP DOS DOT DPR DSNY DSS DVS DYCD EDC EEO EEPC EMS EMT EOC FDNY FLSA FM GIS HDA HHC HIV HMH HPD HR HRA HS HUD HVAC I IBM IBO ID II III IIIA IIIB IS IT IV IX JHS KCDA LLC LLP LP LPC M/WBE MA MOCS MOPD MS MTA MWBE NA NJ NM NY NYC NYCHA NYPD NYPL NYS OATH OCB OCME OEM OLR OMB OMLR OTI PA PC PLLC PS PVB QPL SBS SCA TLC TV UFT US USA V VI VII VIII X XI XII YMCA YWCA";
    const NAME_ABBREVIATIONS = "ST=St MR=Mr MRS=Mrs DR=Dr JR=Jr SR=Sr BLVD=Blvd PKWY=Pkwy HWY=Hwy FT=Ft MT=Mt BKLYN=Bklyn CTR=Ctr PL=Pl RD=Rd LN=Ln SQ=Sq PLZ=Plz PK=Pk TPKE=Tpke HTS=Hts FWY=Fwy BCH=Bch XPWY=Xpwy MC=Mc";
    const ADDRESS_WORDS = "CT=Ct GAR=GAR";
    const NAME_SMALL = "a an and as at by de for in of on or the to with";

    const TOKEN = "/[A-Za-z0-9][A-Za-z0-9'#&]*/";
    const RUN1 = "/(?<![A-Za-z0-9])[A-Z0-9][A-Z0-9'#&]*(?:[ \\t&,.\\/()\\-]+[A-Z0-9][A-Z0-9'#&]*)*(?![A-Za-z0-9'#&])/";

    private static ?array $lists = null;

    private static function lists(): array
    {
        if (self::$lists === null) {
            $pairs = function (string $s) {
                $out = [];
                foreach (preg_split('/\s+/', trim($s)) as $p) {
                    [$k, $v] = explode('=', $p, 2);
                    $out[$k] = $v;
                }
                return $out;
            };
            self::$lists = [
                'acr' => array_flip(preg_split('/\s+/', self::NAME_ACRONYMS)),
                'abbr' => $pairs(self::NAME_ABBREVIATIONS),
                'addr' => $pairs(self::ADDRESS_WORDS),
                'small' => array_flip(preg_split('/\s+/', self::NAME_SMALL)),
            ];
        }
        return self::$lists;
    }

    /** A name in capitals ("THE HENDRIK CONDOMINIUM"), in normal case ("The Hendrik Condominium"); text that
     *  already mixes cases is the source's own spelling and is left alone. */
    public static function name(?string $s): ?string
    {
        if ($s === null || $s === '' || $s !== mb_strtoupper($s) || !preg_match('/[A-Z]/', $s))
            return $s;
        return self::cased($s, false);
    }

    /** A street address in normal case: "W 72ND ST" -> "W 72nd St", "121 CENTRAL PARK WEST" -> "121 Central Park
     *  West". Cased whole when in capitals; in mixed text ("909 THIRD AVENUE, New York NY 10022") each run of
     *  capital words holding an ordinary word is cased, so a state and ZIP stay as they are. */
    public static function address(?string $s): ?string
    {
        if ($s === null || $s === '' || !preg_match('/[A-Z]/', $s))
            return $s;
        if ($s === mb_strtoupper($s))
            return self::cased($s, true);
        return preg_replace_callback(self::RUN1, function ($m) {
            preg_match_all(self::TOKEN, $m[0], $t);
            foreach ($t[0] as $w)
                if (self::ordinary($w))
                    return self::cased($m[0], true);
            return $m[0];
        }, $s);
    }

    private static function cased(string $s, bool $address): string
    {
        $first = true;
        return preg_replace_callback(self::TOKEN, function ($m) use (&$first, $address) {
            $out = self::word($m[0], $first, $address);
            if (preg_match('/[A-Z]/', $m[0]))
                $first = false;
            return $out;
        }, $s);
    }

    private static function ordinary(string $w): bool
    {
        $core = rtrim(explode("'", $w, 2)[0], '#');
        return !isset(self::lists()['acr'][$core]) && !preg_match('/\d/', $core) && strlen($core) >= 3
            && preg_match('/[AEIOUY]/', $core);
    }

    private static function word(string $w, bool $first, bool $address): string
    {
        $l = self::lists();
        if (str_contains($w, "'")) {
            [$base, $rest] = explode("'", $w, 2);
            if ($rest === 'S')                                   // a possessive: SUPERVISOR'S, MCDONALD'S
                return self::word($base, $first, $address) . "'s";
            if (strlen($base) === 1 && strlen($rest) > 1 && ctype_alpha($rest))    // O'BRIEN
                return $base . "'" . $rest[0] . strtolower(substr($rest, 1));
        }
        $core = rtrim($w, '#');
        if ($address && isset($l['addr'][$core]))
            return $l['addr'][$core] . substr($w, strlen($core));
        if (isset($l['acr'][$core]) || isset($l['acr'][$w]))
            return $w;
        if (preg_match('/^(\d+)(ST|ND|RD|TH)$/', $w, $m))
            return $m[1] . strtolower($m[2]);
        if (preg_match('/\d/', $w))
            return $w;                                           // 12A, 05624Z0002
        if (isset($l['abbr'][$core]))
            return $l['abbr'][$core] . substr($w, strlen($core));
        if (strlen($core) === 1)
            return $w;                                           // an initial; Avenue A
        if (preg_match('/^MC[A-Z]{2,}$/', $core))
            return 'Mc' . $core[2] . strtolower(substr($core, 3)) . substr($w, strlen($core));
        $letters = preg_replace('/[^A-Z]/', '', $w);
        if ($letters !== '' && !preg_match('/[AEIOUY]/', $letters))
            return $w;                                           // NYPD, DSNY
        $low = strtolower($w);
        if (!$first && isset($l['small'][$low]))
            return $low;
        return ucfirst($low);
    }

    /** A Civil List rate with its unit from its PAY CLASS (App\Custom\PayClass, the one legend):
     *  "$74,580 a year", "$442 a day", "$38 an hour"; a class the legend does not name keeps its code. */
    public static function rate(?float $rate, ?string $payClass): string
    {
        if ($rate === null)
            return '—';
        $how = PayClass::LEGEND[strtoupper(trim((string) $payClass))][2] ?? null;
        $amount = '$' . number_format($rate, $rate < 1000 && floor($rate) != $rate ? 2 : 0);
        return match ($how) {
            'Annual' => "$amount a year",
            'Prorated annual' => "$amount a year, prorated",
            'Day' => "$amount a day",
            'Hourly' => "$amount an hour",
            default => $payClass ? "$amount · pay class " . strtoupper(trim($payClass)) : $amount,
        };
    }
}
