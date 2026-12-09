<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;

/**
 * Admin controller for internal management views.
 */
class Admin extends Controller
{
    /**
     * Display the ingestion log from the Databook API.
     *
     * @return \Illuminate\View\View
     */
    public function ingestionLog()
    {
        $logs = DatabookAPI::req('/ingestion-log?limit=100');
        // ⚠ req() is `false` on a failed call, which `?? []` passed through to the view's
        // loop: a 500 (review 2026-11-14 L4). The 503 page instead, never "no runs".
        if ($logs === false)
            \App\Custom\Unavailable::abort();

        return view('admin.ingestion_log', [
            'logs' => $logs,
            'pagetitle' => 'Ingestion log', 'metaDescription' => "When each of Databook's New York City datasets was last loaded, and how many rows it brought.", 
        ]);
    }

    /**
     * Display database table statistics as an interactive DataTable.
     *
     * @return \Illuminate\View\View
     */
    public function dataTables()
    {
        $stats = DatabookAPI::reqOCE('/table-stats');
        if ($stats === false)
            \App\Custom\Unavailable::abort();   // never "0 tables" (review 2026-11-14 L4)

        return view('admin.datatables', [
            'tables' => $stats['rows'] ?? [],
            'total_tables' => $stats['total_tables'] ?? 0,
            // Each table's last City file (fetched, SHA-256, download where kept).
            'sources' => \App\Custom\SourceFiles::for(['*']),
            'pagetitle' => 'Database tables', 'metaDescription' => "Every table in Databook's database: its rows, its source dataset and when it was last refreshed.", 
        ]);
    }

    /**
     * Display the data health dashboard showing dataset freshness and unmapped entities.
     *
     * Why: Provides admins a single view to monitor data pipeline health,
     * identify stale datasets, and track unmapped entities needing manual mapping.
     *
     * @return \Illuminate\View\View
     */
    public function dataHealth()
    {
        $health = DatabookAPI::reqOCE('/pipeline/health');

        return view('admin.data_health', [
            'summary' => $health['summary'] ?? [],
            'datasets' => $health['datasets'] ?? [],
            // The check buttons: a signed-in admin only (the page is for anyone signed in).
            'canCheck' => config('identity.enabled')
                && in_array('admin', request()->attributes->get('me')['roles'] ?? [], true),
            'pagetitle' => 'Data Health | Admin',
        ]);
    }
}
