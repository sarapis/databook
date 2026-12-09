{{-- When an item was saved last, and by whom: "2 hours ago · Pat" (docs/MANAGE-SITE-REDESIGN-PLAN.md §3).
     $row is a content row (updated_at, updated_by); $c['names'] maps actors to names. --}}
@php
    $at = $row['updated_at'] ?? null;
    $who = isset($row['updated_by']) ? ($c['names'][$row['updated_by']] ?? null) : null;
@endphp
@if ($at)<span title="{{ substr($at, 0, 16) }}">{{ \Illuminate\Support\Carbon::parse($at)->diffForHumans() }}</span>@if ($who) · {{ $who }}@endif @endif
