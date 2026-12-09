@extends('layout')

@section('menubar')
    @include('sub.menubar', ['active' => 'about'])
@endsection

@section('content')
<div class="inner_container">
    <div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">

        <div class="db-eyebrow">Admin</div>
        <h1>Database tables</h1>
        <p class="db-page-lead">Every table in the Databook datastore — row counts, size on disk, and last write.</p>

        {{-- Summary stats --}}
        @php
            $totalRows = 0;
            foreach (($tables ?? []) as $t) { $totalRows += (int)($t['row_count'] ?? 0); }
        @endphp
        <div class="db-stat-grid mb-4 mt-4">
            <div class="db-stat is-accent">
                <div class="db-stat-label">Tables</div>
                <div class="db-stat-value">{{ number_format($total_tables ?? count($tables ?? [])) }}</div>
            </div>
            <div class="db-stat">
                <div class="db-stat-label">Total Rows</div>
                <div class="db-stat-value">{{ number_format($totalRows) }}</div>
            </div>
            <div class="db-stat">
                <div class="db-stat-label">On Disk</div>
                <div class="db-stat-value">{{ $total_size ?? '—' }}</div>
            </div>
            <div class="db-stat">
                <div class="db-stat-label">Engine</div>
                <div class="db-stat-value">{{ $engine ?? 'PostgreSQL' }}</div>
            </div>
        </div>

        <div class="db-table-wrap">
            <div class="table-responsive">
                <table id="tablesTable" class="db-table table-striped" style="width:100%">
                    <thead>
                        <tr>
                            <th>Table Name</th>
                            <th class="db-num">Row Count</th>
                            <th class="db-num">Size</th>
                            <th class="db-num">Last Ingested</th>
                            <th>Status</th>
                            <th>Source</th>
                            <th>Last City file</th>
                        </tr>
                    </thead>
                    <tbody>
                        @foreach($tables as $table)
                        <tr>
                            <td>
                                <code>{{ $table['table_name'] }}</code>
                            </td>
                            <td class="db-num" data-order="{{ $table['row_count'] ?? 0 }}">
                                {{ number_format($table['row_count'] ?? 0) }}
                            </td>
                            <td class="db-num" data-order="{{ $table['size_bytes'] ?? 0 }}">
                                {{ $table['size'] ?? 'Unknown' }}
                            </td>
                            <td class="db-num" data-order="{{ $table['last_ingested'] ?? '1970-01-01' }}">
                                @if($table['last_ingested'])
                                    {{ \App\Custom\DateText::dateTime($table['last_ingested']) }}
                                @else
                                    <span class="text-danger">Never</span>
                                @endif
                            </td>
                            <td>
                                @if($table['ingestion_status'] === 'success')
                                    <span class="db-badge db-badge-success"><span class="db-dot"></span>Success</span>
                                @elseif($table['ingestion_status'] === 'failed')
                                    <span class="db-badge db-badge-danger"><span class="db-dot"></span>Failed</span>
                                @elseif($table['ingestion_status'])
                                    <span class="db-badge db-badge-warning"><span class="db-dot"></span>{{ $table['ingestion_status'] }}</span>
                                @else
                                    <span class="db-badge db-badge-neutral">N/A</span>
                                @endif
                            </td>
                            <td>
                                @if($table['source_url'])
                                    <a href="{{ $table['source_url'] }}" target="_blank" class="small">
                                        {{ $table['source_url'] }}
                                    </a>
                                @else
                                    <span class="text-muted">-</span>
                                @endif
                            </td>
                            @php $sf = ($sources ?? [])[strtolower($table['table_name'])] ?? null; @endphp
                            <td class="small" data-order="{{ $sf['fetched_at'] ?? '' }}">
                                @if($sf)
                                    {{ \App\Custom\DateText::date((string) $sf['fetched_at']) }}
                                    <div class="text-muted">SHA-256 <code title="{{ $sf['sha256'] ?? '' }}">{{ substr((string) ($sf['sha256'] ?? ''), 0, 12) }}…</code>
                                    @if(!empty($sf['downloadable'])) &middot; <a href="{{ rtrim(config('services.databook_api.public_url', 'https://api.databook.nyc'), '/') }}/provenance/files/{{ $sf['sha256'] }}">download</a>@endif</div>
                                @elseif($table['source_url'])
                                    {{-- A City dataset whose file has not been hashed yet. --}}
                                    <span class="text-muted">not hashed yet</span>
                                @else
                                    {{-- Built by Databook from other tables, or not loaded from a City file. --}}
                                    <span class="text-muted">no City file recorded</span>
                                @endif
                            </td>
                        </tr>
                        @endforeach
                    </tbody>
                </table>
            </div>
            <div class="db-table-footer">
                <span><i class="bi bi-info-circle me-1"></i>Row counts may be estimates for tables not recently analyzed. Last updated: {{ \App\Custom\DateText::dateTime(now()) }}</span>
            </div>
        </div>

    </div>
</div>

{{-- The site's ONE DataTables (sub/head: 1.10.23) and its design-system pager, plus Buttons for the CSV
     export only. Until 2026-12-01 this page loaded a SECOND DataTables (1.13.7) with its Bootstrap 5 skin:
     every pager button drew twice, a 32px box (our theme on .paginate_button) around Bootstrap's 38px
     .page-link (report 16, "two stacked button sets of different sizes") — test_page_reports.py. --}}
<script src="https://cdn.datatables.net/buttons/1.6.5/js/dataTables.buttons.min.js"></script>
<script src="https://cdn.datatables.net/buttons/1.6.5/js/buttons.html5.min.js"></script>

<script>
$(document).ready(function() {
    $('#tablesTable').DataTable({
        pageLength: -1,  // Show all rows
        lengthMenu: [[25, 50, 100, -1], [25, 50, 100, "All"]],
        order: [[2, 'desc']], // Sort by size descending
        dom: '<"db-table-toolbar"f<"db-spacer">B>rt<"db-table-footer"lip>',
        // The design system's button, not Buttons' own `dt-button` look.
        buttons: {
            dom: {button: {tag: 'button', className: 'db-btn db-btn-outline db-btn-sm'}},
            buttons: [{extend: 'csv', text: '<i class="bi bi-download" aria-hidden="true"></i> Export',
                       titleAttr: 'Download this list of tables as a CSV file'}]
        },
        language: {
            search: "",
            searchPlaceholder: "Filter tables…",
            lengthMenu: "Show _MENU_ tables",
            info: "Showing _START_ to _END_ of _TOTAL_ tables"
        }
    });
});
</script>
@endsection
