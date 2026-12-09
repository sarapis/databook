/*
 * The chat list beside Ask Databook (docs/SITE-SHELL-AND-CHAT-PLAN.md §6 D, owner
 * 2026-10-21): search your chats by title, and each chat's menu (ask/chat-menu).
 * The menus are <details> and plain forms, so they work without this file; it only
 * renames in place and keeps one menu open at a time. The artifact page loads it too, for its
 * Versions, Share and More menus (review 2026-11-22 A2).
 */
(function () {
    'use strict';

    // ── search: hide the chats whose title does not match, and empty days ──
    var search = document.getElementById('askListSearch');
    if (search) {
        var list = document.querySelector('.db-chat-list [data-conv-list]');
        search.addEventListener('input', function () {
            var q = search.value.trim().toLowerCase();
            if (!list) return;
            list.querySelectorAll('.db-chat-group').forEach(function (g) {
                var shown = 0;
                g.querySelectorAll('li').forEach(function (li) {
                    var t = li.getAttribute('data-title') || li.textContent.toLowerCase();
                    var hit = !q || t.indexOf(q) !== -1;
                    li.hidden = !hit;
                    if (hit) shown++;
                });
                g.hidden = shown === 0;
            });
        });
    }

    // ── menus: one open at a time; a click outside or Esc closes them ──
    var menus = document.querySelectorAll('.db-chat-menu');
    function closeAll(except) {
        menus.forEach(function (m) { if (m !== except && !m.hasAttribute('data-keep-open')) m.open = false; });
    }
    menus.forEach(function (m) {
        m.addEventListener('toggle', function () { if (m.open) closeAll(m); });

        // Rename: the menu's own field, filled with the title, Save posts it.
        var btn = m.querySelector('[data-rename]');
        var form = m.querySelector('.db-chat-rename');
        if (btn && form) {
            btn.addEventListener('click', function () {
                form.hidden = false;
                btn.hidden = true;
                var input = form.querySelector('input[name="title"]');
                input.focus();
                input.select();
            });
        }
    });
    // A panel holding a link shown ONCE (data-keep-open) never closes by itself: only Esc or its
    // own button close it, and the link takes the focus on load (re-review 2026-11-23 A1: the A2
    // close-on-leave hid the link at the first Tab, and the person made a new link).
    function closable(m) { return !m.hasAttribute('data-keep-open'); }
    document.addEventListener('click', function (e) {
        if (!e.target.closest || !e.target.closest('.db-chat-menu'))
            menus.forEach(function (m) { if (closable(m)) m.open = false; });
    });
    // Focus that leaves a menu closes it, so an open panel never covers the next control
    // (review 2026-11-22 A2, WCAG 2.4.11).
    document.addEventListener('focusin', function (e) {
        menus.forEach(function (m) { if (m.open && closable(m) && !m.contains(e.target)) m.open = false; });
    });
    var fresh = document.querySelector('.db-chat-menu[data-keep-open] [data-fresh-link]');
    if (fresh) { fresh.focus(); fresh.select(); }
    document.addEventListener('keydown', function (e) {
        if (e.key !== 'Escape') return;
        menus.forEach(function (m) {
            if (m.open) { m.open = false; m.querySelector('summary').focus(); }
        });
    });
})();
