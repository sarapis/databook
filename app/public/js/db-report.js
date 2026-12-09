/* "Report a problem with this page" (sub/report-problem.blade.php; docs/REPORT-A-PROBLEM-PLAN.md).
 *
 * The panel, and the picker behind "Point to it". A picked element is described in this order:
 *   1. the nearest [data-db-item="kind:id"]: a precise target the reviewer can open
 *      (`data-db-item-label` says what to call it, else the element's own text);
 *   2. otherwise what the reader can see: a table row (its table, its first cells, the
 *      clicked column), a stat (label and value), a chart card (its title), or the nearest
 *      heading and a little text.
 * The text the reader saw is always sent, because the data may change before anyone reads
 * the report; so is a short CSS locator, to find the element again.
 *
 * ⚠ The picker swallows the click it picks with (capture phase): picking a link's row must
 * not follow the link. Everything the report UI itself draws is never a target.
 *
 * ⚠ A sent note leaves NOTHING behind in the form (report 17, 2026-12-01): the text stayed in
 * the textarea, so the browser restored it into the next page view (Back, bfcache), and a
 * second note began as the first. `fresh()` empties it on success, on closing the "Sent"
 * view and on a restored page; the form also says autocomplete="off".
 *
 * The panel moves by its top bar (owner, 2026-12-01, report 17): drag it with a pointer, or
 * focus the grip and use the arrow keys (Home puts it back). Never below 576px, where it is
 * a bottom sheet. It is always kept wholly on screen, also when the window shrinks.
 */
