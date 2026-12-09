{{-- One status as a badge: one word for each (docs/MANAGE-SITE-REDESIGN-PLAN.md §3), so a menu page's
     `public` reads Published like a written page's. --}}
@php
    $labels = ['public' => 'Published', 'published' => 'Published', 'members' => 'Members only', 'draft' => 'Draft',
               'archived' => 'Archived', 'open' => 'Open', 'resolved' => 'Resolved', 'hidden' => 'Hidden', 'retired' => 'Retired'];
    $tones = ['public' => 'success', 'published' => 'success', 'open' => 'info', 'members' => 'info',
              'draft' => 'warning', 'resolved' => 'success'];
@endphp
<x-db.badge :tone="$tones[$s] ?? 'neutral'">{{ $labels[$s] ?? $s }}</x-db.badge>
