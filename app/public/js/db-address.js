/**
 * Address matching, ONE owner (owner, 2026-11-12): NYC Planning's GeoSearch, the City's own
 * address list, as you type. Used by "Where I live" (my/partials/where-i-live) and the map
 * (/map). Each match carries its building (BIN), lot (BBL) and point, so a pick can open the
 * building, its owner or the map there without a second lookup.
 *
 *   DBAddress.attach(input, listEl, { onPick: function (m) {…} })   // the as-you-type list
 *   DBAddress.search('250 broadway').then(function (m) {…})         // best match, or null
 *
 * A match: { label, street, where, bin, bbl, lng, lat }. The list is the design system's
 * `.db-suggest-item` rows; the input is a combobox (arrows, Enter, Escape), and a stale answer
 * (an older keystroke's) is dropped.
 */
(function () {
	var GEOSEARCH = 'https://geosearch.planninglabs.nyc/v2/';

	// the street as every page and map shows an address: ONE rule, js/db-display-case.js (owner, 2026-12-04; was a
	// title case of its own: "Avenue Of The Americas", "Mcdonald Avenue")
	function streetCase(s) { s = String(s || ''); return window.DBDisplayCase ? window.DBDisplayCase.address(s) : s; }

	function matches(d) {
		var out = [];
		((d && d.features) || []).forEach(function (f) {
			var p = f.properties || {}, pad = (p.addendum && p.addendum.pad) || {};
			if (!p.housenumber || !p.street || !p.borough) return;
			var street = p.housenumber + ' ' + streetCase(p.street);
			var c = (f.geometry && f.geometry.coordinates) || [];
			out.push({ label: street + ', ' + p.borough, street: street, where: p.borough + (p.postalcode ? ' ' + p.postalcode : ''),
				bin: pad.bin, bbl: pad.bbl, lng: c[0], lat: c[1] });
		});
		return out;
	}

	function search(q) {
		return fetch(GEOSEARCH + 'search?size=1&text=' + encodeURIComponent(q))
			.then(function (r) { return r.json(); })
			.then(function (d) { return matches(d)[0] || null; });
	}

	function attach(input, dd, opts) {
		opts = opts || {};
		var items = [], active = -1, timer = null, seq = 0, picked = null;
		var idBase = dd.id || 'dbAddressSuggest';

		function close() { dd.hidden = true; dd.innerHTML = ''; items = []; active = -1; input.setAttribute('aria-expanded', 'false'); }
		function setActive(i) {
			if (items[active]) { items[active].classList.remove('is-active'); items[active].setAttribute('aria-selected', 'false'); }
			active = i;
			if (items[active]) {
				items[active].classList.add('is-active'); items[active].setAttribute('aria-selected', 'true');
				items[active].scrollIntoView({ block: 'nearest' });
				input.setAttribute('aria-activedescendant', items[active].id);
			}
		}
		function pick(m) {
			picked = m; input.value = m.label; close();
			if (opts.onPick) opts.onPick(m);
		}
		function render(list) {
			if (!list.length) { close(); return; }
			dd.innerHTML = ''; items = []; active = -1;
			list.forEach(function (m, i) {
				var b = document.createElement('button');
				b.type = 'button'; b.className = 'db-suggest-item'; b.id = idBase + i;
				b.setAttribute('role', 'option'); b.setAttribute('aria-selected', 'false'); b.tabIndex = -1;
				var t = document.createElement('span'); t.className = 'db-suggest-title'; t.textContent = m.street;
				var w = document.createElement('span'); w.className = 'db-suggest-meta'; w.textContent = m.where;
				b.appendChild(t); b.appendChild(w);
				b.addEventListener('mousedown', function (e) { e.preventDefault(); pick(m); });
				dd.appendChild(b); items.push(b);
			});
			dd.hidden = false; input.setAttribute('aria-expanded', 'true');
		}
		function suggest(q) {
			var mine = ++seq;
			fetch(GEOSEARCH + 'autocomplete?text=' + encodeURIComponent(q))
				.then(function (r) { return r.json(); })
				.then(function (d) {
					if (mine !== seq) return;                                   // a newer keystroke won
					var seen = {}, list = [];
					matches(d).forEach(function (m) {
						if (seen[m.label] || list.length >= 6) return;
						seen[m.label] = 1; list.push(m);
					});
					render(list);
				})
				.catch(function () { if (mine === seq) close(); });
		}
		input.setAttribute('role', 'combobox');
		input.setAttribute('aria-autocomplete', 'list');
		input.setAttribute('aria-expanded', 'false');
		input.setAttribute('aria-controls', dd.id);
		input.addEventListener('input', function () {
			picked = null; clearTimeout(timer);
			var q = input.value.trim();
			if (q.length < 3) { seq++; close(); return; }
			timer = setTimeout(function () { suggest(q); }, 200);
		});
		input.addEventListener('keydown', function (e) {
			if (dd.hidden) return;
			if (e.key === 'ArrowDown') { e.preventDefault(); setActive(Math.min(active + 1, items.length - 1)); }
			else if (e.key === 'ArrowUp') { e.preventDefault(); setActive(Math.max(active - 1, 0)); }
			else if (e.key === 'Enter' && active > -1) { e.preventDefault(); items[active].dispatchEvent(new MouseEvent('mousedown')); }
			else if (e.key === 'Escape') { close(); }
		});
		input.addEventListener('blur', function () { setTimeout(close, 100); });
		return { picked: function () { return picked; }, close: close };
	}

	// the nearest address to a point (What's here), with how far it is: { label, street, where, bin, bbl, lng, lat, metres }
	function reverse(lng, lat) {
		return fetch(GEOSEARCH + 'reverse?size=1&point.lon=' + encodeURIComponent(lng) + '&point.lat=' + encodeURIComponent(lat))
			.then(function (r) { return r.json(); })
			.then(function (d) {
				var m = matches(d)[0], f = d && d.features && d.features[0];
				if (!m) return null;
				m.metres = f && f.properties && f.properties.distance != null ? Math.round(f.properties.distance * 1000) : null;
				return m;
			});
	}

	window.DBAddress = { GEOSEARCH: GEOSEARCH, matches: matches, search: search, reverse: reverse, attach: attach };
})();