(function () {
    'use strict';
    var panel = document.getElementById('dbReportPanel');
    if (!panel) return;
    var pickbar = document.getElementById('dbReportPickbar');
    var form = panel.querySelector('[data-db-report-form]');
    var MAX_TEXT = 300;
    var target = null;          // {kind, id, text, locator} or null = the whole page
    var picking = false, hover = null, opener = null, added = [];

    function $(sel, root) { return (root || panel).querySelector(sel); }
    function squish(s) { return String(s || '').replace(/\s+/g, ' ').trim(); }
    function cut(s, n) { s = squish(s); return s.length > n ? s.slice(0, n - 1) + '…' : s; }
    function isUi(el) { return !!(el && el.closest && el.closest('[data-db-report-ui]')); }

    // ── the panel ───────────────────────────────────────────────────────────
    function open(from) {
        opener = from || opener;
        panel.hidden = false;
        keepOnScreen();
        var first = form ? form.querySelector('textarea') : panel.querySelector('a, button');
        if (first && !target) first.focus();
    }
    function close() {
        panel.hidden = true;
        // A note already sent is done with: the next open starts a new, empty one.
        if (sentShown()) fresh();
        if (opener) opener.focus();
    }
    function sentShown() {
        var done = panel.querySelector('[data-db-report-done]');
        return !!(form && done && !done.hidden);
    }
    // An empty form: no text, the first kind, the whole page, no error, the "Sent" view gone.
    function fresh() {
        if (!form) return;
        form.reset();
        form.querySelector('textarea').value = '';
        setTarget(null);
        var e = panel.querySelector('[data-db-report-error]');
        if (e) e.textContent = '';
        var done = panel.querySelector('[data-db-report-done]');
        if (done) done.hidden = true;
        form.hidden = false;
    }
    // A page brought back from the back-forward cache keeps its DOM: start it fresh too.
    window.addEventListener('pageshow', function (e) {
        if (e.persisted && sentShown()) { fresh(); panel.hidden = true; }
    });
    document.querySelectorAll('[data-db-report-open]').forEach(function (b) {
        b.addEventListener('click', function () { open(b); });
    });
    // A link anywhere ("Report a problem with this figure" in a provenance panel) may open
    // the panel already aimed: data-db-report-item="kind:id", data-db-report-label="…".
    document.addEventListener('click', function (e) {
        var a = e.target.closest && e.target.closest('[data-db-report-item], [data-db-report-near]');
        if (!a || isUi(a) || picking) return;
        e.preventDefault();
        var ki = parseItem(a.getAttribute('data-db-report-item'));
        if (ki) {
            setTarget({kind: ki[0], id: ki[1], text: cut(a.getAttribute('data-db-report-label') || ki[0] + ' ' + ki[1], MAX_TEXT), locator: ''});
        } else {
            // A provenance mark with no item: report what the mark sits in (its row, stat, heading).
            var host = a.closest('details');
            host = host && host.parentElement;
            if (host) { var d = describe(host); setTarget({kind: d.kind, id: d.id, text: d.text, locator: locator(d.el)}); }
        }
        var det = a.closest('details[open]');
        if (det) det.open = false;
        open(a);
    });
    $('[data-db-report-close]').addEventListener('click', close);
    if (location.hash === '#report') open();

    // ── moving the panel by its top bar ─────────────────────────────────────
    var head = panel.querySelector('[data-db-report-head]'), grip = panel.querySelector('[data-db-report-move]');
    var sheet = window.matchMedia('(max-width: 575.98px)');   // a phone: a bottom sheet, never moved
    var GAP = 8, STEP = 24;
    function place(x, y) {
        var w = panel.offsetWidth, h = panel.offsetHeight;
        var vw = document.documentElement.clientWidth, vh = window.innerHeight;
        x = Math.max(GAP, Math.min(x, vw - w - GAP));
        y = Math.max(GAP, Math.min(y, vh - h - GAP));
        panel.style.left = Math.round(x) + 'px';
        panel.style.top = Math.round(y) + 'px';
        panel.style.right = 'auto';
        panel.classList.add('db-report-moved');
    }
    function unplace() {
        panel.style.left = panel.style.top = panel.style.right = '';
        panel.classList.remove('db-report-moved');
    }
    function keepOnScreen() {
        if (!sheet) return;   // opened (#report) before this block ran: nothing moved yet
        if (sheet.matches) { unplace(); return; }
        if (panel.hidden || !panel.classList.contains('db-report-moved')) return;
        var r = panel.getBoundingClientRect();
        place(r.left, r.top);
    }
    window.addEventListener('resize', keepOnScreen);
    if (head) head.addEventListener('pointerdown', function (e) {
        if (sheet.matches || e.button !== 0) return;
        if (e.target.closest('button:not([data-db-report-move]), a, input, textarea')) return;
        e.preventDefault();
        var r = panel.getBoundingClientRect(), dx = e.clientX - r.left, dy = e.clientY - r.top;
        head.setPointerCapture && head.setPointerCapture(e.pointerId);
        panel.classList.add('db-report-dragging');
        function move(ev) { place(ev.clientX - dx, ev.clientY - dy); }
        function up() {
            panel.classList.remove('db-report-dragging');
            head.removeEventListener('pointermove', move);
            head.removeEventListener('pointerup', up);
            head.removeEventListener('pointercancel', up);
        }
        head.addEventListener('pointermove', move);
        head.addEventListener('pointerup', up);
        head.addEventListener('pointercancel', up);
    });
    if (grip) grip.addEventListener('keydown', function (e) {
        if (sheet.matches) return;
        var r = panel.getBoundingClientRect(), n = e.shiftKey ? STEP * 4 : STEP;
        var d = {ArrowLeft: [-n, 0], ArrowRight: [n, 0], ArrowUp: [0, -n], ArrowDown: [0, n]}[e.key];
        if (d) { e.preventDefault(); place(r.left + d[0], r.top + d[1]); }
        else if (e.key === 'Home') { e.preventDefault(); unplace(); }
    });

    // ── the target ──────────────────────────────────────────────────────────
    function parseItem(v) {
        var m = /^([a-z][a-z-]*):(.+)$/.exec(String(v || '').trim());
        return m ? [m[1], m[2]] : null;
    }
    function setTarget(t) {
        target = t;
        if (!form) return;
        $('[data-db-report-target-text]').textContent = t ? t.text : 'This whole page';
        var idEl = $('[data-db-report-target-id]');
        idEl.hidden = !(t && t.kind !== 'element');
        idEl.textContent = t && t.kind !== 'element' ? t.kind + ':' + t.id : '';
        $('[data-db-report-clear]').hidden = !t;
    }
    if (form) $('[data-db-report-clear]').addEventListener('click', function () {
        setTarget(null);
        $('[data-db-report-point]').focus();
    });

    function locator(el) {
        var parts = [];
        for (var n = el, i = 0; n && n.nodeType === 1 && n !== document.body && i < 5; n = n.parentElement, i++) {
            var p = n.tagName.toLowerCase();
            if (n.id) { parts.unshift(p + '#' + n.id); break; }
            var cls = (n.getAttribute('class') || '').split(/\s+/).filter(function (c) {
                return c && c.indexOf('db-report') !== 0;
            })[0];
            if (cls) p += '.' + cls;
            var sib = n, k = 1;
            while ((sib = sib.previousElementSibling)) if (sib.tagName === n.tagName) k++;
            if (k > 1) p += ':nth-of-type(' + k + ')';
            parts.unshift(p);
        }
        return parts.join(' > ').slice(0, MAX_TEXT);
    }

    function headingBefore(el) {
        // The nearest heading above `el` within its section: what the reader would call it.
        for (var n = el; n && n !== document.body; n = n.parentElement) {
            var cap = n.tagName === 'TABLE' && n.querySelector('caption');
            if (cap && squish(cap.textContent)) return squish(cap.textContent);
            for (var s = n.previousElementSibling; s; s = s.previousElementSibling) {
                if (/^H[1-6]$/.test(s.tagName)) return squish(s.textContent);
                var h = s.querySelector && s.querySelector('h1,h2,h3,h4,h5,h6,.db-card-title,.db-section-title');
                if (h && squish(h.textContent)) return squish(h.textContent);
            }
        }
        return '';
    }

    function describe(el) {
        var item = el.closest('[data-db-item]');
        if (item) {
            var ki = parseItem(item.getAttribute('data-db-item'));
            if (ki) return {el: item, kind: ki[0], id: ki[1],
                            text: cut(item.getAttribute('data-db-item-label') || item.innerText, MAX_TEXT)};
        }
        var cell = el.closest('td, th'), row = el.closest('tr');
        if (row && row.closest('table') && !row.closest('thead')) {
            var table = row.closest('table');
            var cells = Array.prototype.slice.call(row.cells).map(function (c) { return squish(c.innerText); })
                .filter(Boolean);
            var head = cells.slice(0, 2).join(' · ');
            var where = headingBefore(table);
            var col = '';
            if (cell) {
                var ths = table.tHead && table.tHead.rows.length ? table.tHead.rows[table.tHead.rows.length - 1].cells : null;
                var th = ths && ths[cell.cellIndex];
                // textContent, not innerText: a header styled UPPERCASE is not shouted in the report.
                if (th && squish(th.textContent)) {
                    var val = squish(cell.innerText);
                    // A cell the row's label already shows is named by its column alone.
                    col = ' (column \u201c' + squish(th.textContent) + '\u201d' +
                        (val && head.indexOf(val) === -1 ? ': ' + cut(val, 60) : '') + ')';
                }
            }
            return {el: row, kind: 'element', id: '',
                    text: cut('Row “' + head + '”' + (where ? ' in “' + where + '”' : '') + col, MAX_TEXT)};
        }
        var stat = el.closest('.db-stat, .db-kpi, .db-stat-card');
        if (stat) return {el: stat, kind: 'element', id: '', text: cut('Figure “' + stat.innerText + '”', MAX_TEXT)};
        var chart = el.closest('.db-chart-card, figure');
        if (chart) {
            var t = chart.querySelector('h1,h2,h3,h4,h5,h6,figcaption,.db-card-title,.db-chart-title');
            return {el: chart, kind: 'element', id: '', text: cut('Chart “' + (t ? t.innerText : headingBefore(chart)) + '”', MAX_TEXT)};
        }
        var block = el.closest('h1,h2,h3,h4,h5,h6,li,dd,dt,p,.db-card,section') || el;
        var label = /^H[1-6]$/.test(block.tagName) ? 'Heading' : 'Text';
        var under = headingBefore(block);
        return {el: block, kind: 'element', id: '',
                text: cut(label + ' “' + cut(block.innerText, 160) + '”' + (under && label !== 'Heading' ? ' under “' + under + '”' : ''), MAX_TEXT)};
    }

    // ── the picker ─────────────────────────────────────────────────────────
    function mark(el) {
        if (hover === el) return;
        if (hover) hover.classList.remove('db-report-hover');
        hover = el;
        if (el) el.classList.add('db-report-hover');
    }
    function startPick() {
        picking = true;
        panel.hidden = true;
        pickbar.hidden = false;
        document.documentElement.classList.add('db-report-picking');
        // Keyboard: every precise item takes focus while picking (and only then).
        document.querySelectorAll('[data-db-item]').forEach(function (n) {
            if (!n.hasAttribute('tabindex') && !/^(A|BUTTON|INPUT|SELECT|TEXTAREA)$/.test(n.tagName)) {
                n.setAttribute('tabindex', '0');
                added.push(n);
            }
        });
        var first = document.querySelector('[data-db-item]');
        if (first) first.focus({preventScroll: true});
    }
    function stopPick(picked) {
        picking = false;
        mark(null);
        pickbar.hidden = true;
        document.documentElement.classList.remove('db-report-picking');
        added.forEach(function (n) { n.removeAttribute('tabindex'); });
        added = [];
        if (picked) {
            setTarget({kind: picked.kind, id: picked.id, text: picked.text, locator: locator(picked.el)});
            picked.el.classList.add('db-report-picked');
            setTimeout(function () { picked.el.classList.remove('db-report-picked'); }, 1600);
        }
        panel.hidden = false;
        keepOnScreen();
        var back = form && $('[data-db-report-point]');
        if (back) back.focus();
    }
    if (form) {
        $('[data-db-report-point]').addEventListener('click', startPick);
        pickbar.querySelector('[data-db-report-cancel]').addEventListener('click', function () { stopPick(null); });
    }
    document.addEventListener('mouseover', function (e) {
        if (!picking || isUi(e.target)) return;
        mark(describe(e.target).el);
    }, true);
    document.addEventListener('focusin', function (e) {
        if (!picking || isUi(e.target)) return;
        mark(describe(e.target).el);
    }, true);
    function pickFrom(e) {
        if (!picking || isUi(e.target)) return;
        e.preventDefault();
        e.stopPropagation();
        stopPick(describe(e.target));
    }
    document.addEventListener('click', pickFrom, true);
    document.addEventListener('keydown', function (e) {
        if (e.key === 'Escape') {
            if (picking) { e.preventDefault(); stopPick(null); }
            else if (!panel.hidden) close();
        } else if (picking && e.key === 'Enter' && !isUi(e.target)) {
            pickFrom(e);
        }
    }, true);

    // ── sending ────────────────────────────────────────────────────────────
    if (!form) return;
    var err = $('[data-db-report-error]'), send = $('[data-db-report-send]'), msg = form.querySelector('textarea');
    msg.addEventListener('input', function () { err.textContent = ''; });
    form.addEventListener('submit', function (e) {
        e.preventDefault();
        var text = msg.value.trim();
        if (text.length < 10) {
            err.textContent = 'Say what should change, in at least 10 characters.';
            msg.focus();
            return;
        }
        var cat = form.querySelector('input[name=category]:checked');
        var body = {
            category: cat ? cat.value : 'other',
            message: text,
            page_path: location.pathname + location.search,
            target_kind: target ? target.kind : 'page',
            target_id: target ? target.id : '',
            target_text: target ? target.text : '',
            target_locator: target ? target.locator : ''
        };
        send.disabled = true;
        err.textContent = '';
        fetch(panel.getAttribute('data-post'), {
            method: 'POST', credentials: 'same-origin',
            headers: {'Content-Type': 'application/json', 'Accept': 'application/json',
                      'X-CSRF-TOKEN': form.querySelector('input[name=_token]').value},
            body: JSON.stringify(body)
        }).then(function (r) {
            return r.json().catch(function () { return {}; }).then(function (j) { return {ok: r.ok, j: j}; });
        }).then(function (res) {
            send.disabled = false;
            if (!res.ok || !res.j.ok) {
                err.textContent = res.j.detail || 'It was not sent. Please try again in a moment.';
                return;
            }
            var about = target ? target.text : 'this whole page';
            fresh();
            form.hidden = true;
            var done = $('[data-db-report-done]');
            done.hidden = false;
            $('[data-db-report-done-who]').textContent = 'Sent to ' + (res.j.project_label || 'our reviewers') +
                (res.j.project_label ? '’s reviewers' : '');
            $('[data-db-report-done-about]').textContent = 'About: ' + about;
            done.focus && done.setAttribute('tabindex', '-1');
            done.focus();
        }).catch(function () {
            send.disabled = false;
            err.textContent = 'It was not sent. Please check your connection and try again.';
        });
    });
    $('[data-db-report-again]').addEventListener('click', function () {
        fresh();
        msg.focus();
    });
})();
