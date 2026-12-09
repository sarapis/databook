/*
 * DBBasemap: the basemap every MapLibre map on Databook starts from (2026-11-17, replacing Mapbox GL and its
 * Mapbox light-v10 style, which loaded on an outside Mapbox account's token).
 *
 *   map = new maplibregl.Map({ container: 'map', style: DBBasemap.style(), center: …, zoom: … });
 *
 * Databook's own Protomaps basemap (the /map's PMTiles, light flavour) when the server found a tile set
 * (window.DB_BASEMAP, from App\Custom\MapTiles via sub/maplibre), else OpenStreetMap's raster tiles. The
 * style is complete when the map is created, so a page's `map.on('load')` and its own layers work unchanged.
 *
 * DBBasemap.FONT is the one font a page's own text layers use (the basemap's fonts are Noto Sans; a
 * text layer naming another font draws nothing).
 */
(function () {
	var TILES = location.origin + '/map-tiles/';
	var registered = false;

	function own() {
		var t = window.DB_BASEMAP;
		return !!(t && t.basemap && t.assets && window.maplibregl && window.pmtiles && window.basemaps);
	}

	function style() {
		if (own()) {
			var t = window.DB_BASEMAP;
			if (!registered) {
				maplibregl.addProtocol('pmtiles', new pmtiles.Protocol().tile);
				registered = true;
			}
			return {
				version: 8,
				glyphs: TILES + t.assets + '/fonts/{fontstack}/{range}.pbf',
				sprite: TILES + t.assets + '/sprites/v4/light',
				sources: {
					protomaps: { type: 'vector', url: 'pmtiles://' + TILES + t.basemap,
						attribution: '<a href="https://protomaps.com">Protomaps</a> &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' }
				},
				layers: basemaps.layers('protomaps', basemaps.namedFlavor('light'), { lang: 'en' })
			};
		}
		// No tile set: OpenStreetMap's tiles, greyed as /map greys them. Without glyphs a page's text
		// layers are skipped (MapLibre reports it), the shapes still draw.
		return { version: 8, sources: { base: { type: 'raster', tileSize: 256, maxzoom: 19,
			tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],
			attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' } },
			layers: [{ id: 'base', type: 'raster', source: 'base', paint: { 'raster-saturation': -0.85, 'raster-opacity': 0.85 } }] };
	}

	/** The id of the basemap's first label layer, to add a page's shapes BENEATH the street and place names
	 * (Mapbox's `settlement-label` did this; MapLibre refuses a layer placed before a missing id). None: on top. */
	function beneathLabels(map) {
		var layers = (map.getStyle() || {}).layers || [];
		for (var i = 0; i < layers.length; i++)
			if (layers[i].type === 'symbol' && layers[i].source === 'protomaps') return layers[i].id;
		return undefined;
	}

	/** The bounds of any GeoJSON (a geometry, a Feature or a FeatureCollection), or null when it has no points. */
	function bounds(gj) {
		var b = null;
		(function walk(c) {
			if (!Array.isArray(c)) return;
			if (typeof c[0] === 'number') {
				b = b ? b.extend([c[0], c[1]]) : new maplibregl.LngLatBounds([c[0], c[1]], [c[0], c[1]]);
				return;
			}
			c.forEach(walk);
		})((function coords(g) {
			if (!g) return [];
			if (g.type === 'FeatureCollection') return g.features.map(function (f) { return coords(f.geometry); });
			if (g.type === 'Feature') return coords(g.geometry);
			if (g.type === 'GeometryCollection') return g.geometries.map(coords);
			return g.coordinates;
		})(gj));
		return b;
	}

	/**
	 * A small page map (district, building, owner and "Where I live" pages; Leaflet until 2026-11-17): the
	 * basemap, a zoom control, and no scroll-wheel zoom, so the page scrolls past it. `opts` are MapLibre's
	 * own (`center` + `zoom`, or `bounds` + `fitBoundsOptions`); `onLoad(map)` adds the page's layers.
	 * ⚠ MapLibre's zoom is Leaflet's minus one (512-pixel tiles): Leaflet's 17 is 16 here.
	 */
	function small(container, opts, onLoad) {
		var map = new maplibregl.Map(Object.assign({
			container: container, style: style(), scrollZoom: false, dragRotate: false, pitchWithRotate: false,
			attributionControl: { compact: true }, maxZoom: 18
		}, opts || {}));
		map.touchZoomRotate.disableRotation();
		map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right');
		if (onLoad) map.on('load', function () { onLoad(map); });
		return map;
	}

	/**
	 * THE MAP THEME (2026-11-18): one set of colours and weights for every map on Databook, so /map, /districts,
	 * the district, building, owner and project pages read as one product. A page's paint reads from here;
	 * it types no width, opacity or colour of its own (test_maplibre_pages.py).
	 *
	 *   boundary  a SET of districts drawn together (/map's layers, /districts, a type's index page)
	 *   shape     the ONE district a page is about (its own page, "Where I live")
	 *   focus     the outline of a shape someone picked (/map ?focus=)
	 *   feature   a project's or school's own geometry (its line, area or point)
	 *   point     a dot that stands for a place (a project, a station, a building)
 *   ring      a ring around a point that is active now (a school building under construction)
	 *
	 * A district type keeps its colour on every map: script.js `zones`, the colours /districts and /map
	 * always used, with boroughs and tracts in greys. Anything else is the brand navy.
	 */
	var FONT = ['Noto Sans Regular'];
	function token(n) { return getComputedStyle(document.documentElement).getPropertyValue(n).trim(); }
	function colour(code) {
		var greys = { bb: token('--db-gray-700'), ct: token('--db-gray-500') };
		return (window.zones || {})[code] || greys[code] || token('--db-primary');
	}
	/** A colour darkened, keeping its hue, only as far as text in it needs to read on white (WCAG AA, 4.5:1):
	 * a light set colour (council green #9abe0c, congress yellow) stays its line colour but names in a
	 * readable shade of it (map review 2026-11-18). Hex or rgb(); anything else comes back unchanged. */
	function readable(clr) {
		var m = /^#([0-9a-f]{6})$/i.exec(clr) || null, c;
		if (m) c = [0, 2, 4].map(function (i) { return parseInt(m[1].substr(i, 2), 16); });
		else if ((m = /^rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(clr))) c = [+m[1], +m[2], +m[3]];
		else return clr;
		function lum(v) {
			var l = v.map(function (x) { x /= 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); });
			return 0.2126 * l[0] + 0.7152 * l[1] + 0.0722 * l[2];
		}
		for (var i = 0; i < 40 && 1.05 / (lum(c) + 0.05) < 4.5; i++) c = c.map(function (x) { return Math.floor(x * 0.92); });
		return '#' + c.map(function (x) { return ('0' + x.toString(16)).slice(-2); }).join('');
	}
	var theme = {
		colour: colour,
		readable: readable,
		primary: function () { return token('--db-primary'); },
		white: function () { return token('--db-white'); },
		good: function () { return token('--db-success'); },
		/** A school capital project's kind (the Capital Planning map, modules/scamap.KINDS): new seats in
		 * the bright accent, repairs and upgrades in amber, as the City explorer's blue and orange did. */
		projectKind: function (kind) { return token(kind === 'capacity' ? '--db-accent' : '--db-warning'); },
		/** The i-th of a small set of categories (the Capital Planning map's facility domains, housing jobs):
		 * DBChart's own palette (js/db-charts.js), in an order that keeps neighbours apart; never a page's own
		 * list. ⚠ It skips the accent blue and the amber, which projectKind() owns: a housing "new building"
		 * drawn in the school map's "adds seats" blue read as one thing (measured 2026-11-18). */
		category: function (i) {
			var p = (window.DBChart && DBChart.palette) || [];
			var order = [4, 8, 9, 7, 0, 6, 3, 2];
			return p[order[i % order.length]] || token('--db-primary');
		},
		bad: function () { return token('--db-danger'); },
		boundary: { line: 1.4, fill: 0.04, hover: 0.22, selected: 0.35 },
		shape: { line: 2.5, fill: 0.08 },
		focus: { line: 3.5 },
		feature: { line: 3, fill: 0.35 },
		/** A hazard's area (the Flood & resilience map's floodplains, tides, rain, zones): seen through, `strong` for
		 * the small, scattered shapes of heavy rain and high tides; `none` draws nothing (a layer that only loads tiles). */
		hazard: { fill: 0.55, strong: 0.75, none: 0 },
		point: { radius: ['interpolate', ['linear'], ['zoom'], 10, 3.5, 15, 7], stroke: 1.5, opacity: 0.9 },
		/** A ring around a point that marks it as active now (the Capital Planning map's "under construction"). */
		ring: { radius: ['interpolate', ['linear'], ['zoom'], 10, 6.5, 15, 11], stroke: 2, fill: 0 },
		dash: [3, 2],
		label: function (clr) {
			return { 'text-color': readable(clr), 'text-halo-color': token('--db-white'), 'text-halo-width': 1.2 };
		},
		labelSize: ['interpolate', ['linear'], ['zoom'], 12, 12, 16, 16],
		labelWrap: 8   // ems: a long name ("Census tract 561 (Brooklyn)") wraps instead of crossing its neighbours
	};

	/**
	 * A district set on any map, drawn as /map draws it (2026-11-18): its own tile file with each district
	 * named once (map-tiles/build.sh; window.DB_BOUNDARIES from App\Custom\MapTiles::boundarySets), or its
	 * whole /data/{code}.geojson where no tiles are built. Nothing is added, so nothing downloads, until
	 * the set is first shown: MapLibre reads a source the moment it is added.
	 *
	 *   var cd = DBBasemap.boundary(map, 'cd', { before: 'db-points' });   // names beneath the page's points
	 *   cd.show(true);   map.queryRenderedFeatures(pt, { layers: [cd.fill] });   cd.name(feature.properties)
	 *
	 * Layers are `db-bnd-<code>-fill|-line|-label`; shapes go beneath the basemap's place names.
	 */
	function boundary(map, code, opts) {
		var set = (window.DB_BOUNDARIES || {})[code];
		if (!set) return null;
		opts = opts || {};
		var id = 'db-bnd-' + code, added = false, clr = colour(code);
		var tiled = !!(set.tiles && window.pmtiles);
		function add() {
			if (added) return;
			added = true;
			if (tiled) {
				if (!registered) { maplibregl.addProtocol('pmtiles', new pmtiles.Protocol().tile); registered = true; }
				map.addSource(id, { type: 'vector', url: 'pmtiles://' + TILES + set.tiles });
			} else {
				map.addSource(id, { type: 'geojson', data: '/data/' + code + '.geojson' });
			}
			var src = tiled ? { source: id, 'source-layer': code } : { source: id };
			var below = beneathLabels(map);
			map.addLayer(Object.assign({ id: id + '-fill', type: 'fill',
				paint: { 'fill-color': clr, 'fill-opacity': theme.boundary.fill } }, src), below);
			map.addLayer(Object.assign({ id: id + '-line', type: 'line',
				paint: { 'line-color': clr, 'line-width': theme.boundary.line } }, src), below);
			// the names need the tiles' label points (one per district); a whole file has none
			if (tiled && own()) map.addLayer({ id: id + '-label', type: 'symbol', source: id, 'source-layer': 'labels',
				minzoom: set.labelZoom, layout: { 'text-field': ['get', 'district_name'], 'text-font': FONT,
					'text-size': theme.labelSize, 'text-max-width': theme.labelWrap }, paint: theme.label(clr) },
				opts.before && map.getLayer(opts.before) ? opts.before : undefined);
		}
		return {
			code: code, label: set.label, fill: id + '-fill',
			show: function (on) {
				if (on) add();
				if (!added) return;
				['-fill', '-line', '-label'].forEach(function (s) {
					if (map.getLayer(id + s)) map.setLayoutProperty(id + s, 'visibility', on ? 'visible' : 'none');
				});
			},
			/** A clicked shape's name: the tiles carry the reader's name; a whole file only its own column. */
			name: function (p) { return (p && (p.district_name || p.nameCol)) || ''; },
			districtId: function (p) { return p && p.district_id != null ? String(p.district_id) : null; }
		};
	}

	/** A source on one of Databook's own tile files (an overlay group, window.DB_OVERLAYS), added once:
	 * nothing downloads until a page adds it, so a page adds it the first time a layer on it is shown. */
	function tileSource(map, id, file) {
		if (map.getSource(id)) return true;
		if (!file || !window.pmtiles) return false;
		if (!registered) { maplibregl.addProtocol('pmtiles', new pmtiles.Protocol().tile); registered = true; }
		map.addSource(id, { type: 'vector', url: 'pmtiles://' + TILES + file });
		return true;
	}

	window.DBBasemap = { style: style, own: own, beneathLabels: beneathLabels, bounds: bounds, small: small,
		boundary: boundary, tileSource: tileSource, FONT: FONT, theme: theme };
	window.DBMapTheme = theme;
})();
