{{-- ============================================================
     THE FINANCES CHARTS: one script for every chart in the section. Each band emits
     <canvas data-fin-chart='{labels, series:[{label, data, color, type?, axis?}]}'>
     straight from its API payload (no view computes a figure), and this draws them.
     Include once per page, after the bands.
     ============================================================ --}}
@include('sub.chartjs')
@once
<script>
document.addEventListener('DOMContentLoaded', function () {
    if (!window.Chart || !window.DBChart) return;
    DBChart.apply(Chart);
    var colours = { navy: DBChart.navy, accent: DBChart.accent, soft: DBChart.navySoft || 'rgba(22,46,81,0.35)', grey: '#8a94a6' };
    document.querySelectorAll('canvas[data-fin-chart]').forEach(function (el) {
        var spec;
        try { spec = JSON.parse(el.getAttribute('data-fin-chart')); } catch (e) { return; }
        if (!spec || !spec.labels || !spec.labels.length) return;
        var money = spec.money !== false;
        var hasRight = spec.series.some(function (s) { return s.axis === 'right'; });
        // `fine`: three significant figures on the money axis ("$1.52M"), for a small
        // agency whose axis would otherwise read "$1M" on every line.
        var fine = function (v) { return '$' + new Intl.NumberFormat('en-US', { notation: 'compact', maximumSignificantDigits: 3 }).format(v); };
        var scales = {
            y: { beginAtZero: spec.zero !== false, grid: { color: DBChart.grid }, ticks: money ? { callback: spec.fine ? fine : DBChart.money } : {} },
            x: { grid: { display: false } }
        };
        if (hasRight) scales.y2 = { position: 'right', beginAtZero: true, grid: { display: false } };
        new Chart(el, {
            type: spec.type || 'bar',
            data: {
                labels: spec.labels,
                datasets: spec.series.map(function (s) {
                    var c = colours[s.color] || colours.navy;
                    return { type: s.type || spec.type || 'bar', label: s.label, data: s.data,
                             backgroundColor: c, borderColor: c, borderRadius: 3, tension: 0,
                             borderDash: s.dash ? [5, 4] : undefined,
                             yAxisID: s.axis === 'right' ? 'y2' : 'y' };
                })
            },
            options: {
                responsive: true, maintainAspectRatio: false,
                plugins: { legend: { display: spec.series.length > 1, position: 'bottom' },
                    tooltip: { callbacks: { label: function (c) {
                        var v = c.raw; var s = spec.series[c.datasetIndex];
                        return c.dataset.label + ': ' + ((money && s.axis !== 'right') ? '$' + Number(v).toLocaleString() : Number(v).toLocaleString());
                    } } } },
                scales: scales
            }
        });
    });
});
</script>
@endonce
