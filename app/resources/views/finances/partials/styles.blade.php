{{-- The Finances section's layout rules: tokens only (no colour literal, test_css_palette). --}}
@once
<style>
    .fin-band { padding: var(--db-space-5) 0 var(--db-space-4); border-top: 1px solid var(--db-border); }
    .fin-band:first-of-type { border-top: 0; padding-top: var(--db-space-2); }
    .fin-band-head { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--db-space-3);
                     flex-wrap: wrap; margin-bottom: var(--db-space-3); }
    .fin-band-title { margin: 0 0 var(--db-space-1); }
    .fin-band-lead { margin: 0; color: var(--db-text-muted); max-width: 62ch; }
    .fin-book-h { font-size: var(--db-text-md); margin: var(--db-space-3) 0 var(--db-space-2); }
    .fin-book-src { font-weight: var(--db-weight-normal); color: var(--db-text-muted); font-size: var(--db-text-sm); }
    .fin-stage-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
    @media (max-width: 720px) { .fin-stage-grid { grid-template-columns: 1fr; } }
    .fin-note { font-size: var(--db-text-sm); color: var(--db-text-muted); margin: var(--db-space-2) 0 0; }
    .fin-fold { background: none; border: 0; padding: 0; font: inherit; color: var(--db-link, inherit); cursor: pointer; }
    .fin-fold .bi { display: inline-block; transition: transform .15s; }
    .fin-fold[aria-expanded="true"] .bi { transform: rotate(90deg); }
    .fin-chart-note { padding: 0 var(--db-space-3) var(--db-space-2); }
    .fin-elsewhere { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: var(--db-space-3); }
    .fin-elsewhere a { text-decoration: none; }
    .fin-year { display: flex; align-items: center; gap: var(--db-space-2); flex-wrap: wrap; margin-bottom: var(--db-space-3); }
    .fin-year h2 { margin: 0; }
    .fin-table-wrap { overflow-x: auto; }
    .fin-num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
</style>
@endonce
