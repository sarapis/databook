/* A draggable divider between two panes (owner, 2026-11-23: "copy the claude.ai design
 * approach"): the chat's data panel and an artifact page's chat column. Drag it, or focus
 * it and press ← / →; a double-click puts the default back. The width is a CSS variable on
 * `host`, kept in this browser only (localStorage, wrapped: a blocked store still drags).
 *
 *   DBSplit.attach(handle, {host, prop: '--db-panel-w', pane, key, dir: -1, min: 400, max: fn})
 *     pane  the element whose width the divider sets (measured when a drag starts)
 *     dir   +1 when the pane is LEFT of the divider (dragging right widens it), -1 when right
 *     max   a number, or a function returning one (the window may have changed)
 *
 * Elements with data-split="<json opts minus elements>" plus data-split-host / data-split-pane
 * selectors are attached on load. */
(function () {
    'use strict';
    var STEP = 24;

    function read(key) { try { return Number(localStorage.getItem(key)) || 0; } catch (e) { return 0; } }
    function write(key, v) { try { if (v) localStorage.setItem(key, String(Math.round(v))); else localStorage.removeItem(key); } catch (e) { /* not kept */ } }

    function attach(handle, o) {
        if (!handle || !o || !o.host || !o.pane) return;
        var min = o.min || 280;
        function max() { return Math.max(min, typeof o.max === 'function' ? o.max() : (o.max || 1200)); }
        function clamp(v) { return Math.max(min, Math.min(max(), v)); }
        function set(w, keep) {
            w = clamp(w);
            o.host.style.setProperty(o.prop, Math.round(w) + 'px');
            handle.setAttribute('aria-valuenow', String(Math.round(w)));
            if (keep) write(o.key, w);
        }
        handle.setAttribute('role', 'separator');
        handle.setAttribute('aria-orientation', 'vertical');
        handle.setAttribute('aria-valuemin', String(min));
        handle.setAttribute('aria-valuemax', String(Math.round(max())));
        handle.tabIndex = 0;
        var stored = read(o.key);
        if (stored) set(stored, false);

        var startX = 0, startW = 0, dragging = false;
        handle.addEventListener('pointerdown', function (e) {
            if (e.button !== 0) return;
            dragging = true; startX = e.clientX; startW = o.pane.getBoundingClientRect().width;
            handle.setPointerCapture(e.pointerId);
            handle.classList.add('is-dragging');
            document.documentElement.classList.add('db-is-resizing');
            e.preventDefault();
        });
        handle.addEventListener('pointermove', function (e) {
            if (dragging) set(startW + (o.dir || 1) * (e.clientX - startX), false);
        });
        function end() {
            if (!dragging) return;
            dragging = false;
            handle.classList.remove('is-dragging');
            document.documentElement.classList.remove('db-is-resizing');
            set(o.pane.getBoundingClientRect().width, true);
        }
        handle.addEventListener('pointerup', end);
        handle.addEventListener('pointercancel', end);
        handle.addEventListener('keydown', function (e) {
            if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
            e.preventDefault();
            var dx = e.key === 'ArrowLeft' ? -STEP : STEP;
            set(o.pane.getBoundingClientRect().width + (o.dir || 1) * dx, true);
        });
        handle.addEventListener('dblclick', function () {
            o.host.style.removeProperty(o.prop);
            handle.removeAttribute('aria-valuenow');
            write(o.key, 0);
        });
    }

    window.DBSplit = {attach: attach};

    document.querySelectorAll('[data-split]').forEach(function (h) {
        var o = {};
        try { o = JSON.parse(h.dataset.split) || {}; } catch (e) { return; }
        o.host = document.querySelector(h.dataset.splitHost);
        o.pane = document.querySelector(h.dataset.splitPane);
        var room = o.room || 0;              // what must stay for the other pane
        o.max = function () { return (o.host ? o.host.getBoundingClientRect().width : window.innerWidth) - room; };
        attach(h, o);
    });
})();
