{{-- "Overlapping districts" on every district page (owner, 2026-11-12; handoffs/MAP1-PARITY-2026-11.md item 5):
     every district of another set that shares area with this one, from `district_overlap`
     (api/build_district_overlaps.py, monthly; GET /get/map/overlaps/{type}/{id}). BOTH shares, because they
     answer different questions: how much of THIS district lies in the other, and how much of the other lies
     in this one. Loaded when opened, never with the page. A district Databook has a page for links to it
     (DistrictName::PAGES), the rest are named.
     @include('sub.district-overlaps', ['type' => $type, 'id' => $id]) --}}
@php
	$ovUrl = \App\Custom\DatabookAPI::url('/get/map/overlaps/' . rawurlencode((string) $type) . '/' . rawurlencode((string) $id));
	$ovId = 'distOverlaps';
@endphp
<details class="db-card mt-3 mb-0" id="{{ $ovId }}" data-url="{{ $ovUrl }}" data-pages='@json(\App\Custom\DistrictName::PAGES)'>
	<summary class="db-card-body py-2" style="cursor:pointer;"><strong>Overlapping districts</strong>
		<span class="db-my-muted small">— the other districts this one shares ground with, and how much</span></summary>
	<div class="db-card-body pt-0" data-body><p class="small text-muted mb-0">Loading…</p></div>
</details>
<script>
(function () {
	var box = document.getElementById(@json($ovId));
	if (!box) return;
	var loaded = false, pages = JSON.parse(box.dataset.pages || '[]');
	function pct(x) { return x >= 0.995 ? 'all' : x < 0.01 ? 'under 1%' : Math.round(x * 100) + '%'; }
	function el(tag, text, cls) { var n = document.createElement(tag); if (text) n.textContent = text; if (cls) n.className = cls; return n; }
	function render(d) {
		var body = box.querySelector('[data-body]');
		body.innerHTML = '';
		if (!d || !d.available) { body.appendChild(el('p', (d && d.reason) || 'Overlapping districts could not be loaded right now.', 'small text-muted mb-0')); return; }
		if (!d.groups.length) { body.appendChild(el('p', 'No overlaps are recorded for this district.', 'small text-muted mb-0')); return; }
		d.groups.forEach(function (g) {
			body.appendChild(el('div', g.label, 'db-map-legend-title mt-2'));
			var ul = el('ul', null, 'list-unstyled mb-1 small');
			g.items.forEach(function (it, i) {
				var li = el('li', null, i >= 8 ? 'd-none' : '');
				var name = pages.indexOf(g.type) > -1
					? Object.assign(el('a', it.label), { href: '/d/' + g.type + '-' + encodeURIComponent(it.id) + '_' + slug(it.label) })
					: el('span', it.label);
				li.appendChild(name);
				li.appendChild(el('span', ' · ' + pct(it.share_this) + ' of this district, ' + pct(it.share_other) + ' of that one', 'text-muted'));
				ul.appendChild(li);
			});
			body.appendChild(ul);
			if (g.items.length > 8) {
				var more = el('button', 'Show all ' + g.items.length, 'db-btn db-btn-ghost db-btn-sm');
				more.type = 'button';
				more.addEventListener('click', function () { ul.querySelectorAll('.d-none').forEach(function (n) { n.classList.remove('d-none'); }); more.remove(); });
				body.appendChild(more);
			}
		});
	}
	box.addEventListener('toggle', function () {
		if (!box.open || loaded) return;
		loaded = true;
		fetch(box.dataset.url).then(function (r) { return r.json(); }).then(render).catch(function () { loaded = false; render(null); });
	});
})();
</script>
