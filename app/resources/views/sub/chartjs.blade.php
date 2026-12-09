{{-- Chart.js 4: ONE pinned version for every page that draws a v4 chart (db-charts.js themes
     them). Pages loaded it themselves, 13 from the UNPINNED npm/chart.js (whatever jsDelivr
     served that day: 4.6.1 on 2026-10-23) and 12 from 4.4.1. @once: a page and a partial it
     includes (procurement/partials/agency_body) cannot load it twice. The legacy views on
     Chart.js 3.8.0 are FrontendLibrariesTest's allowlist: v3 to v4 has breaking changes. --}}
@once
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.6.1/dist/chart.umd.min.js"></script>
@endonce
