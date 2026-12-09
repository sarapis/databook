/* Databook data artifacts: a table the chat's lookups returned, drawn from its DATA
 * (design study 2026-11-21, A2). Moved unchanged from js/ask.js so the chat and the
 * artifact pages draw a table, its chart and its CSV the same way.
 *
 * ⚠ Built with textContent only; a link is drawn only to https://databook.nyc/. Nothing
 * in a table is the model's writing (agent/artifacts.py checked it before it got here).
 *
 *   window.DBArtifact.drawTable(t)  -> an element (tiles, chart, sortable table, footer)
 *   window.DBArtifact.toCsv(t)      -> the table as CSV text (formula cells defused)
 *   <x-db.artifact :table="$t" />   -> a JSON data block this file draws on load
 *                                      (no inline script: fit for a strict CSP page)
 */
(function () {
    'use strict';
    var SITE = 'https://databook.nyc/';

    function el(tag, cls, text) {
        var e = document.createElement(tag);
        if (cls) e.className = cls;
        if (text != null) e.textContent = text;
        return e;
    }

    function num(n) { return Number(n).toLocaleString('en-US'); }
    function safeUrl(u) { return typeof u === 'string' && u.indexOf(SITE) === 0 ? u : ''; }
    function cellText(row, c) {
        var t = row[c.key + '__text'];
        if (typeof t === 'string' && t !== '') return t;
        var v = row[c.key];
        return v == null ? '' : String(v);
    }

    // ── charts (2026-10-06): drawn from the table's own rows, ONE value column (the
    // tool names it, agent artifacts.py checks it). Never two money columns stacked or
    // added; a value is shown as the tool's own text. The table below is the full view.
    var BARS_SHOWN = 10;
    function drawChart(t) {
        var c = t.chart, cols = {};
        (t.columns || []).forEach(function (col) { cols[col.key] = col; });
        if (!c || !cols[c.label] || !cols[c.value]) return null;
        var pts = (t.rows || []).map(function (row) {
            return {label: cellText(row, cols[c.label]), value: row[c.value], text: cellText(row, cols[c.value]),
                    hl: !!row._highlight};
        }).filter(function (p) { return typeof p.value === 'number' && p.value > 0; });
        if (pts.length < 2) return null;              // one bar says nothing a tile does not
        var fig = el('figure', 'db-ask-chart db-ask-chart--' + c.kind);
        var what = cols[c.value].label;
        if (c.kind === 'bar') {
            pts.sort(function (a, b) { return b.value - a.value; });
            pts.forEach(function (p, i) { p.rank = i + 1; });
            var shown = pts.slice(0, BARS_SHOWN), max = shown[0].value;
            // The row the question named is always drawn: below the top ones, with its rank.
            var extra = pts.slice(BARS_SHOWN).filter(function (p) { return p.hl; });
            fig.appendChild(el('figcaption', null, what + (pts.length > shown.length
                ? ': the largest ' + shown.length + ' of ' + num(pts.length) : ', largest first')));
            var list = el('ol', 'db-ask-bars');
            shown.forEach(function (p) {
                var li = el('li', 'db-ask-bar' + (p.hl ? ' is-highlight' : ''));
                li.title = p.label + ': ' + p.text;
                li.appendChild(el('span', 'db-ask-bar-label', p.label));
                var track = el('span', 'db-ask-bar-track');
                track.setAttribute('aria-hidden', 'true');
                var fill = el('span', 'db-ask-bar-fill');
                fill.style.width = Math.max(1, 100 * p.value / max).toFixed(1) + '%';
                track.appendChild(fill);
                li.appendChild(track);
                li.appendChild(el('span', 'db-ask-bar-value', p.text));
                list.appendChild(li);
            });
            extra.forEach(function (p) {
                var li = el('li', 'db-ask-bar is-highlight is-extra');
                li.title = p.label + ': ' + p.text + ' (number ' + p.rank + ' of ' + pts.length + ')';
                li.appendChild(el('span', 'db-ask-bar-label', p.rank + '. ' + p.label));
                var track = el('span', 'db-ask-bar-track');
                track.setAttribute('aria-hidden', 'true');
                var fill = el('span', 'db-ask-bar-fill');
                fill.style.width = Math.max(1, 100 * p.value / max).toFixed(1) + '%';
                track.appendChild(fill);
                li.appendChild(track);
                li.appendChild(el('span', 'db-ask-bar-value', p.text));
                list.appendChild(li);
            });
            fig.appendChild(list);
        } else {
            var top = pts.reduce(function (a, b) { return b.value > a.value ? b : a; }), last = pts[pts.length - 1];
            fig.appendChild(el('figcaption', null, what + ', by ' + cols[c.label].label.toLowerCase()));
            var row = el('div', 'db-ask-cols');
            row.setAttribute('role', 'list');
            var peak = top.value;
            pts.forEach(function (p) {
                var col = el('div', 'db-ask-col' + (p.hl ? ' is-highlight' : ''));
                col.setAttribute('role', 'listitem');
                col.setAttribute('aria-label', p.label + ': ' + p.text);
                col.title = p.label + ': ' + p.text;
                // Direct labels only where they say something: the peak and the latest.
                var lab = el('span', 'db-ask-col-value', (p === top || p === last) ? p.text : '');
                lab.setAttribute('aria-hidden', 'true');
                var bar = el('span', 'db-ask-col-bar');
                bar.style.height = Math.max(1, 100 * p.value / peak).toFixed(1) + '%';
                var tick = el('span', 'db-ask-col-label', String(p.label).replace(/^FY\d{2}(\d{2})$/, "FY'$1"));
                tick.setAttribute('aria-hidden', 'true');
                col.appendChild(lab); col.appendChild(bar); col.appendChild(tick);
                row.appendChild(col);
            });
            fig.appendChild(row);
        }
        return fig;
    }

    function drawTable(t) {
        var body = el('div', 'db-ask-art-body');
        if (t.tiles && t.tiles.length) {
            var tiles = el('dl', 'db-ask-art-tiles');
            t.tiles.forEach(function (x) {
                var d = el('div', 'db-ask-art-tile');
                d.appendChild(el('dt', null, x.label));
                d.appendChild(el('dd', null, x.text));
                tiles.appendChild(d);
            });
            body.appendChild(tiles);
        }
        var chart = drawChart(t);
        if (chart) body.appendChild(chart);
        var scroll = el('div', 'db-ask-art-scroll');
        scroll.tabIndex = 0;
        scroll.setAttribute('role', 'region');
        scroll.setAttribute('aria-label', t.title + ' (table)');
        var table = el('table', 'db-ask-art-table');
        // A12: the table is named for a screen reader (its title, kept off screen: the page shows it).
        if (t.title) table.appendChild(el('caption', 'visually-hidden', t.title));
        var thead = el('thead'), hr = el('tr');
        var tbody = el('tbody');
        var order = (t.rows || []).slice(), sortKey = null, sortDir = 0;
        // Click a column to sort by it (again to reverse): numbers by their value, the
        // rest by their text; a missing value always last. The tool's own order first.
        t.columns.forEach(function (c) {
            var num = c.format === 'money' || c.format === 'number';
            var th = el('th', num ? 'is-num' : null);
            th.scope = 'col';
            var sb = el('button', 'db-ask-art-sort', c.label);
            sb.type = 'button';
            var arrow = el('i', 'bi bi-arrow-down-up'); arrow.setAttribute('aria-hidden', 'true');
            sb.appendChild(arrow);
            sb.addEventListener('click', function () {
                sortDir = sortKey === c.key ? -sortDir : (num ? -1 : 1);     // money: largest first
                sortKey = c.key;
                order.sort(function (a, b) { return compare(a, b, c, num) * sortDir; });
                hr.querySelectorAll('th').forEach(function (h) { h.removeAttribute('aria-sort'); h.querySelector('.bi').className = 'bi bi-arrow-down-up'; });
                th.setAttribute('aria-sort', sortDir > 0 ? 'ascending' : 'descending');
                arrow.className = 'bi ' + (sortDir > 0 ? 'bi-arrow-up' : 'bi-arrow-down');
                fill();
            });
            th.appendChild(sb);
            hr.appendChild(th);
        });
        thead.appendChild(hr); table.appendChild(thead);
        function compare(a, b, c, num) {
            var x = num ? a[c.key] : cellText(a, c), y = num ? b[c.key] : cellText(b, c);
            var xm = x == null || x === '', ym = y == null || y === '';
            if (xm || ym) return xm === ym ? 0 : (xm ? 1 : -1) * sortDir;       // missing last, either way
            return num ? x - y : String(x).localeCompare(String(y), 'en', {numeric: true, sensitivity: 'base'});
        }
        function fill() {
            tbody.innerHTML = '';
            order.forEach(drawRow);
        }
        function drawRow(row) {
            var tr = el('tr', row._highlight ? 'is-highlight' : null);
            t.columns.forEach(function (c) {
                var td = el('td', (c.format === 'money' || c.format === 'number') ? 'is-num' : null);
                var text = cellText(row, c), href = c.href_key ? safeUrl(row[c.href_key]) : '';
                if (href && text) {
                    var a = el('a', null, text);
                    a.href = href;
                    td.appendChild(a);
                } else {
                    td.textContent = text;
                }
                tr.appendChild(td);
            });
            // A12: a highlighted row is said, not only shaded.
            if (row._highlight && tr.firstChild) tr.firstChild.appendChild(el('span', 'visually-hidden', ' (highlighted)'));
            tbody.appendChild(tr);
        }
        fill();
        table.appendChild(tbody); scroll.appendChild(table); body.appendChild(scroll);
        var shown = (t.rows || []).length;
        if (t.total_rows > shown)
            body.appendChild(el('p', 'db-ask-art-more', 'Showing ' + num(shown) + ' of ' + num(t.total_rows) +
                ": the rows the answer's lookup returned. The page linked below has them all."));
        if (t.note) body.appendChild(el('p', 'db-ask-art-note', t.note));
        var foot = el('div', 'db-ask-art-foot');
        var src = safeUrl(t.source_url);
        if (src) {
            var s = el('a', null, 'Open the page this comes from');
            s.href = src;
            foot.appendChild(s);
        }
        var dl = el('button', 'btn btn-outline-secondary btn-sm', 'Download CSV');
        dl.type = 'button';
        if (t.title) dl.setAttribute('aria-label', 'Download CSV: ' + t.title);   // A13; its words first (2.5.3)
        dl.addEventListener('click', function () { downloadCsv(t); });
        foot.appendChild(dl);
        body.appendChild(foot);
        body.appendChild(el('p', 'db-ask-art-prov',
            'Data from the Databook lookup this answer used, as it stood when the question was asked.'));
        return body;
    }

    // ⚠ A cell a spreadsheet would read as a formula (= + - @) is prefixed with '.
    function csvCell(v) {
        var s = v == null ? '' : String(v);
        if (/^[=+\-@\t\r]/.test(s) && !/^-?\d+(\.\d+)?$/.test(s)) s = "'" + s;
        return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
    }
    function toCsv(t) {
        var lines = [t.columns.map(function (c) { return csvCell(c.label); }).join(',')];
        (t.rows || []).forEach(function (row) {
            lines.push(t.columns.map(function (c) {
                var v = row[c.key];
                // Money and counts as numbers (the raw value); everything else as shown.
                // Money to the cent (the api's floats carry noise: 753802536.7200003).
                if (c.format === 'money' && typeof v === 'number') return csvCell(Math.round(v * 100) / 100);
                return csvCell(c.format === 'number' && typeof v === 'number' ? v : cellText(row, c));
            }).join(','));
        });
        return lines.join('\r\n') + '\r\n';
    }
    function downloadCsv(t) {
        var blob = new Blob([toCsv(t)], {type: 'text/csv;charset=utf-8'});
        var a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = (t.title || 'table').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60) + '.csv';
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
    }

    // Every <x-db.artifact> on the page: its JSON data block, drawn in place. A block that
    // is not a table (or not JSON) is left empty and says so.
    function mountAll(scope) {
        (scope || document).querySelectorAll('[data-db-artifact]:not([data-drawn])').forEach(function (box) {
            box.setAttribute('data-drawn', '1');
            var data = box.querySelector('script[type="application/json"]');
            var t = null;
            try { t = data ? JSON.parse(data.textContent) : null; } catch (e) { t = null; }
            if (!t || !Array.isArray(t.columns) || !Array.isArray(t.rows)) {
                box.appendChild(el('p', 'db-ask-art-note', 'This table could not be drawn.'));
                return;
            }
            box.appendChild(drawTable(t));
        });
    }

    window.DBArtifact = {num: num, safeUrl: safeUrl, cellText: cellText, drawChart: drawChart,
                         drawTable: drawTable, csvCell: csvCell, toCsv: toCsv, downloadCsv: downloadCsv,
                         mountAll: mountAll};
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function () { mountAll(); });
    else mountAll();
})();
