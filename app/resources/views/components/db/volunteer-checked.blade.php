{{-- The "was this reviewed?" lines of a volunteer contribution's provenance panel,
     inside its <dl>. ONE owner for the wording, so no page can call a trusted
     volunteer's unchecked contribution "reviewed" (docs/VOLUNTEER-TRUST-TIERS-PLAN.md
     decision 9; owner, 2026-10-08).

     <dl>… <x-db.volunteer-checked :item="$annCat" /> …</dl>

     `item` is one entry of the api's public read (annotate._overlay_entries):
     `reviewed_at` is set only when a reviewer accepted it or confirmed it in a spot
     check; a trusted volunteer's contribution published without review carries
     `trusted` and `published_at` instead. --}}
@props(['item' => []])
@if (!empty($item['reviewed_at']))
<dt>Reviewed</dt><dd>{{ \App\Custom\DateText::date($item['reviewed_at']) }}</dd>
@else
<dt>Published</dt><dd>{{ \App\Custom\DateText::date($item['published_at'] ?? null) }}</dd>
<dt>Reviewed</dt><dd>Not yet: published at once by a trusted volunteer</dd>
@endif
