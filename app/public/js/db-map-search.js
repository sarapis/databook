/**
 * DBMapSearch: the ONE search box of Databook's maps (docs/MAPS-DESIGN.md §2.1, §6 row 0; owner, 2026-11-19).
 * One box finds what the map can show, grouped by kind, as you type:
 *
 *   - built in, on every map:
 *       coordinates   "40.7505, -73.9934"
 *       districts     by number: "Community District 304", "Brooklyn CB 4", "council 16", "school district 2",
 *                     "precinct 75", "assembly 65", "senate 59", "congress 10", "battalion 7", "11201";
 *                     read from each set's bounding-box index (map-tiles/boundary-<code>-<stamp>.json), so a
 *                     district is found without a request to the api
 *       addresses     NYC Planning's GeoSearch (DBAddress), the City's own address list
 *   - the map's own kinds, as providers: { label, icon, kind, find(q) -> [item] | Promise<[item]> }
 *
 * An item is { label, sub, go() }: picking it (click, Enter) runs go(). Enter with nothing highlighted picks the
 * first item. Arrows move, Escape closes the list (and only the list). Every text is DOM text.
 *
 *   DBMapSearch.attach({ map, input, list, providers: [...],
 *       onDistrict: function (code, id, name, bbox) {…},     // default: fit the map to it
 *       onPoint: function (lngLat, label, match) {…},         // default: fly there with a marker; match: an address's { bin, bbl }
 *       namesUrl: '/get/map/districts/find',                  // optional: districts by name too (neighborhoods, BIDs)
 *       select: { kind: function (id) {…} } });                 // optional: the map's own ?select= kinds
 *
 * ?select=kind:id in the address opens that thing on arrival (a page's "Open in Maps", MapPage::themeHref).
 */
