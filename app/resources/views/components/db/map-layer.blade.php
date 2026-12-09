{{-- One layer group on a map's left card (owner, 2026-11-19): the same on every map. Its head is a button that opens
     and closes it (every group starts closed) and a switch that turns the whole group on and off.

       <x-db.map-layer title="School buildings" icon="mortarboard" toggle="sch-on" :on="true">…filters, key, notes…</x-db.map-layer>
           the switch IS the layer's own checkbox (id "sch-on"): the page wires it as before.
       <x-db.map-layer title="Zoning" icon="grid-3x3">…several layer checkboxes…</x-db.map-layer>
           no toggle: the switch turns the group's layers off together and back on as they were (db-map-shell.js);
           a filter inside it (data-mapshell-sub) is left alone.

     Behaviour: public/js/db-map-shell.js; the head says how many of a set's layers are on. --}}
@props(['title', 'icon' => null, 'toggle' => null, 'on' => false])
@php
    $mlBody = 'ml-' . \Illuminate\Support\Str::slug($toggle ?: $title);
    $mlSwitch = $toggle ?: $mlBody . '-on';
@endphp
<section class="db-mapshell-layer" data-mapshell-layer @unless ($toggle) data-mapshell-set @endunless>
	<div class="db-mapshell-layer-head">
		<button type="button" class="db-mapshell-layer-open" aria-expanded="false" aria-controls="{{ $mlBody }}">
			<i class="bi bi-chevron-right db-mapshell-layer-caret" aria-hidden="true"></i>
			@if ($icon)<i class="bi bi-{{ $icon }}" aria-hidden="true"></i>@endif
			<span class="db-mapshell-layer-title">{{ $title }}</span>
			<span data-mapshell-count></span>
		</button>
		<input class="form-check-input db-mapshell-switch" type="checkbox" role="switch" id="{{ $mlSwitch }}" aria-label="Show {{ $title }}" @checked($on) @unless ($toggle) data-mapshell-set-switch @endunless>
	</div>
	<div class="db-mapshell-layer-body" id="{{ $mlBody }}" hidden>{{ $slot }}</div>
</section>
