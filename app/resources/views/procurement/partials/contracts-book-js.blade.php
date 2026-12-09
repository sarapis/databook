{{-- The whole-book charts' JS (see contracts-book). Include inside a
     DOMContentLoaded handler, AFTER slice-pies-js, with DBChart applied. --}}
    // ---- Committed money by start year ---------------------------------
    // ⚠⚠ TWO DATASETS, BOTH COMMITTED MONEY (still running / already ended).
    // The year's master-agreement CEILING is carried in the tooltip and is
    // deliberately NOT a dataset: stacking it would draw undrawn headroom as
    // spend (#294). Do not "complete" this chart by adding it as a third bar.
    // ⚠ Read from the payload key, not a variable the markup partial computed —
    // an included view renders in its own scope, so nothing it defines comes back.
    const abyData = @json($awardByStartYear['years'] ?? []);
    const abyCurrent = @json($awardByStartYear['current_year'] ?? '');
    if (abyData.length && document.getElementById('digitalStartYearChart')) {
        const musd = (v) => '$' + (Number(v) / 1000000).toLocaleString(undefined, { maximumFractionDigits: 1 }) + 'M';
        new Chart(document.getElementById('digitalStartYearChart'), {
            type: 'bar',
            data: {
                labels: abyData.map(d => d.year + (d.year === abyCurrent ? ' (partial)' : '')),
                datasets: [
                    { label: 'Committed - still running', data: abyData.map(d => d.committed_active),
                      backgroundColor: DBChart.navy, borderRadius: 4, stack: 'committed' },
                    // A muted tone for ended money: it is real money, but it is
                    // history, and the eye should land on the live book first.
                    { label: 'Committed - already ended', data: abyData.map(d => d.committed_ended),
                      backgroundColor: DBChart.palette[3] || '#9aa5b1', borderRadius: 4, stack: 'committed' }
                ]
            },
            options: {
                responsive: true, maintainAspectRatio: false,
                scales: { x: { stacked: true }, y: { stacked: true,
                          ticks: { callback: (val) => '$' + (val / 1000000).toFixed(0) + 'M' } } },
                plugins: {
                    legend: { position: 'bottom', labels: { boxWidth: 12, padding: 10, font: { size: 11 } } },
                    tooltip: { callbacks: {
                        label: (c) => c.dataset.label + ': ' + musd(c.parsed.y),
                        // ⚠ The ceiling appears HERE, labelled as a ceiling, never
                        // added to the committed figures above it.
                        afterBody: (items) => {
                            const d = abyData[items[0].dataIndex]; if (!d) { return ''; }
                            const out = [d.contracts + ' contracts (' + d.active_contracts +
                                         ' still running, ' + d.ended_contracts + ' ended)'];
                            if (Number(d.ceiling) > 0) {
                                out.push('Master agreement registered amount, not included above: ' +
                                         musd(d.ceiling) + ' across ' + d.master_contracts +
                                         (d.master_contracts === 1 ? ' agreement' : ' agreements'));
                            }
                            return out;
                        }
                    } }
                }
            }
        });
    }
    // Contracts: committed value by agency. The endpoint serves EVERY agency and
    // `_slices` folds all of them past the fifth into the named remainder.
    const ovAgencyBlock = @json($ovAgencySlices ?? null);
    ovPie('ovAgencyChart', ovAgencyBlock);
    // An agency slice draws when its contracts end instead (see contracts-book).
    const ovExp = @json($charts['expiring'] ?? null);
    if (ovExp && (ovExp.values || []).length && document.getElementById('ovExpiringYearChart')) {
        new Chart(document.getElementById('ovExpiringYearChart'), {
            type: 'bar',
            data: { labels: ovExp.labels, datasets: [{ label: 'Value expiring', data: ovExp.values,
                    backgroundColor: DBChart.navy, borderRadius: 4 }] },
            options: { responsive: true, maintainAspectRatio: false,
                scales: { y: { ticks: { callback: (v) => '$' + (v / 1000000).toFixed(0) + 'M' } } },
                plugins: { legend: { display: false },
                    tooltip: { callbacks: { label: (c) => '$' + (c.parsed.y / 1000000).toLocaleString(undefined, { maximumFractionDigits: 1 }) + 'M expiring' } } } }
        });
    }
    ovPie('ovTypeChart',        @json($ovTypeSlices ?? null));
