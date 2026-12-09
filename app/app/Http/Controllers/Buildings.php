<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;

/**
 * Building profiles: map convergence Phase 2 (docs/MAP-CONVERGENCE-PLAN.md).
 *
 * The api assembles the whole payload (routers/buildings.py): the map's PLUTO and
 * building footprints, NYCDB's housing datasets and owner records, the zoned
 * schools. Each part degrades on its own, so this controller only distinguishes
 * "the lot data could not be read" (the page says so) from "no such building"
 * (404). A BIN is 7 digits; the route constrains it.
 */
class Buildings extends Controller
{
    public function show($bin)
    {
        $b = DatabookAPI::reqOCE('/get/building/' . $bin, 20);
        // ⚠ reqOCE returns false on a failed call; that is "unavailable", not "missing".
        if (is_array($b) && ($b['available'] ?? false) && !($b['found'] ?? false)) {
            abort(404);
        }
        $available = is_array($b) && ($b['available'] ?? false);
        $title = $available ? \App\Custom\PlaceLabel::label($b['address'] ?? null, $bin) : 'Building ' . $bin;
        // No breadcrumbs (owner, 2026-11-12): a building is not a page under Districts, and
        // the page's own head and links say where it sits. The owner page is its sibling.
        return view('building', [
            'pagetitle' => $title . ' · Building',
            'bin' => $bin,
            'b' => $available ? $b : null,
            'unavailableReason' => is_array($b) ? ($b['reason'] ?? null) : null,
        ]);
    }

    /**
     * An owner's portfolio (the map's /owner/{bbl}), by the BBL of any building in it:
     * api2 exposes a portfolio only through one of its buildings. Buildings linked by
     * their OWNERS' registration contacts; who manages them is management() (owner, 2026-12-04).
     */
    public function owner($bbl)
    {
        return $this->portfolioPage($bbl, 'owner');
    }

    /**
     * A managing agent's portfolio (/manager/{bbl}): the buildings whose HPD registrations name
     * the same managing agent, by the BBL of any of them. 404 when api2 has none for the lot,
     * including an api2 that has no management portfolios yet.
     */
    public function management($bbl)
    {
        return $this->portfolioPage($bbl, 'management');
    }

    private function portfolioPage($bbl, string $kind)
    {
        $mgmt = $kind === 'management';
        $o = DatabookAPI::reqOCE(($mgmt ? '/get/management/' : '/get/owner/') . $bbl, 25);
        if (is_array($o) && ($o['available'] ?? false) && !($o['found'] ?? false)) {
            abort(404);
        }
        $available = is_array($o) && ($o['available'] ?? false);
        // the name in normal case, as /my/places shows it (owner, 2026-12-04; DisplayCase::name, display only)
        $name = !$available ? null : \App\Custom\DisplayCase::name($mgmt
            ? ($o['manager']['name'] ?? null)
            : (($o['landlord']['corp'] ?? null) ?: ($o['landlord']['head_officer'] ?? null)));
        $label = $mgmt ? 'Management portfolio' : 'Owner portfolio';
        return view('owner', [
            'pagetitle' => ($name ?: ($mgmt ? 'Managing agent' : 'Owner')) . ' · ' . $label,
            'bbl' => $bbl,
            'kind' => $kind,
            'o' => $available ? $o : null,
            'ownerName' => $name,
            'unavailableReason' => is_array($o) ? ($o['reason'] ?? null) : null,
        ]);
    }

    /**
     * The owner page's 24-month trend, fetched by the page after it renders: api2
     * answers timeline calls about one at a time, so building it inline held the page
     * at ~3 s for a 25-building portfolio (measured 2026-10-02). Same-origin JSON.
     */
    public function ownerTrend($bbl)
    {
        $r = DatabookAPI::reqOCE('/get/owner/' . $bbl . '/trend', 30);
        return response()->json(is_array($r) ? $r : ['available' => false, 'reason' => 'NYCDB did not answer']);
    }

    /** The management page's trend, as the owner page's. */
    public function managementTrend($bbl)
    {
        $r = DatabookAPI::reqOCE('/get/management/' . $bbl . '/trend', 30);
        return response()->json(is_array($r) ? $r : ['available' => false, 'reason' => 'NYCDB did not answer']);
    }

    /** Every row of one housing dataset ("Load all"), same-origin JSON. */
    public function records($bin, $table)
    {
        $r = DatabookAPI::reqOCE('/get/building/' . $bin . '/records/' . $table, 30);
        return response()->json(is_array($r) ? $r : ['available' => false, 'reason' => 'NYCDB did not answer']);
    }
}
