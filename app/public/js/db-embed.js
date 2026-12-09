/**
 * A profile page shown inside a map's expanded panel (?embed=map; layout.blade.php, db-map-shell.js expand()).
 *
 *   - a link to another PROFILE (a building, an owner, a capital project, a district, a school) stays in the panel,
 *     still embedded, so the reader moves through profiles without leaving the map; the panel's Back walks them;
 *   - any other link of the site's (a search, a section index) opens as a normal page in the whole window, and a link
 *     elsewhere keeps its own target;
 *   - the page tells the map what it is (its title and its own address) so the panel can name it and offer
 *     "open as its own page".
 * Every text it sends is the page's own text; the map writes it as text, never HTML.
 */
(function () {
	'use strict';
	var PROFILE = /^\/(building|owner|p|d|s)\//;
	function embedded(url) { url.searchParams.set('embed', 'map'); return url.toString(); }
	function plain(url) { url.searchParams.delete('embed'); return url.toString(); }

	document.addEventListener('click', function (e) {
		if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
		var a = e.target.closest && e.target.closest('a[href]');
		if (!a || a.target === '_blank' || a.hasAttribute('download')) return;
		var url;
		try { url = new URL(a.getAttribute('href'), location.href); } catch (err) { return; }
		if (url.origin !== location.origin) return;                 // elsewhere: its own target
		if (url.pathname === location.pathname && url.hash) return; // an anchor on this page
		e.preventDefault();
		if (PROFILE.test(url.pathname)) location.href = embedded(url);
		else window.top.location.href = plain(url);
	});

	function say() {
		var h1 = document.querySelector('h1');
		var msg = { type: 'db-embed', title: (h1 ? h1.textContent : document.title).replace(/\s+/g, ' ').trim(),
			url: plain(new URL(location.href)) };
		if (window.parent && window.parent !== window) window.parent.postMessage(msg, location.origin);
	}
	if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', say); else say();
})();
