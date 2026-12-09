@extends('layouts.workspace')

@section('content')
{{-- /my/map, "Your feed on the map" (WORKSPACE-PLAN §2, behind the Feed map's Expand; MyDashboard::map; it was /my/updates/map):
     the feed in the public Maps frame (<x-db.map-shell>), under the Workspace row. The left card: Back to your feed
     (the frame's own back link, from the Expand link's ?from=), how many updates have a place, Boundaries, and the
     updates as a compact list (an update with no place is tagged "no place"); the right card, the info panel: the
     selected update, its links, and "k of N ‹ ›" through the ones with a place. Private, no-store; it marks nothing
     seen. Pins and Home's circle are js/db-feed-map.js, the same as the small map. It shows the Feed it came from (Expand
     passes that address as ?from=): its filters and its page, numbered as the Feed numbers them. --}}
@php
    $data = $feed;
    $items = $feed['items'] ?? [];
    $placed = $map ? count($map['pins']) : 0;
@endphp
<x-db.workspace section="dashboard" flush>
<x-db.map-shell id="feed" title="Your feed on the map" icon="geo-alt"
    purpose="{{ $data === null ? 'Your updates could not be loaded just now.' : $placed . ' of ' . count($items) . ' ' . (count($items) === 1 ? 'update has' : 'updates have') . ' a place' }}">
    @if ($data !== null && $items)
        <details class="db-mapshell-group" open>
            <summary>The updates</summary>
            <ol class="db-feed-maplist">
                @foreach ($items as $u)
                    @php $uPin = is_array($u['point'] ?? null); @endphp
                    <li>
                        @if ($uPin)
                            <button type="button" class="db-feed-mapitem" data-feed-pick="{{ (int) $u['id'] }}">
                                <span class="db-feed-pin db-feed-pin-sm" aria-hidden="true">{{ $u['n'] }}</span>
                                <span>{{ $u['sentence'] }}</span>
                            </button>
                        @else
                            <div class="db-feed-mapitem">
                                <span class="db-badge db-badge-neutral">no place</span>
                                <span>{{ $u['sentence'] }}</span>
                            </div>
                        @endif
                    </li>
                @endforeach
            </ol>
            @if (($feed['pages'] ?? 1) > 1)
                <p class="db-my-muted small mb-0">Page {{ $feed['page'] }} of your feed, {{ \App\Custom\Feed::PAGE }} updates at a time; the others are in <a href="{{ route('my.dashboard') }}">your feed</a>.</p>
            @endif
        </details>
    @elseif ($data !== null && ($feed['fromValues'] || $feed['kinds'] || $feed['show'] === 'new'))
        <p class="db-my-muted small">Nothing in your feed matches its filters. <a href="{{ route('my.map', ['from' => route('my.dashboard', [], false), 'fromt' => 'your feed']) }}">Map everything</a></p>
    @elseif ($data !== null)
        <p class="db-my-muted small">Nothing here yet. Updates on what you follow appear in your feed as the City's data changes; those with a place appear on this map. <a href="{{ route('my.following') }}">What you follow</a></p>
    @endif
    <x-slot:about>
        <p>Only you see this page. It shows the newest updates on what you follow: capital projects and DOB permits carry a place; contracts, titles and lists, and project news do not, and are listed without a pin.</p>
        @if ($map && $map['home'])<p>The house is your Home{{ $map['home']['radius'] ? ', and the circle the ' . rtrim(rtrim(number_format($map['home']['radius'], 2), '0'), '.') . '-mile area you follow around it' : '' }}. Your address is not sent anywhere to draw it.</p>@endif
    </x-slot:about>
</x-db.map-shell>
</x-db.workspace>
@endsection

