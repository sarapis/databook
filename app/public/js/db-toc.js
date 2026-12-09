/* <x-db.toc>'s behaviour (resources/views/components/db/toc.blade.php).
   1. Measures what actually pins at the top — `.db-chrome` is 56px on a project site,
      101px on a capital project, 145px on a procurement profile with its breadcrumb —
      and publishes it as --db-pinned-h, which .db-toc's sticky offset and the html
      scroll-padding read. A fixed offset was right on none of those three.
   2. Highlights the section the reader is in (`is-active` + aria-current), in the
      sidebar and the mobile disclosure alike.
   3. Closes the mobile disclosure after a jump. */
(function () {
    var navs = [].slice.call(document.querySelectorAll('[data-db-toc]'));
    if (!navs.length) return;
    var root = document.documentElement;

    function pinned() {
        // The classic layout pins .db-chrome; both shells (site shell, Workspace) pin only
        // their app bar. Measured, not assumed: without this the shell published 0px and
        // the sidebar stuck under the 56px bar.
        var c = document.querySelector('.db-chrome') || document.querySelector('header.db-appbar');
        if (!c) return 0;
        var cs = getComputedStyle(c);
        if (cs.position !== 'sticky' && cs.position !== 'fixed') return 0;
        // A negative `top` (the analysis variant) leaves only the chrome's last bar on screen.
        return Math.max(0, c.offsetHeight + (parseFloat(cs.top) || 0));
    }

    var links = [];
    navs.forEach(function (n) {
        [].forEach.call(n.querySelectorAll('a[href^="#"]'), function (a) { links.push(a); });
    });
    var ids = [];
    links.forEach(function (a) {
        var id = decodeURIComponent(a.getAttribute('href').slice(1));
        if (ids.indexOf(id) < 0 && document.getElementById(id)) ids.push(id);
    });

    var current = null, clicked = null, pinH = 0, ticking = false;

    function visible(el) { return el.getClientRects().length > 0; }

    function update() {
        ticking = false;
        var line = pinH + 32, active = ids[0];
        ids.forEach(function (id) {
            var el = document.getElementById(id);
            if (visible(el) && el.getBoundingClientRect().top - line <= 0) active = id;
        });
        // At the foot of the page the last sections can never reach the line: the one the
        // reader jumped to wins while it is on screen, else the last one showing.
        if (window.innerHeight + window.scrollY >= root.scrollHeight - 2) {
            var c = clicked && document.getElementById(clicked);
            if (c && c.getBoundingClientRect().top < window.innerHeight) {
                active = clicked;
            } else {
                for (var i = ids.length - 1; i >= 0; i--) {
                    var el = document.getElementById(ids[i]);
                    if (visible(el) && el.getBoundingClientRect().top < window.innerHeight) { active = ids[i]; break; }
                }
            }
        }
        if (active === current) return;
        current = active;
        links.forEach(function (a) {
            var on = a.getAttribute('href') === '#' + active;
            a.classList.toggle('is-active', on);
            if (on) a.setAttribute('aria-current', 'location'); else a.removeAttribute('aria-current');
        });
    }

    function measure() {
        pinH = pinned();
        root.style.setProperty('--db-pinned-h', pinH + 'px');
    }

    function onScroll() {
        if (!ticking) { ticking = true; window.requestAnimationFrame(update); }
    }

    links.forEach(function (a) {
        a.addEventListener('click', function () {
            clicked = decodeURIComponent(a.getAttribute('href').slice(1));
            var d = a.closest('details');
            if (d) d.open = false;
        });
    });

    measure();
    update();
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', function () { measure(); onScroll(); });
    // The breadcrumb and fonts can change the chrome's height after first paint.
    window.addEventListener('load', function () { measure(); update(); });
})();
