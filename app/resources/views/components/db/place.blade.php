{{-- A building or lot by its MAIN ADDRESS, its BIN and BBL beneath, small and grey (owner, 2026-11-30;
     App\Custom\PlaceLabel, the maps' twin is DBMapShell.ui.place()). Without an address "BIN n" or "Lot BBL" leads.
     <x-db.place :address="$r['address']" :bin="$r['bin']" :bbl="$r['bbl']" :href="…" /> --}}
@props(['address' => null, 'bin' => null, 'bbl' => null, 'href' => null])
@php
	$lead = \App\Custom\PlaceLabel::label($address, $bin, $bbl);
	$ids = \App\Custom\PlaceLabel::ids($bin, $bbl);
@endphp
<span {{ $attributes->merge(['class' => 'db-place']) }}>@if ($href)<a href="{{ $href }}">{{ $lead }}</a>@else{{ $lead }}@endif @if ($ids !== '' && $ids !== $lead)<span class="db-place-ids">{{ $ids }}</span>@endif</span>