@section('scripts')
<script src="{{ asset('js/db-map-shell.js') }}?v={{ filemtime(public_path('js/db-map-shell.js')) }}"></script>
<script src="{{ asset('js/db-feed-map.js') }}?v={{ filemtime(public_path('js/db-feed-map.js')) }}"></script>
<script>
document.addEventListener('DOMContentLoaded', function () {
    if (!window.maplibregl || !window.DBBasemap || !window.DBMapShell || !window.DBFeedMap || !document.getElementById('feedMap')) { return; }
    var shell = DBMapShell.mount('feed'), data = @json($map), items = @json(array_values(array_filter($items, fn ($u) => is_array($u['point'] ?? null))));
    var order = items.map(function (u) { return u.id; }), byId = {};
    items.forEach(function (u, i) { byId[u.id] = { u: u, k: i }; });
    var map = new maplibregl.Map({ container: 'feedMap', style: DBBasemap.style(), center: [-73.94, 40.71], zoom: 10.6,
        dragRotate: false, pitchWithRotate: false, attributionControl: { compact: true }, maxZoom: 18 });
    map.touchZoomRotate.disableRotation();
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'bottom-right');
    shell.attach(map);
    var fm = null;
    function el(tag, cls, text) { var e = document.createElement(tag); if (cls) { e.className = cls; } if (text != null) { e.textContent = text; } return e; }
    function pick(id) {
        var it = byId[id];
        if (!it || !fm) { return; }
        fm.show(id);
        var u = it.u, nodes = [];
        nodes.push(el('p', 'db-my-muted small mb-1', u.label));
        nodes.push(el('p', 'mb-2', u.sentence + (u.personal ? ' ' + u.personal : '')));
        nodes.push(el('p', 'db-my-muted small mb-2', DBDate.date(u.created_at) || ''));
        var links = el('p', 'd-flex flex-wrap gap-2 mb-2');
        if (u.record_url) { var a = el('a', 'db-btn db-btn-outline db-btn-sm', 'See it'); a.href = u.record_url; links.appendChild(a); }
        if (u.source_url) { var s = el('a', 'db-btn db-btn-outline db-btn-sm', 'City source'); s.href = u.source_url; links.appendChild(s); }
        nodes.push(links);
        var nav = el('div', 'd-flex align-items-center gap-2');
        var prev = el('button', 'db-btn db-btn-outline db-btn-sm', '‹'), next = el('button', 'db-btn db-btn-outline db-btn-sm', '›');
        prev.type = next.type = 'button';
        prev.setAttribute('aria-label', 'Previous update with a place'); next.setAttribute('aria-label', 'Next update with a place');
        prev.disabled = it.k === 0; next.disabled = it.k === order.length - 1;
        prev.addEventListener('click', function () { pick(order[it.k - 1]); });
        next.addEventListener('click', function () { pick(order[it.k + 1]); });
        nav.appendChild(prev); nav.appendChild(el('span', 'db-my-muted small', (it.k + 1) + ' of ' + order.length)); nav.appendChild(next);
        nodes.push(nav);
        shell.open(nodes);
        shell.say('Update ' + (it.k + 1) + ' of ' + order.length + ': ' + u.sentence);
        document.querySelectorAll('[data-feed-pick]').forEach(function (b) { b.setAttribute('aria-current', +b.getAttribute('data-feed-pick') === id ? 'true' : 'false'); });
    }
    shell.onClose(function () { if (fm) { fm.light(null); } });
    map.on('load', function () {
        // the district boundaries the frame lists: this page draws them, as every map does (DBBasemap.boundary)
        document.querySelectorAll('[data-boundary]').forEach(function (box) {
            var set = DBBasemap.boundary(map, box.dataset.boundary);
            if (!set) { box.closest('label').hidden = true; return; }
            if (box.checked) { set.show(true); }
            box.addEventListener('change', function () { set.show(box.checked); });
        });
        fm = DBFeedMap.draw(map, data, { onPick: pick });
        document.querySelectorAll('[data-feed-pick]').forEach(function (b) {
            b.addEventListener('click', function () { pick(+b.getAttribute('data-feed-pick')); });
        });
    });
});
</script>
@endsection
