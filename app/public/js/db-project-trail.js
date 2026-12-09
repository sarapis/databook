/* The way back to a project site, from the Databook pages a reader opens out of it.
 *
 * A project site's pages (project-site/_frame, #psSite) remember themselves in THIS TAB
 * (sessionStorage): the project, its name, the page and the paths of the Databook pages its
 * "Use the data" menu opens. On any other page this script then:
 *   - on a page UNDER one of those paths (the page itself, or one of its own breadcrumbs, is
 *     one: a title page's crumbs start at Titles), leads the page's breadcrumbs with the
 *     project, in its orange (the project's strip, .is-project-trail), so they say where the
 *     page sits from the project's side. Anywhere else the strip holds the project alone: it
 *     holds no such page, and the page keeps its own crumbs;
 *   - ends the strip with "← <the page left>", one step back (none when that was Home: the
 *     project's name is that step).
 * ?from= (App\Custom\ProjectReturn) still leads the crumbs server-side on the first page; a
 * page it already led (data-from-project) is never led twice.
 *
 * ⚠ What is read back is checked before use: a project slug, a same-site path under
 * /sites/<slug>, a plain name (set as text, never markup). A tab another project's site opened
 * overwrites it; the link's × forgets it.
 */
(function () {
    'use strict';
    var KEY = 'db-project-trail';
    var SLUG = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
    var PATH = /^\/[A-Za-z0-9\-._~\/]*$/;

    function store() { try { return window.sessionStorage; } catch (e) { return null; } }

    function clean(path) { return path.length > 1 ? path.replace(/\/+$/, '') : path; }

    /** The trail, or null when absent or not one this script wrote. */
    function read(s) {
        var v;
        try { v = JSON.parse(s.getItem(KEY) || 'null'); } catch (e) { return null; }
        if (!v || typeof v !== 'object' || typeof v.slug !== 'string' || !SLUG.test(v.slug)) return null;
        var base = '/sites/' + v.slug, page = typeof v.page === 'string' ? v.page : '';
        var path = page.split(/[?#]/)[0];
        if (!PATH.test(path) || path.indexOf('//') !== -1 || (path !== base && path.indexOf(base + '/') !== 0)) return null;
        if (typeof v.name !== 'string' || !v.name.trim() || v.name.length > 120) return null;
        var data = (Array.isArray(v.data) ? v.data : []).filter(function (p) {
            return typeof p === 'string' && PATH.test(p) && p !== '/' && p.indexOf('//') === -1;
        });
        var here = typeof v.here === 'string' && v.here.length <= 120 ? v.here.trim() : '';
        return { slug: v.slug, name: v.name.trim(), here: here, page: page, base: base, data: data };
    }

    function samePath(href) {
        try {
            var u = new URL(href, window.location.href);
            return u.origin === window.location.origin ? clean(u.pathname) : null;
        } catch (e) { return null; }
    }

    var s = store();
    if (!s) return;

    var site = document.getElementById('psSite');
    if (site) {
        // A page of a site (not a preview, which carries no trail): remember it.
        var slug = site.getAttribute('data-project'), name = site.getAttribute('data-trail-name');
        if (!name || !SLUG.test(slug || '')) return;
        var data = [];
        try { data = JSON.parse(site.getAttribute('data-trail-data') || '[]'); } catch (e) {}
        try {
            s.setItem(KEY, JSON.stringify({ slug: slug, name: name, data: data,
                here: site.getAttribute('data-trail-here') || '',
                page: window.location.pathname + window.location.search }));
        } catch (e) {}
        return;
    }

    var t = read(s);
    if (!t) return;

    // The project's strip: its name in orange, leading the page's own crumbs on a page under
    // its "Use the data" menu (or the crumbs ?from= already led), and "← <the page left>" at
    // the end. Elsewhere the strip holds the project and the way back alone.
    function el(tag, cls, text) {
        var e = document.createElement(tag);
        if (cls) e.className = cls;
        if (text) e.textContent = text;
        return e;
    }
    function chip() {
        var a = el('a', 'db-crumb-project');
        a.href = t.base;
        a.innerHTML = '<i class="bi bi-kanban" aria-hidden="true"></i> ';
        a.appendChild(document.createTextNode(t.name));
        return a;
    }

    var nav = document.querySelector('nav[data-page-crumbs]'), strip = null;
    if (nav && nav.hasAttribute('data-from-project')) {
        if (nav.getAttribute('data-from-project') === t.slug) strip = nav;     // led on the server
    } else if (nav) {
        var paths = [clean(window.location.pathname)];
        nav.querySelectorAll('a[href]').forEach(function (a) { paths.push(samePath(a.getAttribute('href'))); });
        if (paths.some(function (p) { return p && t.data.indexOf(p) !== -1; })) {
            var sep = el('span', 'db-breadcrumb-sep db-crumb-project-sep', '\u203a');
            nav.insertBefore(sep, nav.firstChild);
            nav.insertBefore(chip(), sep);
            nav.classList.add('is-project-trail');
            nav.hidden = false;
            strip = nav;
        }
    }
    var slot = document.querySelector('[data-project-back]');
    if (!strip) {
        if (!slot) return;
        strip = slot;
        strip.classList.add('is-project-trail');
        strip.appendChild(chip());
        strip.hidden = false;
    }

    // "← <page>": one step, to the site page the reader left. On Home the chip is that step.
    var end = el('span', 'db-project-back-end');
    var here = clean(t.page.split(/[?#]/)[0]) !== t.base && t.here;
    if (here) {
        var back = el('a', 'db-project-back-link');
        back.href = t.page;
        back.title = 'Back to ' + here + ' on ' + t.name;
        back.innerHTML = '<i class="bi bi-arrow-left" aria-hidden="true"></i> ';
        back.appendChild(document.createTextNode(here));
        end.appendChild(back);
    }
    var forget = el('button', 'db-project-back-forget');
    forget.type = 'button';
    forget.setAttribute('aria-label', 'Stop showing the way back to ' + t.name);
    forget.title = 'Stop showing the way back';
    forget.innerHTML = '<i class="bi bi-x" aria-hidden="true"></i>';
    forget.addEventListener('click', function () {
        try { s.removeItem(KEY); } catch (e) {}
        end.remove();
        if (strip === slot) { slot.hidden = true; slot.textContent = ''; slot.classList.remove('is-project-trail'); }
    });
    end.appendChild(forget);
    strip.appendChild(end);
})();
