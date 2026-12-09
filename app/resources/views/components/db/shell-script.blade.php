{{-- The shells' behaviour, ONE copy (<x-db.workspace>, <x-db.site-shell>): the menu button
     folds the rail to icons (remembered per browser) or, on a phone, opens it as a drawer;
     the app bar's menus open one at a time and close on a click outside or Esc. --}}
<script>
(function () {
    var root = document.documentElement, toggle = document.getElementById('wsMenuToggle'),
        rail = document.getElementById('wsRail'), backdrop = document.getElementById('wsBackdrop'),
        close = document.getElementById('wsDrawerClose'),
        phone = window.matchMedia('(max-width: 991.98px)');
    if (!toggle || !rail) return;
    var links = rail.querySelectorAll('.db-ws-link[data-label]');

    // A collapsed menu shows icons only: each link then carries its name as a
    // tooltip (its label stays in the accessibility tree either way).
    function titles(on) {
        for (var i = 0; i < links.length; i++) {
            if (on) links[i].setAttribute('title', links[i].getAttribute('data-label'));
            else links[i].removeAttribute('title');
        }
    }
    function sync() {
        var collapsed = root.classList.contains('db-ws-rail-collapsed');
        if (phone.matches) {
            var open = root.classList.contains('db-ws-drawer-open');
            toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
            toggle.setAttribute('aria-label', open ? 'Close menu' : 'Open menu');
            titles(false);
        } else {
            toggle.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
            toggle.setAttribute('aria-label', collapsed ? 'Expand menu' : 'Collapse menu');
            titles(collapsed);
        }
    }
    function drawer(open) {
        root.classList.toggle('db-ws-drawer-open', open);
        backdrop.hidden = !open;
        sync();
        if (open) { var first = rail.querySelector('a, button, input'); if (first) first.focus(); }
        else toggle.focus();
    }
    toggle.addEventListener('click', function () {
        if (phone.matches) { drawer(!root.classList.contains('db-ws-drawer-open')); return; }
        var collapsed = root.classList.toggle('db-ws-rail-collapsed');
        try { localStorage.setItem('db-ws-rail', collapsed ? 'collapsed' : 'open'); } catch (e) {}
        sync();
    });
    backdrop.addEventListener('click', function () { drawer(false); });
    if (close) close.addEventListener('click', function () { drawer(false); });
    var onChange = function () { if (!phone.matches && root.classList.contains('db-ws-drawer-open')) drawer(false); else sync(); };
    if (phone.addEventListener) phone.addEventListener('change', onChange); else phone.addListener(onChange);

    // A parent's arrow folds its children open or shut and opens no page (owner, 2026-10-30).
    var folds = rail.querySelectorAll('.db-ws-toggle');
    for (var f = 0; f < folds.length; f++) folds[f].addEventListener('click', function (e) {
        e.preventDefault();
        var btn = e.currentTarget, kids = document.getElementById(btn.getAttribute('aria-controls')),
            item = btn.parentNode, link = item.querySelector('.db-ws-link'), chev = btn.querySelector('.db-ws-chevron');
        if (!kids) return;
        var open = kids.hidden;
        kids.hidden = !open;
        item.classList.toggle('is-open', open);
        if (link) link.setAttribute('aria-expanded', open ? 'true' : 'false');
        btn.setAttribute('aria-label', (open ? 'Hide' : 'Show') + ' pages under ' + btn.getAttribute('data-label'));
        if (chev) chev.className = 'bi bi-chevron-' + (open ? 'down' : 'right') + ' db-ws-chevron';
    });

    // The app bar's menus (<details>, so they open without JS): one open at a
    // time; a click outside or Esc closes them.
    var dds = document.querySelectorAll('.db-appbar-dd');
    for (var i = 0; i < dds.length; i++) dds[i].addEventListener('toggle', function (e) {
        if (!e.target.open) return;
        for (var j = 0; j < dds.length; j++) if (dds[j] !== e.target) dds[j].open = false;
    });
    document.addEventListener('click', function (e) {
        for (var i = 0; i < dds.length; i++) if (dds[i].open && !dds[i].contains(e.target)) dds[i].open = false;
    });
    document.addEventListener('keydown', function (e) {
        if (e.key !== 'Escape') return;
        for (var i = 0; i < dds.length; i++) if (dds[i].open) { dds[i].open = false; dds[i].querySelector('summary').focus(); }
        if (root.classList.contains('db-ws-drawer-open')) drawer(false);
    });
    sync();
})();
</script>
