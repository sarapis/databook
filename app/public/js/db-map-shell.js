/**
 * DBMapShell: the behaviour of <x-db.map-shell> (docs/MAPS-DESIGN.md §1), the same on every Databook map.
 *
 *   var shell = DBMapShell.mount('cap');      // the component's id
 *   shell.attach(map);                        // the page's MapLibre map, once made
 *   shell.open([nodes]);                      // fill the info panel with DOM nodes and show it
 *   shell.close();                            // hide it (Escape and its close button do the same)
 *   shell.onClose(fn);                        // the page clears its selection
 *   shell.say('…');                           // a status line for screen readers
 *
 * It owns: the stage's height (the viewport under the menu), the camera's padding (a flyTo or fitBounds frames
 * its target in the open map between the cards, never under one), the info panel, About, Share, the phone's
 * Layers sheet, each collapsible group's "N on", every layer group (<x-db.map-layer>: opens and closes, and its switch
 * turns the group on and off) and the boundaries menu (its label, and drawing the tiled boundaries). The page owns its layers, filters and what its panel says.
 * Every text it writes is DOM text, never HTML.
 *
 *   shell.expand(href, label);                // the profile at href, in full, in a wide panel beside the map
 *
 * Expanded (owner, 2026-11-19: "the user never leaves the map"): a link in the panel to a PROFILE (a building, an
 * owner, a capital project, a district, a school) opens that page in the panel, widened beside the live map, in its
 * embedded form (?embed=map: no site chrome; js/db-embed.js keeps further profile links inside). Back walks the
 * profiles opened there, Collapse returns to the compact panel, "Open as its own page" is the page's own address.
 * Cmd/Ctrl-click still opens a new tab.
 */
