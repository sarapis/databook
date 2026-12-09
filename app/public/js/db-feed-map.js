/**
 * DBFeedMap: the Feed's map (docs/WORKSPACE-PLAN.md §2), the ONE owner of how an update becomes a pin, used by the
 * small map beside the Feed (/my) and by "Your feed on the map" (/my/map). Both pages are the person's own
 * and no-store; the data is App\Custom\FeedMap::of.
 *
 *   var fm = DBFeedMap.draw(map, data, { onPick: function (id) {…} });  // after the map's 'load'
 *   fm.light(id);      // light one update's pin (null: none)
 *   fm.show(id);       // fly to it and light it
 *   fm.fit();          // frame every pin and Home's circle
 *
 * Pins are numbered HTML markers (the update's place in the list), so they are buttons a keyboard reaches and a
 * screen reader names; selecting one calls onPick. No hover pop-ups (they fail on touch and cover the next items).
 * Home is a marker of its own; its near-me circle is drawn only when the person follows what happens near it.
 * Colours and weights come from the design tokens and DBMapTheme, never typed here.
 */
(function () {
	'use strict';
	var MILE_DEG_LAT = 1 / 69.0;

	function circle(lat, lng, miles) {
		var ring = [], dLat = miles * MILE_DEG_LAT, dLng = dLat / Math.cos(lat * Math.PI / 180);
		for (var i = 0; i <= 64; i++) {
			var a = (i / 64) * 2 * Math.PI;
			ring.push([lng + dLng * Math.cos(a), lat + dLat * Math.sin(a)]);
		}
		return { type: 'Feature', properties: {}, geometry: { type: 'Polygon', coordinates: [ring] } };
	}

	function draw(map, data, opts) {
		opts = opts || {};
		var T = window.DBMapTheme, markers = {}, lit = null, b = new maplibregl.LngLatBounds();
		(data.pins || []).forEach(function (p) {
			var el = document.createElement('button');
			el.type = 'button';
			el.className = 'db-feed-pin';
			el.textContent = String(p.n);
			el.setAttribute('aria-label', 'Update ' + p.n + ' on the map');
			el.addEventListener('click', function (e) { e.stopPropagation(); if (opts.onPick) opts.onPick(p.id); });
			markers[p.id] = { m: new maplibregl.Marker({ element: el }).setLngLat([p.lng, p.lat]).addTo(map), el: el, p: p };
			b.extend([p.lng, p.lat]);
		});
		var h = data.home;
		if (h) {
			if (h.radius && T) {
				var under = window.DBBasemap ? DBBasemap.beneathLabels(map) : undefined;
				map.addSource('db-feed-near', { type: 'geojson', data: circle(h.lat, h.lng, h.radius) });
				map.addLayer({ id: 'db-feed-near-fill', type: 'fill', source: 'db-feed-near',
					paint: { 'fill-color': T.primary(), 'fill-opacity': T.shape.fill } }, under);
				map.addLayer({ id: 'db-feed-near', type: 'line', source: 'db-feed-near',
					paint: { 'line-color': T.primary(), 'line-width': T.shape.line, 'line-dasharray': T.dash } }, under);
				circle(h.lat, h.lng, h.radius).geometry.coordinates[0].forEach(function (c) { b.extend(c); });
			}
			var home = document.createElement('span');
			home.className = 'db-feed-home';
			home.innerHTML = '<i class="bi bi-house-door-fill" aria-hidden="true"></i>';
			home.setAttribute('role', 'img');
			home.setAttribute('aria-label', h.name + (h.radius ? ', and the ' + h.radius + '-mile circle you follow around it' : ''));
			new maplibregl.Marker({ element: home }).setLngLat([h.lng, h.lat]).addTo(map);
			b.extend([h.lng, h.lat]);
		}
		function light(id) {
			if (lit && markers[lit]) markers[lit].el.classList.remove('is-lit');
			lit = id;
			if (id && markers[id]) markers[id].el.classList.add('is-lit');
		}
		function fit() {
			if (b.isEmpty()) return;
			var ne = b.getNorthEast(), sw = b.getSouthWest();
			if (ne.lat === sw.lat && ne.lng === sw.lng) map.jumpTo({ center: ne, zoom: 15 });
			else map.fitBounds(b, { padding: 28, maxZoom: 16, duration: 0 });
		}
		function show(id) {
			if (!markers[id]) return;
			light(id);
			map.flyTo({ center: [markers[id].p.lng, markers[id].p.lat], zoom: Math.max(map.getZoom(), 15) });
		}
		fit();
		return { light: light, show: show, fit: fit, has: function (id) { return !!markers[id]; } };
	}

	window.DBFeedMap = { draw: draw, circle: circle };
})();