(function () {
	'use strict';

	var BORO = { manhattan: '1', mn: '1', bronx: '2', bx: '2', brooklyn: '3', bk: '3', queens: '4', qn: '4', 'staten island': '5', si: '5' };
	// which words name which set; the first is how a result is labelled
	var SETS = [
		['cd', ['community district', 'community board', 'cd', 'cb']],
		['cc', ['council district', 'city council district', 'council', 'cc']],
		['sd', ['school district', 'sd']],
		['pp', ['police precinct', 'precinct', 'pct']],
		['fb', ['fire battalion', 'battalion']],
		['sa', ['assembly district', 'state assembly district', 'assembly', 'ad']],
		['ss', ['state senate district', 'senate district', 'state senate', 'senate']],
		['nycongress', ['congressional district', 'congress']],
		['zipcode', ['zip code', 'zip', 'zipcode']]
	];
	var TILES = location.origin + '/map-tiles/';

	function el(tag, text, attrs) {
		var n = document.createElement(tag);
		if (text != null) n.textContent = text;
		Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
		return n;
	}

	// ── districts by number, from the bounding-box indexes ──
	var indexes = {};
	function index(code) {
		if (indexes[code]) return indexes[code];
		var s = (window.DB_BOUNDARIES || {})[code];
		if (!s || !s.tiles) return (indexes[code] = Promise.resolve(null));
		return (indexes[code] = fetch(TILES + s.tiles.replace(/\.pmtiles$/, '.json'))
			.then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; }));
	}
	function districtQueries(q) {
		var s = q.toLowerCase().replace(/[#.,]/g, ' ').replace(/\s+/g, ' ').trim(), out = [];
		if (/^1[0-4]\d{3}$/.test(s)) return [['zipcode', s]];
		SETS.forEach(function (set) {
			set[1].forEach(function (w) {
				var m = new RegExp('^(?:(manhattan|mn|bronx|bx|brooklyn|bk|queens|qn|staten island|si) )?' + w.replace(/[-]/g, '\\-') + ' ?(\\d{1,3}|1\\d{4})$').exec(s);
				if (!m) return;
				var n = m[2];
				if (set[0] === 'cd') {
					if (m[1]) n = BORO[m[1]] + ('0' + (+n)).slice(-2);
					else if (n.length < 3) return;                                     // "cd 4" names no borough
				}
				out.push([set[0], String(+n === +n && set[0] !== 'zipcode' && set[0] !== 'cd' ? +n : n)]);
			});
		});
		return out.filter(function (x, i) { return out.findIndex(function (y) { return y[0] === x[0] && y[1] === x[1]; }) === i; });
	}
	function districtName(code, id) {
		var s = (window.DB_BOUNDARIES || {})[code] || {}, one = String(s.label || code).replace(/s(\s*\(.*\))?$/, '$1');
		if (code === 'cd') {
			var b = { '1': 'Manhattan', '2': 'Bronx', '3': 'Brooklyn', '4': 'Queens', '5': 'Staten Island' }[id.charAt(0)];
			return b ? b + ' Community District ' + (+id.slice(1)) : 'Community District ' + id;
		}
		return one + ' ' + id;
	}
	function findDistricts(q) {
		var want = districtQueries(q);
		if (!want.length) return Promise.resolve([]);
		return Promise.all(want.map(function (w) {
			return index(w[0]).then(function (ix) {
				var bbox = ix && ix[w[1]];
				return bbox ? { code: w[0], id: w[1], name: districtName(w[0], w[1]), bbox: bbox } : null;
			});
		})).then(function (r) { return r.filter(Boolean); });
	}

	// ── coordinates ──
	function findPoint(q) {
		var m = /^\s*(-?\d{1,3}\.\d+)\s*[, ]\s*(-?\d{1,3}\.\d+)\s*$/.exec(q);
		if (!m) return null;
		var a = +m[1], b = +m[2], lat = a, lng = b;
		if (a < 0 && b > 0) { lat = b; lng = a; }                                   // "-73.99, 40.75"
		if (lat < 40.4 || lat > 41 || lng < -74.3 || lng > -73.6) return null;     // New York City only
		return [lng, lat];
	}

	function attach(o) {
		var map = o.map, input = o.input, list = o.list, providers = o.providers || [];
		var items = [], active = -1, seq = 0, timer = null, marker = null;
		var idBase = list.id || 'dbMapSearch';

		function onPoint(ll, label, match) {
			if (o.onPoint) return o.onPoint(ll, label, match);   // match: the address's own { bin, bbl } when it is one
			if (marker) marker.remove();
			marker = new maplibregl.Marker({ color: window.DBMapTheme ? DBMapTheme.primary() : undefined }).setLngLat(ll).addTo(map);
			map.flyTo({ center: ll, zoom: Math.max(map.getZoom(), 16), essential: true });
		}
		function onDistrict(d) {
			if (o.onDistrict) return o.onDistrict(d.code, d.id, d.name, d.bbox);
			map.fitBounds([[d.bbox[0], d.bbox[1]], [d.bbox[2], d.bbox[3]]], { padding: 40, essential: true });
		}

		function close() { list.hidden = true; list.replaceChildren(); items = []; active = -1; input.setAttribute('aria-expanded', 'false'); input.removeAttribute('aria-activedescendant'); }
		function setActive(i) {
			if (items[active]) { items[active].classList.remove('is-active'); items[active].setAttribute('aria-selected', 'false'); }
			active = i;
			if (items[active]) {
				items[active].classList.add('is-active'); items[active].setAttribute('aria-selected', 'true');
				items[active].scrollIntoView({ block: 'nearest' });
				input.setAttribute('aria-activedescendant', items[active].id);
			}
		}
		function pick(it) { input.value = it.label; close(); it.go(); }
		function render(groups) {
			list.replaceChildren(); items = []; active = -1;
			groups.forEach(function (g) {
				if (!g.items.length) return;
				var head = el('div', g.label, { class: 'db-suggest-group', role: 'presentation' });
				if (g.icon) head.prepend(el('i', null, { class: 'bi bi-' + g.icon, 'aria-hidden': 'true' }));
				list.appendChild(head);
				g.items.forEach(function (it) {
					var b = el('button', null, { type: 'button', class: 'db-suggest-item', id: idBase + '-' + items.length,
						role: 'option', 'aria-selected': 'false', tabindex: '-1' });
					b.appendChild(el('span', it.label, { class: 'db-suggest-title' }));
					if (it.sub) b.appendChild(el('span', it.sub, { class: 'db-suggest-meta' }));
					b.addEventListener('mousedown', function (e) { e.preventDefault(); pick(it); });
					b._item = it;
					list.appendChild(b); items.push(b);
				});
			});
			if (!items.length) {
				list.appendChild(el('div', 'Nothing on this map matches “' + input.value.trim() + '”.', { class: 'db-suggest-none', role: 'presentation' }));
			}
			list.hidden = false; input.setAttribute('aria-expanded', 'true');
		}

		function run(q) {
			var mine = ++seq, groups = [];
			var pt = findPoint(q);
			if (pt) groups.push({ label: 'Point', icon: 'geo-alt', items: [{ label: pt[1].toFixed(5) + ', ' + pt[0].toFixed(5), sub: 'Go to these coordinates', go: function () { onPoint(pt, null); } }] });
			var asks = providers.map(function (p) {
				return Promise.resolve().then(function () { return p.find(q); }).catch(function () { return []; })
					.then(function (r) { return { label: p.label, icon: p.icon, items: (r || []).slice(0, p.max || 6) }; });
			});
			asks.push(findDistricts(q).then(function (ds) {
				// by NAME too ("park slope", "times square bid"), where the map passes the api's lookup
				if (ds.length || !o.namesUrl || q.length < 3 || !/[a-z]{3}/i.test(q)) return ds;
				return fetch(o.namesUrl + '?q=' + encodeURIComponent(q)).then(function (r) { return r.json(); })
					.then(function (d) { return (d.results || []).map(function (x) { return { code: x.code, id: x.id, name: x.name, bbox: x.bbox }; }); })
					.catch(function () { return []; });
			}).then(function (ds) {
				return { label: 'Districts', icon: 'bounding-box-circles', items: ds.map(function (d) {
					return { label: d.name, sub: 'Show it on the map', go: function () { onDistrict(d); } };
				}) };
			}));
			if (q.length >= 3 && /[a-z]/i.test(q) && window.DBAddress) {
				asks.push(fetch(DBAddress.GEOSEARCH + 'autocomplete?text=' + encodeURIComponent(q)).then(function (r) { return r.json(); })
					.then(function (d) {
						var seen = {};
						return { label: 'Addresses', icon: 'geo', items: DBAddress.matches(d).filter(function (m) {
							if (seen[m.label]) return false; seen[m.label] = 1; return m.lng != null;
						}).slice(0, 5).map(function (m) {
							return { label: m.street, sub: m.where, go: function () { onPoint([m.lng, m.lat], m.label, m); } };
						}) };
					}).catch(function () { return { label: 'Addresses', items: [] }; }));
			}
			Promise.all(asks).then(function (rest) {
				if (mine !== seq) return;                                               // a newer keystroke won
				// a point first, then a district (it matched an explicit pattern: "council 16" means the district),
				// then the map's own kinds, then addresses
				var d = rest.splice(providers.length, 1);
				render(groups.concat(d, rest));
			});
		}

		input.setAttribute('role', 'combobox');
		input.setAttribute('aria-autocomplete', 'list');
		input.setAttribute('aria-expanded', 'false');
		input.setAttribute('aria-controls', list.id);
		list.setAttribute('role', 'listbox');
		input.addEventListener('input', function () {
			clearTimeout(timer);
			var q = input.value.trim();
			if (q.length < 2) { seq++; close(); return; }
			timer = setTimeout(function () { run(q); }, 180);
		});
		input.addEventListener('keydown', function (e) {
			if (e.key === 'ArrowDown' && items.length) { e.preventDefault(); setActive(Math.min(active + 1, items.length - 1)); }
			else if (e.key === 'ArrowUp' && items.length) { e.preventDefault(); setActive(Math.max(active - 1, 0)); }
			else if (e.key === 'Escape' && !list.hidden) { e.preventDefault(); close(); }   // the list only: the shell skips a handled Escape
		});
		var form = input.form;
		if (form) form.addEventListener('submit', function (e) {
			e.preventDefault();
			if (items.length) { pick((items[active] || items[0])._item); return; }
			var q = input.value.trim();
			if (q.length >= 2) { clearTimeout(timer); run(q); }
		});
		input.addEventListener('blur', function () { setTimeout(close, 150); });
		arrive();
		return { close: close, run: run };

		// ── arriving from a Databook page (owner, 2026-11-20: "Open in Maps"; docs/MAPS-DESIGN.md §2.8): ?select=kind:id
		//    opens the thing as the map's own search would. district:<code>:<id> fits and opens a district (the map's
		//    onDistrict); a provider's `kind` (school:K430, project:850HBMA4501D) runs that provider and picks its first
		//    match, waiting for the map's data (up to 10 s); o.select[kind] is a map's own (Buildings & Lots: lot, portfolio).
		function arrive() {
			var sel = new URLSearchParams(location.search).get('select') || '', at = sel.indexOf(':');
			if (at < 1) return;
			var kind = sel.slice(0, at), id = sel.slice(at + 1);
			if (!id) return;
			if (o.select && o.select[kind]) { o.select[kind](id); return; }
			if (kind === 'district') {
				var d = id.split(':');
				index(d[0]).then(function (ix) {
					var bbox = ix && ix[d[1]];
					if (!bbox) return;
					var name = districtName(d[0], d[1]);
					input.value = name;
					onDistrict({ code: d[0], id: d[1], name: name, bbox: bbox });
				});
				return;
			}
			var p = providers.filter(function (x) { return x.kind === kind; })[0];
			if (!p) return;
			(function attempt(n) {
				Promise.resolve().then(function () { return p.find(id); }).catch(function () { return []; }).then(function (r) {
					if (r && r.length) { input.value = r[0].label; r[0].go(); }
					else if (n < 20) setTimeout(function () { attempt(n + 1); }, 500);
				});
			})(0);
		}
	}

	window.DBMapSearch = { attach: attach, districtQueries: districtQueries, findPoint: findPoint };
})();