(function () {
	'use strict';
	var PHONE = window.matchMedia('(max-width: 760px)');

	function mount(id) {
		var stage = document.getElementById(id + 'Stage');
		if (!stage) return null;
		var side = document.getElementById(id + 'Side'), panel = document.getElementById(id + 'Panel');
		var body = document.getElementById(id + 'PanelBody'), about = document.getElementById(id + 'About');
		var layersBtn = stage.querySelector('[data-mapshell-layers]'), status = stage.querySelector('[data-mapshell-status]');
		var map = null, closers = [];

		// the stage fills the viewport under whatever the layout puts above it
		function fit() {
			var top = stage.getBoundingClientRect().top + window.scrollY;
			stage.style.setProperty('--db-mapshell-top', Math.max(0, Math.round(top)) + 'px');
			if (map) { map.resize(); pad(); }
		}

		// the camera frames the open map between the cards (desktop), or above the sheet (phone)
		function padding() {
			return PHONE.matches
				? { top: side.offsetHeight + 16, bottom: panel.hidden ? 0 : panel.offsetHeight, left: 0, right: 0 }
				: { top: 0, bottom: 0, left: side.offsetWidth + 24, right: panel.hidden ? 0 : panel.offsetWidth + 24 };
		}
		// ⚠ setPadding is a jump, and a jump STOPS a flight or fit under way (a search pick, an arrival from a page's
		// "Open in Maps": the panel opens as the map starts to move, and the map stayed where it began). While the
		// camera moves, the padding waits for it to land and then eases in.
		var padWaiting = false;
		function pad() {
			if (!map) return;
			if (map.isMoving()) {
				if (!padWaiting) { padWaiting = true; map.once('moveend', function () { padWaiting = false; map.easeTo({ padding: padding(), duration: 300 }); }); }
				return;
			}
			map.setPadding(padding());
		}
		// expanding or collapsing moves the open part of the map: pan so what sat in the middle of the old open part
		// sits in the middle of the new one (`was`: the padding before the panel changed)
		function reframe(was) {
			if (!map) return;
			// a flight or fit under way (a search pick, an arrival from a page's "Open in Maps") is never cut short: a
			// panBy now would cancel it and leave the map where it started. Reframe once it lands.
			if (map.isMoving()) { map.once('moveend', function () { reframe(was); }); return; }
			var now = padding(), w = map.getContainer().clientWidth, h = map.getContainer().clientHeight;
			var dx = (was.left + (w - was.left - was.right) / 2) - (now.left + (w - now.left - now.right) / 2);
			var dy = (was.top + (h - was.top - was.bottom) / 2) - (now.top + (h - now.top - now.bottom) / 2);
			map.setPadding(now);
			if (Math.abs(dx) > 1 || Math.abs(dy) > 1) map.panBy([dx, dy], { duration: 350 });
		}

		// ── expanded: a profile in full, beside the map ──
		var PROFILE = /^\/(building|owner|p|d|s)\//, expanded = null;
		var expandBtn = panel.querySelector('[data-mapshell-expand]');
		var mapTitle = (stage.querySelector('.db-mapshell-title') || {}).textContent || 'Map';
		function isProfile(a) {
			try { var u = new URL(a.getAttribute('href'), location.href); return u.origin === location.origin && PROFILE.test(u.pathname); }
			catch (e) { return false; }
		}
		function profileLink() {
			return Array.prototype.find.call(body.querySelectorAll('a[href]'), isProfile) || null;
		}
		function el(tag, cls, text) { var n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; }
		function iconBtn(icon, label) {
			var b = el('button', 'db-mapshell-icon'); b.type = 'button'; b.title = label; b.setAttribute('aria-label', label);
			var i = el('i', 'bi bi-' + icon); i.setAttribute('aria-hidden', 'true'); b.appendChild(i); return b;
		}
		function expand(href, label) {
			var url = new URL(href, location.href), page = url.toString();
			url.searchParams.set('embed', 'map');
			var was = padding();
			if (!expanded) expanded = { nodes: Array.prototype.slice.call(body.childNodes) };
			expanded.loads = 0;
			var bar = el('div', 'db-mapshell-xbar'), back = iconBtn('arrow-left', 'Back');
			var crumb = el('div', 'db-mapshell-xcrumb'), here = el('span', 'db-mapshell-xhere', (label || '').trim() || 'Profile');
			crumb.appendChild(el('span', null, mapTitle.trim()));
			var sep = el('i', 'bi bi-chevron-right'); sep.setAttribute('aria-hidden', 'true'); crumb.appendChild(sep); crumb.appendChild(here);
			var own = el('a', 'db-mapshell-icon'); own.href = page; own.target = '_blank'; own.rel = 'noopener';
			own.title = 'Open as its own page (to bookmark or share)'; own.setAttribute('aria-label', own.title);
			var oi = el('i', 'bi bi-box-arrow-up-right'); oi.setAttribute('aria-hidden', 'true'); own.appendChild(oi);
			var shrink = iconBtn('arrows-angle-contract', 'Back to the short panel'), x = iconBtn('x-lg', 'Close');
			[back, crumb, own, shrink, x].forEach(function (n) { bar.appendChild(n); });
			var frame = el('iframe', 'db-mapshell-frame'); frame.title = (label || 'Profile').trim(); frame.src = url.toString();
			frame.addEventListener('load', function () { if (expanded) expanded.loads++; });
			back.addEventListener('click', function () { if (expanded && expanded.loads > 1) frame.contentWindow.history.back(); else collapse(); });
			shrink.addEventListener('click', collapse);
			x.addEventListener('click', close);
			expanded.here = here; expanded.own = own;
			body.replaceChildren(bar, frame);
			panel.classList.add('is-wide'); stage.classList.add('is-expanded');
			panel.hidden = false; expandBtn.hidden = true; setSheet(false);
			reframe(was);
		}
		function collapse() {
			if (!expanded) return;
			var was = padding();
			body.replaceChildren.apply(body, expanded.nodes);
			expanded = null;
			panel.classList.remove('is-wide'); stage.classList.remove('is-expanded');
			expandBtn.hidden = !profileLink();
			reframe(was);
		}
		// the embedded page names itself (js/db-embed.js): the trail and "open as its own page" follow it
		window.addEventListener('message', function (e) {
			if (e.origin !== location.origin || !e.data || e.data.type !== 'db-embed' || !expanded) return;
			if (e.data.title) expanded.here.textContent = String(e.data.title);
			if (e.data.url) expanded.own.href = String(e.data.url);
		});
		// a profile link in the compact panel opens it expanded; a modifier keeps the browser's own new tab
		body.addEventListener('click', function (e) {
			if (expanded || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
			var a = e.target.closest && e.target.closest('a[href]');
			if (!a || a.target === '_blank' || !isProfile(a)) return;
			e.preventDefault();
			expand(a.href, a.textContent);
		});
		expandBtn.addEventListener('click', function () { var a = profileLink(); if (a) expand(a.href, a.textContent); });

		function open(nodes) {
			if (expanded) { expanded = null; panel.classList.remove('is-wide'); stage.classList.remove('is-expanded'); }
			body.replaceChildren.apply(body, nodes);
			panel.hidden = false;
			panel.scrollTop = 0;
			expandBtn.hidden = !profileLink();
			setSheet(false);
			pad();
		}
		function close() {
			if (panel.hidden) return;
			if (expanded) { expanded = null; panel.classList.remove('is-wide'); stage.classList.remove('is-expanded'); }
			panel.hidden = true;
			pad();
			closers.forEach(function (fn) { fn(); });
		}
		panel.querySelector('[data-mapshell-close]').addEventListener('click', close);

		// phone: Layers opens the card's sections as a sheet
		function setSheet(on) {
			side.classList.toggle('is-open', on);
			layersBtn.setAttribute('aria-expanded', on ? 'true' : 'false');
		}
		layersBtn.addEventListener('click', function () { setSheet(!side.classList.contains('is-open')); pad(); });

		// About: a dialog of the page's sources
		var aboutBtn = stage.querySelector('[data-mapshell-about]');
		if (about && about.showModal) {
			aboutBtn.addEventListener('click', function () { about.showModal(); });
			about.querySelector('[data-mapshell-about-close]').addEventListener('click', function () { about.close(); });
			about.addEventListener('click', function (e) { if (e.target === about) about.close(); });
		} else {
			aboutBtn.hidden = true;
		}

		// Share: the address already holds the view (the map's #zoom/lat/lng); copy it
		var shareBtn = stage.querySelector('[data-mapshell-share]');
		shareBtn.addEventListener('click', function () {
			var url = window.location.href;
			var done = function () { say('Link copied'); shareBtn.classList.add('is-done'); setTimeout(function () { shareBtn.classList.remove('is-done'); }, 1800); };
			if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(url).then(done, function () { window.prompt('Copy this link', url); });
			else window.prompt('Copy this link', url);
		});

		// a layer group (<x-db.map-layer>): its head opens and closes it; its switch turns it on and off
		function members(g) {
			return Array.prototype.slice.call(g.querySelectorAll('.db-mapshell-layer-body input[type=checkbox]:not([data-mapshell-sub])'));
		}
		stage.querySelectorAll('[data-mapshell-layer]').forEach(function (g) {
			var btn = g.querySelector('.db-mapshell-layer-open'), body = g.querySelector('.db-mapshell-layer-body');
			var sw = g.querySelector('.db-mapshell-switch'), isSet = g.hasAttribute('data-mapshell-set'), was = [];
			btn.addEventListener('click', function () {
				var open = body.hidden;
				body.hidden = !open;
				btn.setAttribute('aria-expanded', open ? 'true' : 'false');
				g.classList.toggle('is-open', open);
			});
			function dim() { g.classList.toggle('is-off', !sw.checked); }
			if (!isSet) { sw.addEventListener('change', dim); dim(); return; }
			if (!members(g).length) { sw.checked = false; sw.disabled = true; dim(); return; }   // nothing to show this month
			// a set: off remembers which of its layers were on and turns them off; on brings those back (or the first)
			function sync() { sw.checked = members(g).some(function (b) { return b.checked; }); dim(); }
			sw.addEventListener('change', function () {
				var on = sw.checked, boxes = members(g);
				if (!on) was = boxes.filter(function (b) { return b.checked; });
				var turn = on ? (was.length ? was : boxes.slice(0, 1)) : was;
				turn.forEach(function (b) { if (b.checked !== on) { b.checked = on; b.dispatchEvent(new Event('change', { bubbles: true })); } });
				sync();
			});
			members(g).forEach(function (b) { b.addEventListener('change', sync); });
			sync();
		});

		// a collapsible group says how many of its switches are on
		function counts() {
			stage.querySelectorAll('[data-mapshell-set]').forEach(function (g) {
				var c = g.querySelector('[data-mapshell-count]'), n = members(g).filter(function (b) { return b.checked; }).length;
				if (c) c.textContent = n ? n + ' on' : '';
			});
			stage.querySelectorAll('details.db-mapshell-group').forEach(function (g) {
				var c = g.querySelector('[data-mapshell-count]');
				if (!c) return;
				var n = g.querySelectorAll('input[type=checkbox]:checked:not([data-mapshell-sub])').length;
				c.textContent = n ? n + ' on' : '';
			});
		}
		stage.addEventListener('change', counts);
		counts();

		function say(text) { if (status) status.textContent = text; }

		// the footer's report button stands in for the page's report bar, which a map page hides; only where it exists
		var report = stage.querySelector('.db-mapshell-foot-report');
		if (report && document.getElementById('dbReportPanel')) report.hidden = false;

		// the footer scrolls sideways on a phone with no scrollbar: a fade marks the side that has more (design review
		// 2026-12-03, m14: "Data f…" read as cut off, not as more to scroll to)
		var foot = stage.querySelector('.db-mapshell-foot');
		function footEdges() {
			if (!foot) return;
			var room = foot.scrollWidth - foot.clientWidth;
			foot.classList.toggle('is-more-start', room > 1 && foot.scrollLeft > 1);
			foot.classList.toggle('is-more-end', room > 1 && foot.scrollLeft < room - 1);
		}
		if (foot) {
			foot.addEventListener('scroll', footEdges, { passive: true });
			window.addEventListener('resize', footEdges);
			footEdges();
		}

		// the boundaries menu: its button names what is drawn ("School Districts", "2 shown"); a click elsewhere closes it
		var bounds = stage.querySelector('[data-mapshell-bounds]');
		function boundsLabel() {
			if (!bounds) return;
			var on = Array.prototype.filter.call(bounds.querySelectorAll('[data-boundary], [data-boundary-tile]'), function (b) { return b.checked && !b.closest('label').hidden; });
			bounds.querySelector('[data-mapshell-bounds-on]').textContent = on.length === 0 ? 'None' : on.length === 1 ? on[0].dataset.label : on.length + ' shown';
		}
		// the list opens beside the card (a phone: a sheet, by CSS): fixed, so placed from the button when it opens
		function placeBounds() {
			if (!bounds || !bounds.open || PHONE.matches) return;
			var m = bounds.querySelector('.db-mapshell-bounds-menu'), btn = bounds.querySelector('summary').getBoundingClientRect();
			var card = side.getBoundingClientRect(), room = window.innerHeight - btn.top - 48;
			m.style.left = Math.round(card.right + 8) + 'px';
			m.style.top = Math.round(btn.top) + 'px';
			m.style.maxHeight = Math.max(240, Math.min(560, room)) + 'px';
		}
		if (bounds) {
			bounds.addEventListener('toggle', placeBounds);
			window.addEventListener('resize', placeBounds);
			bounds.addEventListener('change', boundsLabel);
			document.addEventListener('click', function (e) { if (bounds.open && !bounds.contains(e.target)) bounds.open = false; });
			boundsLabel();
		}

		// the menu's tiled boundaries (PUMAs, courts, fire, school zones: the monthly admin tiles) are the shell's to draw,
		// in the theme's boundary style and each in its own colour, beneath the page's points and the basemap's names
		function tiledBoundaries() {
			var T = window.DBMapTheme, file = (window.DB_OVERLAYS || {}).admin;
			stage.querySelectorAll('[data-tile-swatch]').forEach(function (s) { var c = T.category(+s.dataset.tileSwatch + 3); s.style.borderColor = c; s.style.backgroundColor = c; });
			stage.querySelectorAll('[data-boundary-tile]').forEach(function (box) {
				var layer = box.dataset.boundaryTile, id = 'db-bt-' + layer, c = T.category(+box.dataset.i + 3), added = false;
				function show(on) {
					if (on && !added) {
						if (!window.DBBasemap.tileSource(map, 'db-ovl-admin', file)) { box.checked = false; box.closest('label').hidden = true; boundsLabel(); return; }
						var src = { source: 'db-ovl-admin', 'source-layer': layer }, below = window.DBBasemap.beneathLabels(map);
						map.addLayer(Object.assign({ id: id + '-fill', type: 'fill', paint: { 'fill-color': c, 'fill-opacity': T.boundary.fill } }, src), below);
						map.addLayer(Object.assign({ id: id + '-line', type: 'line', paint: { 'line-color': c, 'line-width': T.boundary.line } }, src), below);
						added = true;
					}
					if (added) ['-fill', '-line'].forEach(function (s) { map.setLayoutProperty(id + s, 'visibility', on ? 'visible' : 'none'); });
				}
				show(box.checked);
				box.addEventListener('change', function () { show(box.checked); });
			});
		}

		// Escape closes the topmost thing: About (the dialog does), the boundaries menu, then the phone sheet, then the panel
		document.addEventListener('keydown', function (e) {
			if (e.key !== 'Escape' || e.defaultPrevented || (about && about.open)) return;   // a list that closed itself took it
			if (bounds && bounds.open) { bounds.open = false; bounds.querySelector('summary').focus(); return; }
			if (expanded) { collapse(); return; }
			if (side.classList.contains('is-open')) { setSheet(false); layersBtn.focus(); pad(); }
			else close();
		});

		window.addEventListener('resize', fit);
		if (PHONE.addEventListener) PHONE.addEventListener('change', fit);
		fit();

		return {
			stage: stage,
			attach: function (m) {
				map = m;
				fit();
				if (m.loaded()) tiledBoundaries(); else m.once('load', tiledBoundaries);
				// a page may tick boundaries itself on load (?layers=, a preset it computes): the label catches up once drawn
				m.once('idle', boundsLabel);
				// a tap on the map closes the phone's Layers sheet
				m.on('click', function () { if (side.classList.contains('is-open')) { setSheet(false); pad(); } });
				return this;
			},
			open: open, close: close, say: say, fit: fit, counts: counts, boundsLabel: boundsLabel,
			expand: expand, collapse: collapse, isExpanded: function () { return !!expanded; },
			isOpen: function () { return !panel.hidden; },
			onClose: function (fn) { closers.push(fn); return this; }
		};
	}

	// ── the compact panel's parts (owner, 2026-11-19: no scroll on a standard desktop; the rest is one Expand away).
	// Every text is DOM text. A value may be a node (a link) or text.
	function n(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
	// a building's BIN (B000000 is a lot without one) and a lot's BBL, as their digits, or null
	function okBin(v) { v = String(v == null ? '' : v).replace(/\.0+$/, ''); return /^[1-5](?!000000)\d{6}$/.test(v) ? v : null; }
	function okBbl(v) { v = String(v == null ? '' : v).replace(/\.0+$/, ''); return /^[1-5]\d{9}$/.test(v) ? v : null; }
	// A name or an address in normal case: ONE rule, js/db-display-case.js (loaded in every page's head, sub/head),
	// the twin of api/modules/displaycase.py and App\Custom\DisplayCase. Missing, the City's text is shown as it is.
	var displayCase = window.DBDisplayCase || { name: function (s) { return s; }, address: function (s) { return s; } };
	function placeLabel(address, bin, bbl) {
		var a = address == null ? '' : String(address).trim();
		return a ? displayCase.address(a) : (okBin(bin) ? 'BIN ' + okBin(bin) : okBbl(bbl) ? 'Lot ' + okBbl(bbl) : '');
	}
	function placeIds(bin, bbl) {
		return [okBin(bin) ? 'BIN ' + okBin(bin) : null, okBbl(bbl) ? 'BBL ' + okBbl(bbl) : null].filter(Boolean).join(' · ');
	}
	function put(e, v) { if (v == null) return e; if (v.nodeType) e.appendChild(v); else e.textContent = String(v); return e; }
	var ui = {
		/** a small heading inside a panel */
		h: function (text) { return n('h3', 'db-mp-h', text); },
		/** up to four figures as tiles: [[value, label], …] */
		stats: function (items) {
			var g = n('div', 'db-mp-stats');
			items.filter(function (i) { return i && i[0] != null && i[0] !== ''; }).slice(0, 4).forEach(function (i) {
				var t = n('div', 'db-mp-stat'); put(t.appendChild(n('b')), i[0]); t.appendChild(n('span', null, i[1])); g.appendChild(t);
			});
			return g;
		},
		/** facts two to a row: [[label, value], …]; an empty value is left out */
		facts: function (rows) {
			var dl = n('dl', 'db-mp-facts');
			rows.filter(function (r) { return r && r[1] != null && r[1] !== ''; }).forEach(function (r) {
				dl.appendChild(n('dt', null, r[0])); put(dl.appendChild(n('dd')), r[1]);
			});
			return dl;
		},
		/**
		 * A building or lot by its MAIN ADDRESS (owner, 2026-11-30: the address leads; BIN and BBL follow as a small
		 * grey line, for DOB and Finance lookups). The address is the one the building page's title uses, joined into
		 * the map's data when it is built (api/modules/mainaddress.py), never looked up on a click. Without one, "BIN n"
		 * or "Lot BBL" leads, as before. `href` links the lead. Returns a node for facts(), list() or a heading.
		 */
		place: function (address, bin, bbl, href) {
			var w = n('span', 'db-place'), lead = placeLabel(address, bin, bbl);
			var a = href ? n('a', null, lead) : n('span', null, lead); if (href) a.href = href;
			w.appendChild(a);
			var ids = placeIds(bin, bbl);
			if (ids && ids !== lead) w.appendChild(n('span', 'db-place-ids', ids));
			return w;
		},
		/** the lead alone, as text: the address, else "BIN n", else "Lot BBL" */
		placeLabel: function (address, bin, bbl) { return placeLabel(address, bin, bbl); },
		/** a name the City publishes in capitals (an owner, "THE HENDRIK CONDOMINIUM"), in normal case, as text */
		name: function (s) { return displayCase.name(s); },
		/** an address in normal case, as text ("W 72ND ST" -> "W 72nd St"); a building's lead is placeLabel() */
		address: function (s) { return displayCase.address(s); },
		/** the second line alone, as text: "BIN n · BBL m" (either may be missing) */
		placeIds: function (bin, bbl) { return placeIds(bin, bbl); },
		/** links as chips: [[text, href], …]; a chip without a page is plain text */
		chips: function (items) {
			var w = n('div', 'db-mp-chips');
			items.forEach(function (i) { var c = i[1] ? n('a', 'db-mp-chip', i[0]) : n('span', 'db-mp-chip', i[0]); if (i[1]) c.href = i[1]; w.appendChild(c); });
			return w;
		},
		/** one line per item, at most `max`, then "N more" (its own text, or a node) */
		list: function (items, max, more) {
			var ul = n('ul', 'db-mp-list');
			items.slice(0, max).forEach(function (i) {
				var li = n('li'); put(li.appendChild(n('span', 'db-mp-list-main')), i[0]);
				if (i[1] != null) put(li.appendChild(n('span', 'db-mp-list-side')), i[1]);
				ul.appendChild(li);
			});
			if (items.length > max) { var li = n('li', 'db-mp-more'); put(li, more || (items.length - max).toLocaleString() + ' more'); ul.appendChild(li); }
			return ul;
		}
	};

	window.DBMapShell = { mount: mount, ui: ui };
})();
